"""Offline table row chunk pilot (r2). Preserves source rows; enriches embedding text.

r2 changes versus the original chunk_scientific_tables_v4:
    - Prepend table id, table caption hint, and column headers to embedding_text so
      a row embedded as "Age (years) | 65 | 63 | 0.21" also carries "Table 2:
      baseline characteristics" and "columns: variable | treatment | control | p"
      in the vector input. Row source text is untouched; only embedding_text and
      its hash change.
    - Output folder renamed to `scientific_table_chunks_r2`.
Caption hint is drawn from the first context paragraph of the table parent, since
PMC tables usually render label+caption at the top of the context window.
"""
import argparse
import hashlib
import json
from pathlib import Path
from collections import Counter

VERSION="v4-table-row-2"

def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()

def stable(value):
    return digest(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")))

def caption_hint(context):
    """Return a short caption-like prefix from the table's context paragraphs."""
    if not context:
        return ""
    first=context[0].get("text","").strip()
    if not first:
        return ""
    # Trim to one sentence or ~240 chars so it does not dominate the row.
    trimmed=first.split(". ")[0]
    if len(trimmed)>240:
        trimmed=trimmed[:240].rsplit(" ",1)[0]
    return trimmed.strip(" .")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pilot",type=Path,required=True)
    a=p.parse_args()
    def load(folder,name):
        return json.loads((a.pilot/folder/(name+".json")).read_text(encoding="utf-8-sig"))
    rows=load("table_context_enrichment","enriched_rows")
    contexts=load("table_context_association","table_contexts")
    originals=load("table_context_association","row_evidence_candidates")
    tables=load("table_reconstruction","reconstructed_tables")
    original_map={r["id"]:r for r in originals}
    context_map={c["context_id"]:c for c in contexts}
    table_map={t["table_path"]:t for t in tables}
    issues=[]
    if Counter(r["id"] for r in rows)!=Counter(r["id"] for r in originals):
        issues.append("Row accounting mismatch")
    chunks=[]; parents=[]
    for c in contexts:
        t=table_map[c["table_path"]]
        parent_id=stable([VERSION,"parent",c["context_id"]])
        children=[]
        cells={x["cell_id"]:x for x in t["cells"]}
        caption=caption_hint(c.get("context",[]))
        for r in rows:
            if r["context_id"]!=c["context_id"]:
                continue
            original=original_map.get(r["id"])
            if original is None or any(r.get(k)!=v for k,v in original.items()):
                issues.append("Original row changed: "+r["id"])
                continue
            if r["source_xml_sha256"]!=t["source_xml_sha256"] or r["table_path"]!=t["table_path"]:
                issues.append("Source mismatch: "+r["id"])
                continue
            fields=r["fields"]
            if [f["cell_id"] for f in fields]!=t["grid"][r["row"]]:
                issues.append("Grid mismatch: "+r["id"])
            for f in fields:
                col=f["column"]
                hids=list(dict.fromkeys(t["grid"][h][col] for h in t["header_row_candidates"]))
                if f["header_cell_ids"]!=hids or f["header_path"]!=[cells[h]["text"] for h in hids] or f["value"]!=cells[f["cell_id"]]["text"]:
                    issues.append("Field mismatch: "+r["id"])
            definitions=[]
            for d in r["context_definitions"]:
                source=next((x for x in c["context"] if x["path"]==d["source_path"]),None)
                start,end=d["source_span"]
                if source is None or not (0<=start<end<=len(source["text"])) or d["definition"] not in source["text"][start:end]:
                    issues.append("Definition source mismatch: "+r["id"])
                    continue
                definitions.append(d)
            # Prepend structural context so the row embedding carries its header path
            # and the author's table caption, not only a bare row of values.
            col_headers=list(dict.fromkeys(h for f in fields for h in f["header_path"]))
            header_line=" | ".join(col_headers)
            prefix_lines=[f"table_id: {r['table_id']}"]
            if caption:
                prefix_lines.append(f"table_caption: {caption}")
            if header_line:
                prefix_lines.append(f"table_columns: {header_line}")
            prefix="\n".join(prefix_lines)
            # Preserve author wording, not inferred classifications.
            extra="\n".join(("Evidence level " if d["kind"]=="evidence_level" else "")+d["key"]+": "+d["definition"] for d in definitions)
            row_block="row: "+r["text"]
            suffix=("\n\nAuthor-provided table definitions:\n"+extra) if extra else ""
            embedding_text=prefix+"\n\n"+row_block+suffix
            cid=stable([VERSION,r["id"]])
            chunks.append({"id":cid,"version":VERSION,"type":"scientific_table_row","parent_id":parent_id,"context_id":c["context_id"],"table_id":r["table_id"],"table_path":r["table_path"],"row":r["row"],"source_row_id":r["id"],"source_xml_sha256":r["source_xml_sha256"],"fields":fields,"source_cell_ids":list(dict.fromkeys(f["cell_id"] for f in fields)),"header_cell_ids":list(dict.fromkeys(h for f in fields for h in f["header_cell_ids"])),"text":r["text"],"embedding_text":embedding_text,"text_sha256":digest(r["text"]),"embedding_text_sha256":digest(embedding_text),"word_count":len(r["text"].split()),"embedding_word_count":len(embedding_text.split()),"context_definitions":definitions,"explicit_evidence_levels":r["explicit_evidence_levels"],"embed_candidate":True,"quality_status":"pending_independent_audit","footnote_scope":r["footnote_scope"],"table_caption_hint":caption,"column_headers":col_headers})
            children.append(cid)
        parents.append({"id":parent_id,"version":VERSION,"type":"scientific_table_parent","context_id":c["context_id"],"table_id":c["table_id"],"table_path":c["table_path"],"source_xml_sha256":c["source_xml_sha256"],"context":c["context"],"child_ids":children,"embed_candidate":False})
    if Counter(x["source_row_id"] for x in chunks)!=Counter(r["id"] for r in originals):
        issues.append("Output row coverage mismatch")
    if len({x["id"] for x in chunks})!=len(chunks):
        issues.append("Duplicate chunk IDs")
    expected={(t["table_path"],x["cell_id"]) for t in tables for x in t["cells"] if x["row"] not in t["header_row_candidates"]}
    actual={(x["table_path"],cid) for x in chunks for cid in x["source_cell_ids"]}
    if expected!=actual:
        issues.append("Physical data cell coverage mismatch")
    counts=Counter(x["embedding_text_sha256"] for x in chunks)
    sizes=[x["embedding_word_count"] for x in chunks]
    summary={"version":VERSION,"input_rows":len(rows),"chunks":len(chunks),"parents":len(parents),"chunks_per_table":dict(Counter(x["table_id"] for x in chunks)),"unique_data_cells_covered":len(actual),"expected_data_cells":len(expected),"field_associations":sum(len(x["fields"]) for x in chunks),"rows_with_definitions":sum(bool(x["context_definitions"]) for x in chunks),"original_words":sum(x["word_count"] for x in chunks),"embedding_words":sum(sizes),"embedding_word_min":min(sizes,default=0),"embedding_word_max":max(sizes,default=0),"embedding_word_average":sum(sizes)/len(sizes) if sizes else 0,"embedding_over_260_words":sum(n>260 for n in sizes),"exact_duplicate_embedding_occurrences":sum(n-1 for n in counts.values()),"issues":issues,"status":"review_required" if issues else "structural_checks_passed","limitations":["Single complete row per chunk; no adaptive multi-row grouping","Definition source substring checks are not semantic validation","Caption hint is the first context paragraph truncated; not a parsed table label","Cell-specific footnotes and scientific notation unresolved","No embeddings or database writes"]}
    out=a.pilot/"scientific_table_chunks_r2"
    out.mkdir(parents=True,exist_ok=True)
    for name,data in (("chunks",chunks),("parents",parents),("summary",summary)):
        (out/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))

if __name__=="__main__":
    main()
