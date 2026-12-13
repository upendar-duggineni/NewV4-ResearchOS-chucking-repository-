"""Render candidate figure pages for review, without claiming figure segmentation."""
import argparse
import hashlib
import json
from pathlib import Path
from collections import Counter
import pymupdf

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pilot",type=Path,required=True)
    p.add_argument("--pdf",type=Path,required=True)
    p.add_argument("--dpi",type=int,default=150)
    a=p.parse_args()
    if not 72<=a.dpi<=300: raise ValueError("DPI must be between 72 and 300")
    def read(path): return json.loads(path.read_text(encoding="utf-8-sig"))
    digest=hashlib.sha256(a.pdf.read_bytes()).hexdigest()
    if digest!=read(a.pilot/"pdf_alignment"/"summary.json")["pdf_sha256"]:
        raise ValueError("PDF hash mismatch")
    align=read(a.pilot/"pdf_alignment_r2"/"alignment_candidates.json")
    evidence={r["xml_path"]:r for r in read(a.pilot/"scientific_fidelity"/"normalized_evidence.json")}
    out=a.pilot/"visual_evidence"; out.mkdir(parents=True,exist_ok=True)
    assets=out/"pages"; assets.mkdir(exist_ok=True)
    manifest=[]; rendered={}
    with pymupdf.open(a.pdf) as doc:
        for r in align:
            if r["route"]!="scientific_object_candidate" or evidence[r["xml_path"]]["type"]!="fig": continue
            e=evidence[r["xml_path"]]
            if e["type"]!="fig": continue
            refs=[]
            for number in r["candidate_pages"]:
                if not 1<=number<=len(doc): raise ValueError("Invalid page")
                if number not in rendered:
                    page=doc[number-1]
                    pix=page.get_pixmap(dpi=a.dpi,alpha=False)
                    path=assets/f"page_{number:03d}.png"; pix.save(str(path))
                    rendered[number]={"page":number,"asset":str(path.relative_to(out)),"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"width":pix.width,"height":pix.height,"dpi":a.dpi,"scope":"full_page","page_rect":list(page.rect)}
                refs.append(rendered[number])
            manifest.append({"xml_path":r["xml_path"],"source_id":r.get("source_id"),"figure_label":r.get("figure_label"),"caption_text":e.get("normalized_text"),"relationships":e.get("relationships",[]),"alignment_status":r["status"],"assets":refs,"pdf_sha256":digest,"visual_status":"pending_visual_review" if refs else "missing_page_candidate","verified_page_provenance":False,"figure_bbox":None})
    summary={"figures":len(manifest),"unique_pages_rendered":len(rendered),"figures_with_page_assets":sum(bool(r["assets"]) for r in manifest),"statuses":dict(Counter(r["visual_status"] for r in manifest)),"verified_figure_crops":0,"pdf_sha256":digest,"limitations":["Full-page review images are not isolated figures","No graph interpretation or numerical extraction performed","Manual or validated automated review required"]}
    for name,data in (("manifest",manifest),("summary",summary)):
        (out/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
