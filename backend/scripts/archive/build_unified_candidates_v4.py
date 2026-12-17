"""Build a candidate catalog, not an embedding-ready release."""
import argparse,json,hashlib
from pathlib import Path
from collections import Counter
def load(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def save(p,x): p.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding="utf-8")
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data",type=Path,default=Path("data/v4_diagnostics"))
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args(); d=a.data
    prose=d/"prose_corpus_refined_v4_r2"; tables=d/"table_corpus_benchmark_v4_r3"; visual=d/"visual_corpus_benchmark_v4_run2"; remaining=d/"remaining_evidence_reconstructed_v4"
    catalog=[]; supporting=[]; issues=[]
    def add(doc,kind,r,source):
        text=r["text"]; embedding=r.get("normalized_embedding_text",r.get("embedding_text",text))
        if not isinstance(text,str) or not text.strip() or not isinstance(embedding,str) or not embedding.strip(): raise ValueError("Empty candidate")
        uid=hashlib.sha256(json.dumps([doc,kind,r["id"]],ensure_ascii=False).encode()).hexdigest()
        catalog.append({"id":uid,"document":doc,"kind":kind,"text":text,"embedding_text_candidate":embedding,"text_sha256":hashlib.sha256(text.encode()).hexdigest(),"source_record_id":r["id"],"source_file":str(source),"source_record":r,"quality_status":"review_required","embed_candidate":False})
    for f in sorted(prose.glob("*.evidence.json")):
        doc=f.name.split(".")[0]
        for r in load(f):
            if r["route"].endswith("_candidate"): supporting.append({"document":doc,"source_file":str(f),"record":r})
            else: add(doc,"scientific_prose",r,f)
    for f in sorted(tables.rglob("chunks_normalized.json")):
        doc=f.relative_to(tables).parts[0]
        for r in load(f): add(doc,"scientific_table_row",r,f)
    for f in sorted(visual.rglob("caption_chunks.json")):
        doc=f.relative_to(visual).parts[0]
        for r in load(f): add(doc,"scientific_figure_caption",r,f)
    counts=Counter(r["kind"] for r in catalog)
    expected={"scientific_prose":871,"scientific_table_row":397,"scientific_figure_caption":104}
    if dict(counts)!=expected: issues.append({"expected":expected,"actual":dict(counts)})
    if len(supporting)!=11: issues.append("supporting_count_mismatch")
    ids=Counter(r["id"] for r in catalog)
    if any(n>1 for n in ids.values()): issues.append("duplicate_ids")
    groups={}
    for r in catalog: groups.setdefault((r["document"],r["text_sha256"]),[]).append(r["id"])
    duplicates=[v for v in groups.values() if len(v)>1]
    registries={name:load(remaining/name) for name in ("equations.json","supplementary_registry.json","pdf_fallback_candidates.json")}
    if [len(v) for v in registries.values()]!=[39,67,1]: issues.append("remaining_registry_count_mismatch")
    a.output.mkdir(parents=True,exist_ok=False)
    save(a.output/"chunks.json",catalog); save(a.output/"supporting.json",supporting); save(a.output/"remaining_registries.json",registries); save(a.output/"duplicate_review.json",duplicates)
    summary={"documents":len({r["document"] for r in catalog}),"counts":dict(counts),"total_candidates":len(catalog),"supporting_records":len(supporting),"exact_duplicate_groups_within_document":len(duplicates),"registry_counts":{k:len(v) for k,v in registries.items()},"embedding_ready":0,"issues":issues,"status":"candidate_catalog_only" if not issues else "review_required","limitations":["Expected counts fixed to pilot corpus","Exact duplicates flagged not removed; no near duplicate validation","Source records retained, provenance not independently verified","PDF, equation and supplementary registries not promoted","No embeddings or database writes"]}
    save(a.output/"summary.json",summary); print(json.dumps(summary,indent=2))
    if issues: raise SystemExit(1)
if __name__=="__main__": main()
