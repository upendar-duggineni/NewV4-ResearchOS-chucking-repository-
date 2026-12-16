"""Offline PDF alignment candidates; no visual interpretation or database writes."""
import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path
import xml.etree.ElementTree as ET
import pymupdf

def tokens(s):
    s=unicodedata.normalize("NFKC",s).casefold()
    s=re.sub(r"[-‐]\s*\n\s*","",s)
    return re.findall(r"[^\W_]+",s)
def grams(s,n=5):
    t=tokens(s)
    return set(tuple(t[i:i+n]) for i in range(len(t)-n+1))
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("pilot","pdf","xml"):
        p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    def read(path):
        return json.loads(path.read_text(encoding="utf-8-sig"))
    def sha(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    source=a.pilot/"scientific_fidelity"
    baseline=read(a.pilot/"summary.json")
    if sha(a.pdf)!=baseline["pdf_sha256"] or sha(a.xml)!=baseline["xml_sha256"]:
        raise ValueError("Source hash mismatch")
    if sha(a.xml)!=read(source/"summary.json")["xml_sha256"]:
        raise ValueError("Normalized evidence XML mismatch")
    records=read(source/"normalized_evidence.json")
    root=ET.parse(a.xml).getroot()
    def tag(e): return e.tag.rsplit("}",1)[-1]
    title=next(("".join(e.itertext()) for e in root.iter() if tag(e)=="article-title"),"")
    doi=next(("".join(e.itertext()) for e in root.iter() if tag(e)=="article-id" and e.get("pub-id-type")=="doi"),"")
    with pymupdf.open(a.pdf) as doc:
        pages=[p.get_text(sort=True) for p in doc]
        inventory=[{"page":i+1,"raster_regions":len(p.get_image_info()),"vector_paths":len(p.get_drawings())} for i,p in enumerate(doc)]
    front=" ".join(pages[:2])
    title_match=bool(title and " ".join(tokens(title)) in " ".join(tokens(front)))
    doi_match=bool(doi and doi.casefold() in re.sub(r"\s+","",front.casefold()))
    pg=[grams(s) for s in pages]
    result=[]
    for r in records:
        if r["route"] not in {"scientific_prose_candidate","scientific_object_candidate"}: continue
        g=grams(r.get("source_text",r.get("text","")))
        scores=[len(g & x)/len(g) if g else 0 for x in pg]
        ranked=sorted(range(len(scores)),key=lambda i:(-scores[i],i))
        candidates=[{"page":i+1,"coverage":round(scores[i],4)} for i in ranked[:3] if scores[i]>0]
        pairs=[(len(g & (pg[i]|pg[i+1]))/len(g),i) for i in range(len(pg)-1)] if g else []
        best_pair=max(pairs,default=(0,0))
        best=scores[ranked[0]] if ranked else 0
        second=scores[ranked[1]] if len(ranked)>1 else 0
        status="strong_page_candidate" if best>=0.65 and best-second>=0.15 else "review"
        result.append({"xml_path":r["xml_path"],"route":r["route"],"source_id":r.get("source_id"),"page_candidates":candidates,"adjacent_page_candidate":{"pages":[best_pair[1]+1,best_pair[1]+2],"coverage":round(best_pair[0],4)} if pairs else None,"status":status,"visual_status":"not_analyzed" if r["type"]=="fig" else "not_applicable"})
    summary={"pages":len(pages),"pdf_sha256":sha(a.pdf),"xml_sha256":sha(a.xml),"title_match":title_match,"doi_match":doi_match,"identity_status":"title_and_doi_match" if title_match and doi_match else "review","aligned_candidates":len(result),"statuses":dict(Counter(r["status"] for r in result)),"figure_statuses":dict(Counter(r["status"] for r in result if r["visual_status"]=="not_analyzed")),"limitations":["Five-token overlap is heuristic, not verified page provenance","Adjacent-page candidates require review","Raster regions and vector paths are not figure boundaries","No figure crop or visual interpretation performed"]}
    out=a.pilot/"pdf_alignment"
    out.mkdir(parents=True,exist_ok=True)
    for name,data in (("summary",summary),("alignment_candidates",result),("page_inventory",inventory),("review",[r for r in result if r["status"]=="review"])):
        (out/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__":
    main()
