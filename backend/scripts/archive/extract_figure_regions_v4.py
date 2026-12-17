"""Offline PDF figure region candidates; no automatic visual verification."""
import argparse,json,re,hashlib
from pathlib import Path
from collections import Counter
import pymupdf as fitz

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def tokens(s): return re.findall(r"\w+",s.casefold())
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pilot",type=Path,required=True)
    p.add_argument("--pdf",type=Path,required=True)
    p.add_argument("--dpi",type=int,default=200)
    a=p.parse_args()
    if not 72<=a.dpi<=300: p.error("DPI outside 72-300")
    rows=json.loads((a.pilot/"figure_registry_f2_f3"/"registry.json").read_text(encoding="utf-8-sig"))
    digest=sha(a.pdf)
    if any(r["source_pdf_sha256"]!=digest for r in rows): raise ValueError("PDF hash mismatch")
    out=a.pilot/"figure_regions_f2_f3"; out.mkdir(exist_ok=False)
    records=[]
    with fitz.open(a.pdf) as doc:
        for i,r in enumerate(rows,1):
            rec={"xml_path":r["xml_path"],"source_id":r["source_id"],"source_pdf_sha256":digest,"source_xml_sha256":r["source_xml_sha256"],"captions":r["captions"],"candidates":[],"verified_visual_identity":False,"embed_candidate":False}
            label=" ".join(r["labels"])
            lt=tokens(label)
            # Accept Fig / Figure variants and Extended Data labels.
            lt=["fig" if t=="figure" else t for t in lt]
            caption=tokens(" ".join(r["captions"]))
            for asset in r["fallback_page_assets"]:
                number=asset["page"]; page=doc[number-1]
                blocks=page.get_text("blocks")
                matches=[]
                for b in blocks:
                    if len(b)>6 and b[6]!=0: continue
                    bt=["fig" if t=="figure" else t for t in tokens(b[4])]
                    if not lt or bt[:len(lt)]!=lt: continue
                    prefix=bt[len(lt):len(lt)+20]
                    score=len(set(prefix)&set(caption[:60]))/max(1,len(set(prefix)))
                    if score>=0.45 and len(prefix)>=4: matches.append((score,fitz.Rect(b[:4])))
                if not matches: continue
                matches.sort(key=lambda x:x[0],reverse=True)
                score,cap=matches[0]
                # Conservative search above caption; exclude narrow page margins.
                search=fitz.Rect(page.rect.x0+12,page.rect.y0+24,page.rect.x1-12,cap.y0-1)
                if search.is_empty: continue
                visual=[]
                for im in page.get_image_info():
                    box=fitz.Rect(im["bbox"]) & search
                    if box.width>=8 and box.height>=8: visual.append(box)
                raster_count=len(visual)
                for d in page.get_drawings():
                    box=fitz.Rect(d["rect"])
                    if not box.intersects(search): continue
                    box=box & search
                    if box.width>=1 and box.height>=1: visual.append(box)
                if not visual: continue
                region=fitz.Rect(visual[0])
                for box in visual[1:]: region |= box
                # Include nearby text labels by retaining the full visual width
                # and space up to the caption; this can include unrelated prose.
                region=fitz.Rect(search.x0,max(search.y0,region.y0-18),search.x1,search.y1)
                if region.is_empty or region.height<12: continue
                stem=f"figure_{i:03d}_page_{number:03d}"
                crop=out/(stem+".png")
                page.get_pixmap(dpi=a.dpi,clip=region,alpha=False).save(str(crop))
                # Annotate a separate in-memory page copy, never the source PDF.
                with fitz.open() as review:
                    review.insert_pdf(doc,from_page=number-1,to_page=number-1)
                    rp=review[0]
                    rp.draw_rect(region,color=(1,0,0),width=1.5)
                    rp.draw_rect(cap,color=(0,0.6,0),width=1.5)
                    overlay=out/(stem+"_review.png")
                    rp.get_pixmap(dpi=120,alpha=False).save(str(overlay))
                prose=[]
                for b in blocks:
                    if len(b)>6 and b[6]!=0: continue
                    if len(tokens(b[4]))>=35 and fitz.Rect(b[:4]).intersects(region):
                        prose.append({"bbox":list(b[:4]),"text":b[4]})
                rec["candidates"].append({"page":number,"caption_bbox":list(cap),"caption_match_score":score,"caption_match_count":len(matches),"region_bbox":list(region),"raster_regions":raster_count,"visual_region_count":len(visual),"asset":crop.name,"sha256":sha(crop),"review_overlay":overlay.name,"possible_prose_contamination":prose,"status":"manual_review_required"})
            rec["status"]="region_candidate_generated" if rec["candidates"] else "region_unresolved"
            records.append(rec)
    summary={"figures":len(records),"statuses":dict(Counter(r["status"] for r in records)),"region_candidates":sum(len(r["candidates"]) for r in records),"candidates_with_possible_prose":sum(bool(c["possible_prose_contamination"]) for r in records for c in r["candidates"]),"verified_visual_identities":0,"limitations":["Caption-above-region heuristic assumes figure above caption","Full-width candidates may include unrelated prose or neighboring figures","Vector strokes and labels may extend beyond candidate bounds","No panel separation or semantic verification","Unresolved figures remain in registry"]}
    for name,data in [("regions",records),("summary",summary)]:
        (out/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
