"""Read-only preparation of two additional experimental publications."""
import argparse, json, hashlib, re
from pathlib import Path
from collections import Counter
import numpy as np

def load(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))

def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--catalog",type=Path,required=True)
    p.add_argument("--manifest",type=Path,required=True)
    p.add_argument("--vectors",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    wanted={"PMC11985341","PMC8509789"}
    def doc(r):
        m=re.search(r"PMC\d+",r["document"])
        if not m: raise ValueError("Missing publication ID")
        return m.group()
    catalog=load(a.catalog)
    manifest=load(a.manifest)
    lookup={r["id"]:r for r in catalog}
    if len(lookup)!=len(catalog): raise ValueError("Duplicate catalog IDs")
    with np.load(a.vectors,allow_pickle=False) as z:
        ids=z["ids"].tolist()
        vectors=z["vectors"]
    if len(set(ids))!=len(ids) or vectors.shape!=(len(ids),768): raise ValueError("Invalid vectors")
    if ids!=[r["id"] for r in manifest]: raise ValueError("Manifest/vector order mismatch")
    selected=[]; indices=[]; counts=Counter()
    for i,r in enumerate(manifest):
        if doc(r) not in wanted: continue
        c=lookup[r["id"]]
        if c["document"]!=r["document"] or c["kind"]!=r["kind"]: raise ValueError("Source mismatch")
        if c["embedding_text_candidate"]!=r["text"] or sha(r["text"])!=r["input_sha256"]: raise ValueError("Input mismatch")
        if r["model"]!="gemini-embedding-2" or r["dimensions"]!=768: raise ValueError("Model mismatch")
        v=vectors[i]
        if not np.isfinite(v).all() or np.linalg.norm(v)==0: raise ValueError("Invalid vector")
        selected.append({"publication_id":doc(r),"chunk_id":r["id"],"kind":c["kind"],"text":c["text"],"embedding_text":r["text"],"embedding_input_sha256":r["input_sha256"],"source_record":c["source_record"],"source_file":c["source_file"],"production_approved":False})
        indices.append(i); counts[doc(r)]+=1
    if set(counts)!=wanted: raise ValueError("Missing requested publication")
    a.output.mkdir(parents=True,exist_ok=True)
    (a.output/"chunks.json").write_text(json.dumps(selected,ensure_ascii=False,indent=2),encoding="utf-8")
    np.savez_compressed(a.output/"vectors.npz",ids=np.asarray([r["chunk_id"] for r in selected]),vectors=vectors[indices].astype("<f4"))
    summary={"publications":dict(counts),"chunks":len(selected),"kinds":dict(Counter(r["kind"] for r in selected)),"reused_vectors":len(selected),"api_calls":0,"database_writes":0,"production_approved":0,"status":"experimental_corpus_subset_prepared","limitations":["Existing corpus baseline, not full single-paper visual completion pipeline","No new source or scientific verification"]}
    (a.output/"summary.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
