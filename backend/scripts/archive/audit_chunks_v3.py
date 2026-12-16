"""Diagnostic audit of existing V3 preview artifacts; no external services."""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

SIGNAL=re.compile(r"\b(?:patients|significantly|expression|knockdown|increased|decreased|hazard ratio|confidence interval)\b|\bp\s*[<=>]",re.I)
REFERENCE=re.compile(r"\b(?:doi:|doi\.org|pmid:|pubmed|crossref)\b",re.I)

def audit(doc):
    chunks=doc["chunks"]
    primary=[c for c in chunks if c["kind"]!="micro"]
    sizes=[len(c["text"].split()) for c in primary]
    candidates=[]
    for p in doc["deferred"]:
        text=p["text"]
        if len(text.split())>=20 and SIGNAL.search(text):
            candidates.append({"section":p["section"],"reason":p["reason"],"text":text,"sources":p["sources"],"reference_marker":bool(REFERENCE.search(text))})
    counts=Counter(c["text"] for c in chunks)
    return {"document_id":doc["document_id"],"primary_chunks":len(primary),"short_primary_under_40":sum(n<40 for n in sizes),"short_child_under_40":sum(c["kind"]=="child" and len(c["text"].split())<40 for c in primary),"mean_primary_words":round(sum(sizes)/len(sizes),2) if sizes else 0,"repeated_text_occurrences":sum(n-1 for n in counts.values()),"deferred_candidate_count":len(candidates),"deferred_candidates":candidates}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--input",type=Path,default=Path("data/chunking_v3_refined"))
    p.add_argument("--output",type=Path,default=Path("data/audit_v3"))
    a=p.parse_args()
    paths=sorted(a.input.glob("*.chunks.json"))
    if not paths: p.error("No chunk preview files found")
    a.output.mkdir(parents=True,exist_ok=True)
    rows=[]
    for path in paths:
        result=audit(json.loads(path.read_text(encoding="utf-8")))
        (a.output/(path.name+".audit.json")).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        row={"filename":path.name,**{k:v for k,v in result.items() if k!="deferred_candidates"}}
        rows.append(row)
        print(json.dumps(row))
    (a.output/"summary.json").write_text(json.dumps(rows,indent=2),encoding="utf-8")

if __name__=="__main__": main()
