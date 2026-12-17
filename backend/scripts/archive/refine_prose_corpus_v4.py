"""Refine oversized prose at explicit transitions; preserve exact source spans."""
import argparse,json,re,hashlib
from pathlib import Path
from collections import Counter
TRANSITION=re.compile(r"(?<=[.!?])\s+(?=(?:Second,|Third,|Fourth,|Fifth,|We (?:derived|constructed|developed|performed|conducted|assessed|evaluated|investigated|estimated|examined|tested|analy[sz]ed)\b))")
def wc(s): return len(s.split())
def split(s):
    if wc(s)<=260: return [(0,len(s))]
    points=[0]+[m.end() for m in TRANSITION.finditer(s)]+[len(s)]
    best={0:(0,[])}
    for j in range(1,len(points)):
        for i in range(j):
            if i not in best: continue
            n=wc(s[points[i]:points[j]])
            if not 40<=n<=260: continue
            cost=best[i][0]+(n-160)**2+1000
            if j not in best or cost<best[j][0]: best[j]=(cost,best[i][1]+[(points[i],points[j])])
    return best.get(len(points)-1,(0,[(0,len(s))]))[1]
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path,required=True); p.add_argument("--output",type=Path,required=True)
    a=p.parse_args(); files=sorted(a.input.glob("*.evidence.json"))
    if not files: p.error("No input chunks")
    a.output.mkdir(parents=True,exist_ok=False)
    totals=Counter(); issues=[]; review=[]
    for f in files:
        old=json.loads(f.read_text(encoding="utf-8-sig")); new=[]
        for c in old:
            s=c["text"]; spans=split(s); totals["original_chunks"]+=1
            totals["split_original_chunks"]+=len(spans)>1
            pieces=[]
            for start,end in spans:
                t=s[start:end]; r=dict(c)
                if len(spans)>1:
                    r.update(id=hashlib.sha256(f'{c["id"]}:{start}:{end}'.encode()).hexdigest(),text=t,word_count=wc(t),source_path_scope="inherited_original_chunk_not_span_verified")
                r.update(original_chunk_id=c["id"],original_text_span=[start,end],quality_status="semantic_review_required" if len(spans)>1 else "candidate_only")
                pieces.append(r); new.append(r)
                if len(spans)>1 or wc(t)<40 or wc(t)>260: review.append({"document":f.name,"id":r["id"],"original_chunk_id":c["id"],"word_count":wc(t),"text":t,"reason":"split_boundary" if len(spans)>1 else "size_outlier"})
            if "".join(r["text"] for r in pieces)!=s: issues.append(c["id"])
        totals["documents"]+=1; totals["chunks"]+=len(new)
        totals["oversize"]+=sum(wc(c["text"])>260 for c in new)
        totals["short"]+=sum(wc(c["text"])<40 for c in new)
        totals["exact_duplicate_occurrences"]+=sum(n-1 for n in Counter(c["text"] for c in new).values())
        (a.output/f.name).write_text(json.dumps(new,ensure_ascii=False,indent=2),encoding="utf-8")
    summary={**totals,"span_issues":issues,"review_records":len(review),"status":"boundary_candidates_only","limitations":["Explicit transition rules only","Unsplit oversized chunks retained","Split source paths inherited, not span-local","Scientific boundary review required","No embedding or storage writes"]}
    for name,obj in [("summary.json",summary),("boundary_review.json",review)]: (a.output/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
