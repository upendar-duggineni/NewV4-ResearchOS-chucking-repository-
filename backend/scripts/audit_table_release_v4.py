"""Read-only release audit; semantic review remains separate."""
import argparse,json,hashlib,re,unicodedata
from pathlib import Path
import xml.etree.ElementTree as ET
from collections import Counter
from audit_scientific_tables_scoped_v4 import index,tag,txt

def load(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def sha(s): return hashlib.sha256(s.encode()).hexdigest()
def digits(s): return re.findall(r"[0-9]",unicodedata.normalize("NFKC",s))
def expected(e):
    # Independent traversal using explicit open/close markup boundaries.
    out=[e.text or ""]
    for c in e:
        v=expected(c)
        t=tag(c)
        if t in ("sub","sup"):
            alphabet="0123456789+-−"
            symbols="₀₁₂₃₄₅₆₇₈₉₊₋₋" if t=="sub" else "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻"
            v="".join(symbols[alphabet.index(x)] for x in v) if v and all(x in alphabet for x in v) else ("_(" if t=="sub" else "^(")+v+")"
        out.extend((v,c.tail or ""))
    return "".join(out)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("xml-dir","r2","r3","output"): p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    issues=[]; reviews=[]; counts=Counter(); notation={}; ids=set()
    def fail(reason,**kw): issues.append(dict(reason=reason,**kw))
    def catalog(root):
        result={}
        for path in root.glob("*/table_*/scientific_table_chunks/chunks.json"):
            for c in load(path):
                if c["id"] in result: fail("duplicate_catalog_id",id=c["id"])
                result[c["id"]]=c
        return result
    old=catalog(a.r2); new=catalog(a.r3)
    if old!=new: fail("original_chunk_regression",missing=sorted(old.keys()-new.keys()),extra=sorted(new.keys()-old.keys()),changed=sorted(k for k in old.keys()&new.keys() if old[k]!=new[k]))
    for doc in sorted(a.r3.iterdir()):
        if not doc.is_dir(): continue
        xml=a.xml_dir/(doc.name+".xml")
        nodes={}; root=ET.parse(xml).getroot(); index(root,f"/{tag(root)}[1]",nodes)
        digest=hashlib.sha256(xml.read_bytes()).hexdigest()
        counts["documents"]+=1
        regpath=doc/"terminology_registry.json"
        registry=load(regpath) if regpath.exists() else []
        for d in registry:
            counts["terminology_records"]+=1
            paths=d["source_cell_ids"]
            if len(paths)!=2 or [txt(nodes[x]) for x in paths]!=[d["key"],d["definition"]] or d["source_xml_sha256"]!=digest: fail("terminology_source",document=doc.name,key=d["key"])
        for path in doc.glob("table_*/scientific_table_chunks/chunks_normalized.json"):
            for c in load(path):
                cid=c["id"]; counts["chunks"]+=1
                if cid in ids: fail("duplicate_normalized_id",id=cid)
                ids.add(cid)
                if cid not in new or any(c.get(k)!=v for k,v in new[cid].items()): fail("original_fields_changed",id=cid)
                if c["source_xml_sha256"]!=digest: fail("source_hash",id=cid)
                if len(c["fields"])!=len(c["normalized_fields"]): fail("field_count",id=cid)
                lines=[]
                for f,n in zip(c["fields"],c["normalized_fields"]):
                    cp=f["cell_id"]; e=nodes[cp]; v=expected(e).strip()
                    if txt(e)!=f["value"] or n["normalized_value"]!=v or any(n.get(k)!=val for k,val in f.items()): fail("normalized_field_mismatch",id=cid,path=cp)
                    if digits(v)!=digits(f["value"]): fail("numeric_sequence_changed",id=cid,path=cp)
                    hs=[expected(nodes[h]).strip() for h in f["header_cell_ids"]]
                    if n["normalized_header_path"]!=hs: fail("normalized_header_mismatch",id=cid,path=cp)
                    lines.append(" > ".join(hs)+": "+v)
                    for source in [cp,*f["header_cell_ids"]]:
                        el=nodes[source]
                        if any(tag(x) in ("sub","sup","inline-formula","disp-formula") for x in el.iter()):
                            notation[(doc.name,source)]={"document":doc.name,"path":source,"original":txt(el),"normalized":expected(el).strip(),"raw_xml":ET.tostring(el,encoding="unicode")}
                body="\n".join(" > ".join(f["header_path"])+": "+f["value"] for f in c["fields"])
                normalized=c["text"][:-len(body)]+"\n".join(lines)
                if c["normalized_text"]!=normalized: fail("normalized_serialization",id=cid)
                values="\n".join(f["value"] for f in c["fields"])
                local={d["key"] for d in c["context_definitions"]}
                matched=[d for d in registry if d["key"] not in local and re.search(r"(?<!\w)"+re.escape(d["key"])+r"(?!\w)",values)]
                if matched!=c["document_definitions"]: fail("terminology_matching",id=cid)
                if matched: reviews.append({"reason":"lexical_terminology_context","id":cid,"keys":[d["key"] for d in matched]})
                extra="\n".join(d["key"]+": "+d["definition"] for d in matched)
                emb=normalized+c["embedding_text"][len(c["text"]):]+("\n\nDocument terminology:\n"+extra if extra else "")
                if emb!=c["normalized_embedding_text"] or sha(emb)!=c["normalized_embedding_text_sha256"]: fail("embedding_serialization_or_hash",id=cid)
                counts["embedding_words"]+=len(emb.split())
                counts["oversize_chunks"]+=int(len(emb.split())>260)
                # Preserve qualifier-bearing fields for human review, not automatic interpretation.
                for f in c["fields"]:
                    if re.search(r"\b(?:not|no|without|limited|inferred|proposed|preclinical|in vitro|in vivo|uncertain)\b",f["value"],re.I):
                        reviews.append({"reason":"scientific_qualifier_context","id":cid,"path":f["cell_id"],"text":f["value"]})
    if ids!=set(new): fail("normalized_chunk_coverage",missing=sorted(set(new)-ids),extra=sorted(ids-set(new)))
    report=load(a.r3/"summary.json")
    for key,actual in [("scientific_chunks",len(ids)),("terminology_records",counts["terminology_records"]),("documents",counts["documents"])]:
        if report[key]!=actual: fail("summary_count",metric=key)
    if report["unaccounted_tables"] or report["document_errors"] or report["unsupported_wrappers"] or set(report["table_statuses"])-{"structural_checks_passed","terminology_preserved"}: fail("unresolved_corpus_inventory")
    summary=dict(counts,original_r2_chunks=len(old),original_r3_chunks=len(new),unique_notation_cells=len(notation),review_records=len(reviews),issues=issues,status="review_required" if issues else "automated_checks_passed",limitations=["Independent markup rendering checks representation, not scientific interpretation","Numeric digit sequence is not a full numeric semantics audit","Qualifier and terminology review records require human assessment","Cell-specific footnotes and descriptive evidence definitions remain unresolved"])
    a.output.mkdir(parents=True,exist_ok=False)
    for name,data in [("summary",summary),("notation_review",list(notation.values())),("semantic_review",reviews)]:
        (a.output/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False,indent=2))
if __name__=="__main__": main()
