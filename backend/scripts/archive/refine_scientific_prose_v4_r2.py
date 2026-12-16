"""Offline candidate refinement from original corpus baseline."""
import argparse,json,re,hashlib
from pathlib import Path
from collections import Counter
ADMIN={"acknowledgements","acknowledgments","funding","competing interests","conflict of interest","conflicts of interest","author contributions","peer review information","keywords","subject terms"}
RESOURCE={"data availability","code availability","supplementary information","reporting summary"}
TRANS=re.compile(r"(?<=[.!?])\s+(?=(?:Second,|Third,|Fourth,|Fifth,|We (?:derived|constructed|developed|performed|conducted|assessed|evaluated|investigated|estimated|examined|tested|analy[sz]ed)\b|[A-Z][a-z]+ et al\. (?:reported|found|demonstrated|showed|observed)\b))")
def wc(s): return len(s.split())
def route(c):
    sec=c["section_path"]
    leaf=(sec[-1] if isinstance(sec,list) and sec else str(sec)).strip().casefold()
    if leaf in ADMIN: return "metadata_candidate",260
    if leaf in RESOURCE: return "resource_candidate",260
    if re.search(r"method|protocol|experimental procedure|statistical analysis",str(sec),re.I): return "methods",450
    return "science",260
def split(s,limit):
    if wc(s)<=limit: return [(0,len(s))]
    pts=[0]+[m.end() for m in TRANS.finditer(s)]+[len(s)]
    best={0:(0,[])}
    for j in range(1,len(pts)):
        for i in range(j):
            if i not in best: continue
            n=wc(s[pts[i]:pts[j]])
            if not 40<=n<=limit: continue
            cost=best[i][0]+(n-min(200,limit))**2+1000
            if j not in best or cost<best[j][0]: best[j]=(cost,best[i][1]+[(pts[i],pts[j])])
    return best.get(len(pts)-1,(0,[(0,len(s))]))[1]
def dump(p,o): p.write_text(json.dumps(o,ensure_ascii=False,indent=2),encoding="utf-8")
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path,required=True); p.add_argument("--output",type=Path,required=True)
    a=p.parse_args(); files=sorted(a.input.glob("*.evidence.json"))
    if not files: p.error("No input files")
    a.output.mkdir(parents=True,exist_ok=False)
    totals=Counter(); issues=[]; review=[]
    for f in files:
        old=json.loads(f.read_text(encoding="utf-8-sig")); new=[]
        for c in old:
            s=c["text"]; kind,limit=route(c); supporting=kind.endswith("_candidate")
            spans=[(0,len(s))] if supporting else split(s,limit)
            totals["original_chunks"]+=1; totals["split_original_chunks"]+=len(spans)>1
            pieces=[]
            for start,end in spans:
                t=s[start:end]; r=dict(c)
                if len(spans)>1: r["id"]=hashlib.sha256(f'{c["id"]}:{start}:{end}'.encode()).hexdigest()
                r.update(text=t,word_count=wc(t),original_chunk_id=c["id"],original_text_span=[start,end],route=kind,preferred_max_words=limit,source_path_scope="inherited_original_chunk" if len(spans)>1 else "original",quality_status="review_required",embed_candidate=False)
                pieces.append(r); new.append(r); totals[kind]+=1
                if supporting or len(spans)>1 or wc(t)>limit or wc(t)<40: review.append({"document":f.name,**r})
            if "".join(r["text"] for r in pieces)!=s: issues.append(c["id"])
        # Reconcile independently from serialized output.
        dump(a.output/f.name,new)
        reread=json.loads((a.output/f.name).read_text(encoding="utf-8"))
        grouped={}
        for r in reread: grouped.setdefault(r["original_chunk_id"],[]).append(r)
        if set(grouped)!={c["id"] for c in old}: issues.append(f.name+":coverage")
        for c in old:
            pos=0
            for r in grouped.get(c["id"],[]):
                start,end=r["original_text_span"]
                if start!=pos or r["text"]!=c["text"][start:end] or r["source_paths"]!=c["source_paths"]: issues.append(r["id"])
                pos=end
            if pos!=len(c["text"]): issues.append(c["id"]+":end")
        totals["documents"]+=1; totals["chunks"]+=len(new)
        scientific=[r for r in new if not r["route"].endswith("_candidate")]
        totals["scientific_candidates"]+=len(scientific)
        totals["above_260_words"]+=sum(wc(r["text"])>260 for r in scientific)
        totals["above_content_limit"]+=sum(wc(r["text"])>r["preferred_max_words"] for r in scientific)
        totals["short"]+=sum(wc(r["text"])<40 for r in scientific)
        totals["exact_duplicate_occurrences"]+=sum(n-1 for n in Counter(r["text"] for r in scientific).values())
    summary={**totals,"span_issues":issues,"review_records":len(review),"status":"candidate_refinement_only","limitations":["Section-based metadata candidates require approval; nothing deleted","Methods limit 450 words is a heuristic","Split paths inherited, not span-local","No raw XML or scientific semantic validation","No embeddings"]}
    dump(a.output/"summary.json",summary); dump(a.output/"review.json",review); print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
