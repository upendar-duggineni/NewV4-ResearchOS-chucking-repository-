"""Consolidate audited single-paper chunks with retrieval-grade embedding text.

r2 enhancements versus finalize_single_paper_chunks_v4:
    - Prepends title + section breadcrumb + section_kind to every chunk's embedding
      text. Source `text` field stays byte-identical to the author; augmentation
      lives only in `embedding_text_candidate`.
    - Inlines resolved figure and table-wrap xref targets (caption / column
      headers) into embedding text so a prose chunk saying "(Fig. 2)" also
      carries Fig. 2's caption in the vector input.
    - Strips bibliographic bracket citations like "[ [11] , [12] ]" from the
      embedding text while leaving source text and the structured `relationships`
      array untouched.
    - Classifies the first section_path element into a canonical `section_kind`
      enum so retrieval can filter by methods/results/discussion/etc.
    - Tags `has_claim` and extracts `measurements` on every chunk using the same
      claim-signal / measurement regexes the v3 chunker already uses.
    - Honours an existing `embedding_text` field on table-row chunks (from
      chunk_scientific_tables_v4_r2) that the original finalize silently ignored.
    - Writes to `unified_final_v4_r2/` so the original pipeline output is
      preserved for side-by-side comparison.
Integrity gates (source_xml_sha256 match, parent id match, cell coverage, id
uniqueness, hash verification) are unchanged.
"""
import argparse,json,hashlib,re
from pathlib import Path
from collections import Counter
import xml.etree.ElementTree as ET
from benchmark_table_corpus_v4_r3 import normalize,index,tag,txt

VERSION="v4-unified-r3"

def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))

def sha(t):
    return hashlib.sha256(t.encode()).hexdigest()

# Matches nested bibliographic citations like "[ [11] ]" or "[ [12] , [13] ]"
# and also flat forms like "[11,12]". Keeps non-bibliographic brackets alone.
_NESTED_CITATION=re.compile(r"\[\s*(?:\[\s*\d+\s*\](?:\s*,\s*)?)+\s*\]")
_FLAT_CITATION=re.compile(r"\[\s*\d+(?:\s*,\s*\d+)*\s*\]")

def strip_citations(text):
    """Remove bibliographic brackets from text used only for embedding."""
    out=_NESTED_CITATION.sub("",text)
    out=_FLAT_CITATION.sub("",out)
    # Collapse the whitespace that the removals leave behind.
    out=re.sub(r"\s+([,.;:])",r"\1",out)
    out=re.sub(r"[ \t]{2,}"," ",out)
    out=re.sub(r"\n{3,}","\n\n",out)
    return out.strip()

# Canonical section labels so retrieval can filter by role, not raw heading
# string. Rules are matched in order against the first element of section_path.
_SECTION_RULES=[
    (re.compile(r"\babstract\b|\bsummary\b",re.I),"abstract"),
    (re.compile(r"\bintroduction\b|\bbackground\b|\boverview\b",re.I),"introduction"),
    (re.compile(r"\bmethod|\bmaterials?\b|\bprocedure|\bexperimental\b|\bstudy design\b|\bapproach\b|\bprotocol\b",re.I),"methods"),
    (re.compile(r"\bresult|\bfinding|\boutcome",re.I),"results"),
    (re.compile(r"\bdiscuss",re.I),"discussion"),
    (re.compile(r"\bconclu",re.I),"conclusion"),
    (re.compile(r"\blimitation",re.I),"limitations"),
    (re.compile(r"\bfuture\b.*\bdirection|\bperspective|\boutlook",re.I),"future_work"),
    (re.compile(r"\breference|\bbibliograph",re.I),"references"),
    (re.compile(r"\backnowledg",re.I),"acknowledgements"),
    (re.compile(r"\bfunding\b|\bfinancial support\b|\bgrant",re.I),"funding"),
    (re.compile(r"\bsupplement|\bappendix",re.I),"supplementary"),
    (re.compile(r"\bconflict|\bdisclosure|\bethic|\bavailability|\bconsent\b",re.I),"metadata"),
]

