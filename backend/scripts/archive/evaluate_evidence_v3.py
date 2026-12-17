"""Evaluate independently verified evidence quotes against preview chunks."""
import argparse
import json
import math
import re
import unicodedata
from collections import Counter
from pathlib import Path

def normalize(text):
    return " ".join(unicodedata.normalize("NFKC",text).casefold().split())

def tokens(text):
    return re.findall(r"\w+",normalize(text))

def evaluate(documents,cases,k=10):
    records=[]
    parents={}
    for doc in documents:
        for p in doc["parents"]:
            parents[p["id"]]=p
        for c in doc["chunks"]:
            records.append(c)
    if not records: raise ValueError("No chunks")
    bags=[Counter(tokens(c["text"])) for c in records]
    lengths=[sum(b.values()) for b in bags]
    avg=sum(lengths)/len(lengths) or 1
    df=Counter(t for b in bags for t in b)
    rows=[]
    for case in cases:
        quote=normalize(case["quote"])
        if len(quote)<20: raise ValueError("Evidence quote must contain at least 20 characters")
        def matches(p):
            return p["document_id"]==case["document_id"] and quote in normalize(p["text"]) and (case.get("page") is None or any(s["page"]==case["page"] for s in p["sources"]))
        relevant={pid for pid,p in parents.items() if matches(p)}
        q=set(tokens(case["question"]))
        scores=[]
        for i,b in enumerate(bags):
            score=sum(math.log(1+(len(bags)-df[t]+.5)/(df[t]+.5))*b[t]*2.2/(b[t]+1.2*(.25+.75*lengths[i]/avg)) for t in q if b[t])
            scores.append(score)
        ranked=sorted(range(len(records)),key=lambda i:(-scores[i],records[i]["id"]))
        selected=[]
        seen=set()
        for i in ranked:
            pid=records[i]["parent_id"]
            if scores[i]<=0: break
            if pid not in seen:
                seen.add(pid)
                selected.append(records[i])
            if len(selected)==k: break
        rank=next((i for i,c in enumerate(selected,1) if c["parent_id"] in relevant),None)
        rows.append({"question":case["question"],"evidence_present":bool(relevant),"direct_chunk_present":any(matches(c) for c in records),"hit":rank is not None,"rank":rank,"status":"hit" if rank else "ranking_miss" if relevant else "quote_not_found","retrieved":[{"id":c["id"],"document_id":c["document_id"],"section":c["section"],"sources":c["sources"]} for c in selected]})
    n=len(rows)
    return {"cases":n,"k":k,"evidence_availability":sum(r["evidence_present"] for r in rows)/n,"hit_rate_at_k":sum(r["hit"] for r in rows)/n,"mrr_at_k":sum(1/r["rank"] for r in rows if r["rank"])/n,"results":rows}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--input",type=Path,default=Path("data/chunking_v3_merged"))
    p.add_argument("--cases",type=Path,required=True)
    p.add_argument("--output",type=Path,default=Path("data/evidence_v3_results.json"))
    p.add_argument("--k",type=int,default=10)
    a=p.parse_args()
    cases=json.loads(a.cases.read_text(encoding="utf-8"))
    if not cases or a.k<1: p.error("Nonempty cases and positive k required")
    docs=[json.loads(f.read_text(encoding="utf-8")) for f in sorted(a.input.glob("*.chunks.json"))]
    result=evaluate(docs,cases,a.k)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k!="results"},indent=2))

if __name__=="__main__": main()
