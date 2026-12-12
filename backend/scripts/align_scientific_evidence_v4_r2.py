"""Offline alignment candidates with unique anchors and figure label corroboration."""
import argparse
import json
import re
import hashlib
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
import xml.etree.ElementTree as ET
import pymupdf

def tag(e): return e.tag.rsplit("}",1)[-1]
def tokens(s):
    s=unicodedata.normalize("NFKC",s).casefold()
    s=re.sub(r"[-‐\u00ad]\s*\n\s*","",s)
    return re.findall(r"[^\W_]+",s)
def grams(t,n):
    return set(tuple(t[i:i+n]) for i in range(len(t)-n+1))
def plain(e):
    return (e.text or "")+"".join((" " if tag(c) in {"fig","table-wrap","supplementary-material","disp-formula"} else plain(c))+(c.tail or "") for c in e)
def label_key(s):
    m=re.search(r"\b(extended\s+data\s+)?fig(?:ure)?\.?\s*(\d+)\b",s,re.I)
    return (bool(m.group(1)),int(m.group(2))) if m else None
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("pilot","pdf","xml"): p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    def read(p): return json.loads(p.read_text(encoding="utf-8-sig"))
    baseline=read(a.pilot/"pdf_alignment"/"summary.json")
    for name in ("pdf","xml"):
        if hashlib.sha256(getattr(a,name).read_bytes()).hexdigest()!=baseline[name+"_sha256"]: raise ValueError("Source hash mismatch")
    if baseline["identity_status"]!="title_and_doi_match": raise ValueError("Source identity review required")
    records=read(a.pilot/"scientific_fidelity"/"normalized_evidence.json")
    old={r["xml_path"]:r for r in read(a.pilot/"pdf_alignment"/"alignment_candidates.json")}
    nodes={}
    def walk(e,path):
        nodes[path]=e; counts=Counter()
        for c in e:
            k=tag(c); counts[k]+=1; walk(c,f"{path}/{k}[{counts[k]}]")
    root=ET.parse(a.xml).getroot(); walk(root,f"/{tag(root)}[1]")
    pages=[]; blocks=[]; labels=[]
    with pymupdf.open(a.pdf) as doc:
        for page in doc:
            b=[(list(x[:4]),x[4]) for x in page.get_text("blocks") if x[6]==0]
            blocks.append(b)
            pages.append([tokens(page.get_text(sort=s)) for s in (True,False)])
            labels.append({label_key(line) for _,txt in b for line in txt.splitlines() if re.match(r"^\s*(?:extended\s+data\s+)?fig(?:ure)?\.?\s*\d+\s*[.:|]",line,re.I)})
    index={n:defaultdict(set) for n in (3,5,8)}
    for i,variants in enumerate(pages):
        for n in index:
            for g in set().union(*(grams(t,n) for t in variants),*(grams(tokens(txt),n) for _,txt in blocks[i])):
                index[n][g].add(i)
    result=[]
    for r in records:
        if r["route"] not in {"scientific_prose_candidate","scientific_object_candidate"}: continue
        e=nodes[r["xml_path"]]; fig=tag(e)=="fig"
        label=next(("".join(c.itertext()) for c in e if tag(c)=="label"),"")
        text=" ".join("".join(c.itertext()) for c in e if tag(c)=="caption") if fig else plain(e)
        t=tokens(text); source={n:grams(t,n) for n in index}
        candidates=[]
        for i in range(len(pages)):
            matched={n:{g for g in source[n] if i in index[n].get(g,set())} for n in index}
            unique={g for g in matched[8] if len(index[8][g])==1}
            cov={str(n):round(len(matched[n])/max(1,len(source[n])),4) for n in index}
            key=label_key(label) if fig else None
            label_match=bool(key and key in labels[i])
            if not matched[3] and not label_match: continue
            candidates.append({"page":i+1,"coverage":cov,"unique_8gram_anchors":len(unique),"figure_label_match":label_match,"anchor_examples":[" ".join(g) for g in sorted(unique)[:5]]})
        candidates.sort(key=lambda x:(x["figure_label_match"] if fig else False,x["unique_8gram_anchors"],x["coverage"]["5"]),reverse=True)
        best=candidates[0] if candidates else None
        status="review"; selected=[]
        if best:
            rival=candidates[1]["coverage"]["5"] if len(candidates)>1 else 0
            if fig:
                if best["figure_label_match"] and best["unique_8gram_anchors"]>=3 and best["coverage"]["3"]>=.5 and best["coverage"]["5"]-rival>=.15:
                    status="corroborated_caption_candidate"; selected=[best["page"]]
            else:
                if best["unique_8gram_anchors"]>=3 and best["coverage"]["3"]>=.7 and best["coverage"]["5"]-rival>=.15:
                    status="strong_page_candidate"; selected=[best["page"]]
                if len(candidates)>1:
                    other=candidates[1]; pair={best["page"]-1,other["page"]-1}
                    union=sum(bool(index[3].get(g,set()) & pair) for g in source[3])/max(1,len(source[3]))
                    if union>=.7 and union-best["coverage"]["3"]>=.12 and other["unique_8gram_anchors"]>=3 and best["unique_8gram_anchors"]>=3:
                        status="multi_page_candidate"; selected=sorted(x+1 for x in pair)
        result.append({"xml_path":r["xml_path"],"source_id":r.get("source_id"),"route":r["route"],"figure_label":label if fig else None,"status":status,"candidate_pages":selected,"candidates":candidates[:4],"v1_status":old[r["xml_path"]]["status"],"verified_page_provenance":False})
    summary={"records":len(result),"statuses":dict(Counter(r["status"] for r in result)),"figure_statuses":dict(Counter(r["status"] for r in result if r["route"]=="scientific_object_candidate")),"v1_statuses":dict(Counter(r["v1_status"] for r in result)),"review_records":sum(r["status"]=="review" for r in result),"verified_page_provenance":0,"limitations":["Anchor counts overlap and are not independent observations","Thresholds provisional; candidates require verification","Figure label detection can miss alternate formatting","No visual crops or bounding box validation"]}
    out=a.pilot/"pdf_alignment_r2"; out.mkdir(parents=True,exist_ok=True)
    for name,data in (("summary",summary),("alignment_candidates",result),("review",[r for r in result if r["status"]=="review"])):
        (out/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