def classify_section(section_path):
    """Return a canonical section_kind for the first element of section_path.

    Falls through to `body` for substantive narrative sections that don't match
    the Methods/Results/Discussion schema (common in review papers, perspectives,
    and editorials). Only truly empty section_path returns `other`.
    """
    if not section_path:
        return "other"
    head=section_path[0]
    for pattern,kind in _SECTION_RULES:
        if pattern.search(head):
            return kind
    return "body"

# Reused from app/scientific_chunking_v3.py so v4 chunks carry the same
# claim-density signal the downstream scoring and verification already assume.
_CLAIM_SIGNAL=re.compile(
    r"\b(?:significantly|associated with|increased|decreased|inhibited|reduced|"
    r"knockdown|hazard ratio|odds ratio|confidence interval|patients?|participants?|"
    r"mortality|survival|randomized|placebo|phosphorylation|expression|signaling|"
    r"activation|inhibition|dose|treatment|controls?|mechanism|fold change|"
    r"relative risk|sample size|efficacy|incidence|prevalence|cohort)\b"
    r"|\b[np]\s*[=<>≤≥]\s*\d"
    r"|\bp\s*[<=>]\s*0?\.\d+"
    r"|\d\s*(?:%|mmHg|mg|μg|µg|nM|mM|ng|hours?|days?|weeks?|months?|years?)\b",
    re.I,
)
_MEASUREMENT=re.compile(
    r"\b[np]\s*[=<>≤≥]\s*\d[\d.,]*"
    r"|\bp\s*[<=>]\s*0?\.\d+"
    r"|\b\d+(?:\.\d+)?\s*%"
    r"|\b\d+(?:\.\d+)?\s*(?:mmHg|mg|μg|µg|nM|mM|ng|hours?|days?|weeks?|fold)\b"
    r"|\b(?:hazard|odds|relative)\s+(?:ratio|risk)\s*[:=]?\s*\d[\d.,]*"
    r"|\b\d+(?:\.\d+)?\s*(?:to|-|–)\s*\d+(?:\.\d+)?\s*(?:%|mmHg|mg|fold)?",
    re.I,
)

def extract_measurements(text):
    return sorted({m.group().strip() for m in _MEASUREMENT.finditer(text)})

def build_target_index(prose_chunks,table_chunks,table_parents):
    """Map xml_path and table_path to a short snippet usable for xref inlining."""
    index_map={}
    for c in prose_chunks:
        if c.get("type")!="figure_caption":
            continue
        snippet=c["text"].strip()
        if len(snippet)>400:
            snippet=snippet[:400].rsplit(" ",1)[0]+"…"
        entry={"kind":"figure","text":snippet}
        for p in c.get("source_paths",[]) or []:
            index_map.setdefault(p,entry)
    # Table parents carry the caption context; prefer them over a single row.
    for p in table_parents:
        tp=p.get("table_path")
        if not tp:
            continue
        caption=""
        for ctx in p.get("context",[])[:2]:
            text=(ctx.get("text") or "").strip()
            if text:
                caption=text if not caption else caption+" "+text
            if len(caption)>400:
                break
        if len(caption)>400:
            caption=caption[:400].rsplit(" ",1)[0]+"…"
        if caption:
            index_map.setdefault(tp,{"kind":"table","text":caption})
    # Fallback: if a table has no parent caption, use the first row.
    for c in table_chunks:
        tp=c.get("table_path")
        if tp and tp not in index_map:
            snippet=(c.get("text") or "").strip()
            if len(snippet)>240:
                snippet=snippet[:240].rsplit(" ",1)[0]+"…"
            if snippet:
                index_map[tp]={"kind":"table","text":"row sample: "+snippet}
    return index_map

def resolve_xrefs(chunk,target_index,max_targets=4):
    """Collect de-duplicated figure/table caption snippets referenced by this chunk."""
    seen=set()
    out=[]
    for rel in chunk.get("relationships",[]):
        if rel.get("status")!="resolved":
            continue
        target_type=rel.get("target_type")
        if target_type not in {"fig","table-wrap"}:
            continue
        for path in rel.get("target_paths",[]):
            entry=target_index.get(path)
            if not entry:
                continue
            key=(entry["kind"],path)
            if key in seen:
                continue
            seen.add(key)
            label="referenced_figure" if entry["kind"]=="figure" else "referenced_table"
            out.append(f"{label}: {entry['text']}")
            if len(out)>=max_targets:
                return out
    return out

