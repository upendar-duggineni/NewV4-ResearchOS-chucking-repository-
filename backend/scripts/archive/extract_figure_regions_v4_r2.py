"""R2 candidate extraction. Retains R1 and never auto-verifies visual identity."""
import argparse,json,re,hashlib,unicodedata
from pathlib import Path
from collections import Counter
import pymupdf as fitz

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def load(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def tok(s): return re.findall(r"\w+",unicodedata.normalize("NFKC",s).casefold())
def grams(t,n=3): return set(zip(*(t[i:] for i in range(n))))
def classify(s):
    lines=[x.strip() for x in s.splitlines() if x.strip()]
    if lines and all(re.fullmatch(r"(?:chr)?[\w]+:\d+:[ACGTN]+:[ACGTN]+",x,re.I) for x in lines):
        return "genetic_variant_labels"
    if lines and all(re.fullmatch(r"[\d\s.,+−–%eE-]+",x) for x in lines):
        return "numeric_labels"
    return "possible_prose_or_annotation" if len(tok(s))>=35 else "short_text_unclassified"

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pilot",type=Path,required=True)
    p.add_argument("--pdf",type=Path,required=True)
    p.add_argument("--dpi",type=int,default=200)
    a=p.parse_args()
    if not 72<=a.dpi<=300: p.error("DPI outside 72-300")
    rows=load(a.pilot/"figure_registry_f2_f3"/"registry.json")
    old=load(a.pilot/"figure_regions_f2_f3"/"regions.json")
    digest=sha(a.pdf)
    if any(r["source_pdf_sha256"]!=digest for r in rows+old): raise ValueError("PDF hash mismatch")
    previous={r["xml_path"]:r for r in old}
    if Counter(r["xml_path"] for r in rows)!=Counter(r["xml_path"] for r in old): raise ValueError("R1 coverage mismatch")
    out=a.pilot/"figure_regions_f2_f3_r2"; out.mkdir(exist_ok=False)
    records=[]
    with fitz.open(a.pdf) as doc:
        for i,r in enumerate(rows,1):
            prior=previous[r["xml_path"]]
            rec={k:v for k,v in prior.items() if k not in {"candidates","status"}}
            rec.update(candidates=[],diagnostics=[])
            for c in prior["candidates"]:
                base=a.pilot/"figure_regions_f2_f3"
                f=base/c["asset"]
                if sha(f)!=c["sha256"]: raise ValueError("R1 crop hash mismatch")
                item=dict(c)
                item["asset"]=str(Path("..")/base.name/c["asset"])
                item["review_overlay"]=str(Path("..")/base.name/c["review_overlay"])
                item["origin"]="r1_reused"
                page=doc[c["page"]-1]; region=fitz.Rect(c["region_bbox"])
                item["text_inventory"]=[{"bbox":list(b[:4]),"text":b[4],"classification":classify(b[4])} for b in page.get_text("blocks") if b[6]==0 and fitz.Rect(b[:4]).intersects(region)]
                item["possible_prose_contamination"]=[b for b in item["text_inventory"] if b["classification"]=="possible_prose_or_annotation"]
                rec["candidates"].append(item)
            if not rec["candidates"]:
                caption=tok(" ".join(r["captions"]))
                target=grams(caption[:65])
                for asset in r["fallback_page_assets"]:
                    number=asset["page"]; page=doc[number-1]
                    blocks=[b for b in page.get_text("blocks") if b[6]==0]
                    matches=[]
                    for b in blocks:
                        t=tok(b[4])
                        # Match caption opening independently of internal XML ID.
                        score=len(target & grams(t[:100]))/max(1,len(target))
                        matches.append((score,b))
                    matches.sort(key=lambda x:x[0],reverse=True)
                    best=matches[0][0] if matches else 0
                    diag={"page":number,"best_caption_overlap":best,"top_text_blocks":[{"score":s,"bbox":list(b[:4]),"text":b[4][:500]} for s,b in matches[:5]],"reason":"caption_not_localized"}
                    rec["diagnostics"].append(diag)
                    if best<0.20: continue
                    cap=fitz.Rect(matches[0][1][:4])
                    bounds=page.rect
                    zones={"above":fitz.Rect(bounds.x0+12,bounds.y0+24,bounds.x1-12,cap.y0-1),"below":fitz.Rect(bounds.x0+12,cap.y1+1,bounds.x1-12,bounds.y1-24),"left":fitz.Rect(bounds.x0+12,bounds.y0+24,cap.x0-1,bounds.y1-24),"right":fitz.Rect(cap.x1+1,bounds.y0+24,bounds.x1-12,bounds.y1-24)}
                    visual=[fitz.Rect(im["bbox"]) for im in page.get_image_info()]+[fitz.Rect(d["rect"]) for d in page.get_drawings()]
                    diag["reason"]="no_visual_zone"
                    for direction,zone in zones.items():
                        if zone.is_empty or zone.width<30 or zone.height<30: continue
                        boxes=[b & zone for b in visual if b.intersects(zone) and b.width>=1 and b.height>=1]
                        if not boxes: continue
                        region=fitz.Rect(boxes[0])
                        for b in boxes[1:]: region |= b
                        region=fitz.Rect(region.x0-18,region.y0-18,region.x1+18,region.y1+18)&zone
                        if region.width<30 or region.height<30: continue
                        stem=f"figure_{i:03d}_page_{number:03d}_{direction}"
                        f=out/(stem+".png")
                        page.get_pixmap(dpi=a.dpi,clip=region,alpha=False).save(str(f))
                        with fitz.open() as review:
                            review.insert_pdf(doc,from_page=number-1,to_page=number-1)
                            rp=review[0]; rp.draw_rect(region,color=(1,0,0),width=1.5); rp.draw_rect(cap,color=(0,0.6,0),width=1.5)
                            rp.get_pixmap(dpi=120,alpha=False).save(str(out/(stem+"_review.png")))
                        inventory=[{"bbox":list(b[:4]),"text":b[4],"classification":classify(b[4])} for b in blocks if fitz.Rect(b[:4]).intersects(region)]
                        rec["candidates"].append({"page":number,"caption_bbox":list(cap),"caption_match_score":best,"region_bbox":list(region),"direction":direction,"asset":f.name,"sha256":sha(f),"review_overlay":stem+"_review.png","text_inventory":inventory,"possible_prose_contamination":[b for b in inventory if b["classification"]=="possible_prose_or_annotation"],"origin":"r2_alternative","status":"manual_review_required"})
                        diag["reason"]="alternative_regions_generated"
            rec["status"]="region_candidate_generated" if rec["candidates"] else "region_unresolved"
            records.append(rec)
    cs=[c for r in records for c in r["candidates"]]
    summary={"figures":len(records),"statuses":dict(Counter(r["status"] for r in records)),"region_candidates":len(cs),"reused_r1_candidates":sum(c["origin"]=="r1_reused" for c in cs),"new_alternative_candidates":sum(c["origin"]=="r2_alternative" for c in cs),"text_classifications":dict(Counter(b["classification"] for c in cs for b in c["text_inventory"])),"candidates_with_possible_prose":sum(bool(c["possible_prose_contamination"]) for c in cs),"verified_visual_identities":0,"limitations":["R1 boundaries reused unchanged","Caption matching uses individual blocks and partial trigram overlap, not full caption reconstruction","Alternative regions are unranked hypotheses and may overlap unrelated content","Text classifications are heuristic; no text removed","No automatic visual verification"]}
    for name,data in [("regions",records),("summary",summary)]:
        (out/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
