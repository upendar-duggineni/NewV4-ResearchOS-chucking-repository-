"""Read-only catalog audit against upstream artifacts; not a semantic release gate."""
import argparse,json,hashlib
from pathlib import Path
from collections import Counter,defaultdict
from difflib import SequenceMatcher
def load(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data",type=Path,default=Path("data/v4_diagnostics"))
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args(); d=a.data; u=d/"unified_candidates_v4"
    rows=load(u/"chunks.json"); supporting=load(u/"supporting.json")
    expected={}; issues=[]; reviews=[]; groups=defaultdict(list)
    def register(f,kind,doc):
        for r in load(f):
            k=(doc,kind,r["id"])
            if k in expected: issues.append(["duplicate_upstream_id",k])
            expected[k]=r
    for f in sorted((d/"prose_corpus_refined_v4_r2").glob("*.evidence.json")):
        for r in load(f):
            k=(f.name.split(".")[0],"supporting" if r["route"].endswith("_candidate") else "scientific_prose",r["id"])
            if k in expected: issues.append(["duplicate_upstream_id",k])
            expected[k]=r
    for folder,pattern,kind in [("table_corpus_benchmark_v4_r3","chunks_normalized.json","scientific_table_row"),("visual_corpus_benchmark_v4_run2","caption_chunks.json","scientific_figure_caption")]:
        base=d/folder
        for f in sorted(base.rglob(pattern)): register(f,kind,f.relative_to(base).parts[0])
    seen=Counter(); ids=Counter()
    for r in rows:
        k=(r["document"],r["kind"],r["source_record_id"]); seen[k]+=1; ids[r["id"]]+=1
        src=expected.get(k)
        if src is None or src!=r["source_record"]: issues.append(["source_record_mismatch",k]); continue
        if r["text"]!=src["text"] or r["text_sha256"]!=hashlib.sha256(src["text"].encode()).hexdigest(): issues.append(["text_mismatch",k])
        if r["embedding_text_candidate"]!=src.get("normalized_embedding_text",src.get("embedding_text",src["text"])): issues.append(["embedding_text_mismatch",k])
        if r["embed_candidate"] is not False: issues.append(["unexpected_promotion",k])
        groups[r["document"]].append(r)
    for r in supporting:
        k=(r["document"],"supporting",r["record"]["id"]); seen[k]+=1
        if expected.get(k)!=r["record"]: issues.append(["supporting_mismatch",k])
    if set(seen)!=set(expected) or any(n!=1 for n in seen.values()): issues.append("upstream_coverage_mismatch")
    if any(n!=1 for n in ids.values()): issues.append("duplicate_catalog_ids")
    for name,records in load(u/"remaining_registries.json").items():
        if records!=load(d/"remaining_evidence_reconstructed_v4"/name): issues.append(["registry_mismatch",name])
    for doc,rs in groups.items():
        tokens=[r["text"].casefold().split() for r in rs]
        for i,x in enumerate(tokens):
            for j in range(i):
                y=tokens[j]
                if min(len(x),len(y))/max(1,len(x),len(y))<.85: continue
                score=SequenceMatcher(None,x,y,autojunk=False).ratio()
                if score>=.85: reviews.append({"document":doc,"ids":[rs[j]["id"],rs[i]["id"]],"similarity":score,"reason":"near_duplicate_candidate"})
    summary={"documents":len(groups),"catalog_records":len(rows),"supporting_records":len(supporting),"upstream_records":len(expected),"accounted_records":len(seen),"near_duplicate_pairs":len(reviews),"issues":issues,"embedding_ready":0,"status":"artifact_checks_passed" if not issues else "review_required","limitations":["Upstream artifact reconciliation only, not raw-source verification","Near duplicates within documents only; no automatic deletion","No semantic approval or embedding calls"]}
    a.output.mkdir(parents=True,exist_ok=False)
    for name,obj in [("summary.json",summary),("near_duplicate_review.json",reviews)]: (a.output/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
    if issues: raise SystemExit(1)
if __name__=="__main__": main()