def source_embedding_text(c):
    """Pick the richest available text to feed through the enrichment layer."""
    # chunk_scientific_tables_v4_r2 already prepends caption + headers + row.
    # Anything that previously set normalized_embedding_text stays respected.
    return c.get("embedding_text") or c.get("normalized_embedding_text") or c["text"]

def build_embedding_text(c,document_id,section_kind,target_index):
    breadcrumb=" › ".join(c.get("section_path",[])) or "other"
    body=source_embedding_text(c)
    body=strip_citations(body)
    body=re.sub(r"(?m)^Reference:[ \t]*$", "", body)
    body=re.sub(r"\n{3,}", "\n\n", body)
    xrefs=resolve_xrefs(c,target_index)
    header_lines=[
        f"title: {document_id}",
        f"section: {breadcrumb}",
        f"section_kind: {section_kind}",
        f"kind: {c.get('type','scientific_prose')}",
    ]
    parts=["\n".join(header_lines)]
    if xrefs:
        parts.append("\n".join(xrefs))
    parts.append(body)
    return "\n\n".join(parts).strip()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pilot",type=Path,required=True)
    p.add_argument("--xml",type=Path,required=True)
    p.add_argument("--adaptive-folder",default="adaptive_chunks_final_r4",
                   help="Folder under --pilot that holds adaptive prose + figure caption chunks.")
    p.add_argument("--table-folder",default="scientific_table_chunks_r2",
                   help="Folder under --pilot that holds enriched table row chunks.")
    a=p.parse_args()
    base=a.pilot
    digest=hashlib.sha256(a.xml.read_bytes()).hexdigest()
    for folder in ("classification_audit_r4","scientific_table_audit",a.adaptive_folder):
        report=read(base/folder/"summary.json")
        if report["status"]!="structural_checks_passed":
            raise ValueError(folder+" failed")
    prose=read(base/a.adaptive_folder/"chunks.json")
    tables=read(base/a.table_folder/"chunks.json")
    prose_parents=read(base/a.adaptive_folder/"parents.json")
    table_parents=read(base/a.table_folder/"parents.json")
    parents=prose_parents+table_parents
    nodes={}
    root=ET.parse(a.xml).getroot()
    index(root,f"/{tag(root)}[1]",nodes)
    for c in tables:
        for f in c["fields"]:
            if txt(nodes[f["cell_id"]])!=f["value"]:
                raise ValueError("Cell source mismatch")
            if [txt(nodes[h]) for h in f["header_cell_ids"]]!=f["header_path"]:
                raise ValueError("Header source mismatch")
    # Inherit actual XML ancestor section titles, not inferred topics.
    for c in tables:
        path=c["table_path"]
        sections=[]
        while path:
            node=nodes.get(path)
            if node is not None and tag(node)=="sec":
                title=next((txt(x) for x in node if tag(x)=="title"), "")
                if title:
                    sections.insert(0,title)
            path=path.rsplit("/",1)[0]
        if not sections:
            raise ValueError("Table section unresolved: "+c["table_path"])
        c["section_path"]=sections
    changes,formula=normalize(tables,nodes,[])
    target_index=build_target_index(prose,tables,table_parents)
    rows=[]
    duplicate_measurement_count=0
    section_kind_counts=Counter()
    xref_inlined_count=0
    citation_strip_delta=0
    for c in prose+tables:
        if c["source_xml_sha256"]!=digest or sha(c["text"])!=c["text_sha256"]:
            raise ValueError("Source hash mismatch")
        kind="scientific_figure_caption" if c.get("type")=="figure_caption" else c.get("type","scientific_prose")
        section_kind=classify_section(c.get("section_path",[]))
        section_kind_counts[section_kind]+=1
        original_body=source_embedding_text(c)
        stripped_body=strip_citations(original_body)
        citation_strip_delta+=len(original_body)-len(stripped_body)
        enriched=build_embedding_text(c,a.xml.stem,section_kind,target_index)
        has_xref_inline="referenced_figure:" in enriched or "referenced_table:" in enriched
        if has_xref_inline:
            xref_inlined_count+=1
        measurements=extract_measurements(c["text"])
        has_claim=bool(_CLAIM_SIGNAL.search(c["text"]))
        rows.append(dict(
            id=c["id"],
            document=a.xml.stem,
            kind=kind,
            section_kind=section_kind,
            section_path=c.get("section_path",[]),
            section_breadcrumb=" › ".join(c.get("section_path",[])),
            text=c["text"],
            embedding_text_candidate=enriched,
            input_sha256=sha(enriched),
            has_claim=has_claim,
            measurements=measurements,
            has_xref_inline=has_xref_inline,
            source_record=c,
            production_approved=False,
            embed_candidate=True,
            unified_version=VERSION,
        ))
    if len({r["id"] for r in rows+parents})!=len(rows)+len(parents):
        raise ValueError("Duplicate IDs")
    parent_ids={p["id"] for p in parents}
    if any(c.get("parent_id") and c["parent_id"] not in parent_ids for c in prose+tables):
        raise ValueError("Missing parent")
    # Rebuild a canonical reverse mapping from final child IDs.
    child_map={p["id"]:[] for p in parents}
    standalone_figures=[]
    for c in prose+tables:
        parent_id=c.get("parent_id")
        if not parent_id and c.get("type")=="figure_caption":
            standalone_figures.append(c["id"])
            continue
        if not parent_id or parent_id not in child_map:
            raise ValueError("Missing parent for "+c["id"])
        child_map[parent_id].append(c["id"])
    if sum(map(len,child_map.values()))+len(standalone_figures)!=len(prose)+len(tables):
        raise ValueError("Child accounting mismatch")
    for parent in parents:
        parent["child_ids"]=child_map[parent["id"]]
        if "chunk_ids" in parent:
            parent["chunk_ids"]=child_map[parent["id"]]
    cells={x for c in tables for x in c["source_cell_ids"]}
    if len(cells)!=read(base/"scientific_table_audit"/"summary.json")["source_data_cells"]:
        raise ValueError("Cell coverage mismatch")
    if any(not r["section_path"] for r in rows if r["kind"]=="scientific_table_row"):
        raise ValueError("Missing table section")
    if any(re.search(r"(?m)^Reference:[ \t]*$",r["embedding_text_candidate"]) for r in rows):
        raise ValueError("Empty reference field")
    duplicate_embedding_texts=len(rows)-len({r["input_sha256"] for r in rows})
    embedding_word_counts=[len(r["embedding_text_candidate"].split()) for r in rows]
    summary=dict(
        version=VERSION,
        chunks=len(rows),
        kinds=dict(Counter(r["kind"] for r in rows)),
        section_kinds=dict(section_kind_counts),
        parents=len(parents),
        parent_child_links=sum(len(v) for v in child_map.values()),
        standalone_figure_chunks=len(standalone_figures),
        table_section_paths_resolved=sum(bool(c["section_path"]) for c in tables),
        table_cells=len(cells),
        normalized_field_occurrences=changes,
        formula_review_paths=formula,
        chunks_with_claim=sum(r["has_claim"] for r in rows),
        chunks_with_measurements=sum(bool(r["measurements"]) for r in rows),
        chunks_with_xref_inline=xref_inlined_count,
        citation_strip_delta_chars=citation_strip_delta,
        exact_duplicate_embedding_texts=duplicate_embedding_texts,
        embedding_word_min=min(embedding_word_counts,default=0),
        embedding_word_max=max(embedding_word_counts,default=0),
        embedding_word_mean=sum(embedding_word_counts)/len(embedding_word_counts) if embedding_word_counts else 0,
        production_approved=0,
        status="experimental_candidates_ready",
        limitations=[
            "Section_kind rules are regex-based and do not consult domain ontologies",
            "Xref inlining uses parent context[0] as table caption; not a parsed table label",
            "Citation stripping targets bracketed numeric forms; textual citations stay intact",
            "Semantic review pending",
            "PDF page candidates unverified",
            "Figure captions only; figure images are not interpreted",
            "Canonical child_ids rebuilt from final parent_id; other legacy metadata not certified",
            "No embeddings or database writes",
        ],
    )
    out=base/"unified_final_v4_r3"
    out.mkdir(exist_ok=True)
    for n,v in (("chunks",rows),("parents",parents),("summary",summary)):
        (out/(n+".json")).write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))

if __name__=="__main__":
    main()
