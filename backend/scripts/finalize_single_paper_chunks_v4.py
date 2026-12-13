"""Consolidate audited single-paper candidates without embedding or database writes."""
import argparse,json,hashlib
from pathlib import Path
from collections import Counter
import xml.etree.ElementTree as ET
from benchmark_table_corpus_v4_r3 import normalize,index,tag,txt
def read(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def sha(t): return hashlib.sha256(t.encode()).hexdigest()
def main():
    p=argparse.ArgumentParser(); p.add_argument("--pilot",type=Path,required=True); p.add_argument("--xml",type=Path,required=True); a=p.parse_args()
    base=a.pilot; digest=hashlib.sha256(a.xml.read_bytes()).hexdigest()
    for folder in ("classification_audit_r4","scientific_table_audit","adaptive_chunks_final_r3"):
        report=read(base/folder/"summary.json")
        if report["status"]!="structural_checks_passed": raise ValueError(folder+" failed")
    prose=read(base/"adaptive_chunks_final_r3"/"chunks.json")
    tables=read(base/"scientific_table_chunks"/"chunks.json")
    parents=read(base/"adaptive_chunks_final_r3"/"parents.json")+read(base/"scientific_table_chunks"/"parents.json")
    nodes={}; root=ET.parse(a.xml).getroot(); index(root,f"/{tag(root)}[1]",nodes)
    for c in tables:
        for f in c["fields"]:
            if txt(nodes[f["cell_id"]])!=f["value"]: raise ValueError("Cell source mismatch")
            if [txt(nodes[h]) for h in f["header_cell_ids"]]!=f["header_path"]: raise ValueError("Header source mismatch")
    changes,formula=normalize(tables,nodes,[])
    rows=[]
    for c in prose+tables:
        if c["source_xml_sha256"]!=digest or sha(c["text"])!=c["text_sha256"]: raise ValueError("Source hash mismatch")
        kind="scientific_figure_caption" if c["type"]=="figure_caption" else c["type"]
        t=c.get("normalized_embedding_text",c["text"])
        rows.append(dict(id=c["id"],document=a.xml.stem,kind=kind,text=c["text"],embedding_text_candidate=t,input_sha256=sha(t),source_record=c,production_approved=False,embed_candidate=False))
    if len({r["id"] for r in rows+parents})!=len(rows)+len(parents): raise ValueError("Duplicate IDs")
    if any(c.get("parent_id") and c["parent_id"] not in {p["id"] for p in parents} for c in prose+tables): raise ValueError("Missing parent")
    cells={x for c in tables for x in c["source_cell_ids"]}
    if len(cells)!=read(base/"scientific_table_audit"/"summary.json")["source_data_cells"]: raise ValueError("Cell coverage mismatch")
    summary=dict(chunks=len(rows),kinds=dict(Counter(r["kind"] for r in rows)),parents=len(parents),table_cells=len(cells),normalized_field_occurrences=changes,formula_review_paths=formula,exact_duplicate_embedding_texts=len(rows)-len({r["input_sha256"] for r in rows}),production_approved=0,status="experimental_candidates_ready",limitations=["Semantic review pending","PDF page candidates unverified","Figure captions only","Parent child lists may refer to baseline IDs; use child parent_id","No embeddings or database writes"])
    out=base/"unified_final_v4"; out.mkdir(exist_ok=True)
    for n,v in (("chunks",rows),("parents",parents),("summary",summary)):
        (out/(n+".json")).write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
