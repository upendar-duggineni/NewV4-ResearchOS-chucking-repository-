"""Audit generated chunks against normalized evidence and parent records."""
import argparse
import json
import hashlib
from collections import Counter
from pathlib import Path
from difflib import SequenceMatcher

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pilot",type=Path,required=True)
    a=p.parse_args()
    def read(path): return json.loads(path.read_text(encoding="utf-8-sig"))
    evidence={r["xml_path"]:r for r in read(a.pilot/"scientific_fidelity"/"normalized_evidence.json") if r["route"] in {"scientific_prose_candidate","scientific_object_candidate"}}
    folder=a.pilot/"scientific_chunks"
    chunks=read(folder/"chunks.json"); parents=read(folder/"parents.json")
    alignment={r["xml_path"]:r for r in read(a.pilot/"pdf_alignment_r2"/"alignment_candidates.json")}
    visual={r["xml_path"]:r for r in read(a.pilot/"visual_evidence"/"manifest.json")}
    issues=[]; outliers=[]; near=[]
    parent_map={r["id"]:r for r in parents}
    def check(ok,reason,record=None):
        if not ok: issues.append({"reason":reason,"id":record})
    check(len({c["id"] for c in chunks+parents})==len(chunks+parents),"duplicate ids")
    check(Counter(path for c in chunks for path in c["source_paths"])==Counter(evidence.keys()),"source coverage")
    for c in chunks+parents:
        paths=c["source_paths"]; cid=c["id"]
        if not paths or any(path not in evidence for path in paths):
            check(False,"unknown or empty source paths",cid); continue
        rs=[evidence[path] for path in paths]
        expected="\n\n".join(r["normalized_text"] for r in rs)
        check(c["text"]==expected,"normalized text mismatch",cid)
        check(c["text_sha256"]==hashlib.sha256(expected.encode()).hexdigest(),"text hash mismatch",cid)
        check(c["word_count"]==len(expected.split()),"word count mismatch",cid)
        check(all(r.get("section_path",[])==c["section_path"] for r in rs),"section mismatch",cid)
        check(c["relationships"]==[x for r in rs for x in r.get("relationships",[])],"relationship mismatch",cid)
        check(c["page_candidates"]==sorted({n for path in paths for n in alignment[path]["candidate_pages"]}),"page candidate mismatch",cid)
        check(c["visual_assets"]==[x for path in paths for x in visual.get(path,{}).get("assets",[])],"visual asset reference mismatch",cid)
        if c["type"]=="scientific_prose":
            check(all(r["route"]=="scientific_prose_candidate" for r in rs),"prose route mismatch",cid)
            parent=parent_map.get(c["parent_id"])
            check(parent is not None and set(paths)<=set(parent["source_paths"]),"parent membership mismatch",cid)
            if not 40<=c["word_count"]<=260: outliers.append(c)
        if c["type"]=="figure_caption":
            check(len(rs)==1 and rs[0]["type"]=="fig","figure source mismatch",cid)
            check(bool(c["visual_assets"]),"missing figure page asset",cid)
    for parent in parents:
        children=[c for c in chunks if c["parent_id"]==parent["id"]]
        check([p for c in children for p in c["source_paths"]]==parent["source_paths"],"parent child order or coverage mismatch",parent["id"])
        check("\n\n".join(c["text"] for c in children)==parent["text"],"parent child text mismatch",parent["id"])
    for i,c in enumerate(chunks):
        for d in chunks[i+1:]:
            x=c["text"].casefold().split(); y=d["text"].casefold().split()
            if min(len(x),len(y))/max(1,len(x),len(y))<.85: continue
            score=SequenceMatcher(None,x,y,autojunk=False).ratio()
            if score>=.85: near.append({"first":c["id"],"second":d["id"],"similarity":round(score,4)})
    summary={"source_records":len(evidence),"chunks":len(chunks),"parents":len(parents),"issues":issues,"size_outliers":len(outliers),"near_duplicate_pairs":len(near),"status":"structural_checks_passed" if not issues else "review_required","limitations":["Comparison against normalized evidence, not independent raw XML fidelity","Near duplicate threshold is heuristic and quadratic in document chunk count","Scientific semantic quality and PDF provenance require separate verification"]}
    out=a.pilot/"scientific_chunk_audit"; out.mkdir(parents=True,exist_ok=True)
    for name,data in (("summary",summary),("size_outliers",outliers),("near_duplicates",near)):
        (out/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
