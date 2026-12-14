import argparse
import hashlib
import json
import re
from pathlib import Path
import xml.etree.ElementTree as ET
import pymupdf as fitz

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--pilot",type=Path,required=True)
    p.add_argument("--pdf",type=Path,required=True)
    p.add_argument("--xml",type=Path,required=True)
    a=p.parse_args()
    out=a.pilot/"visual_assets_reconstructed_v4_r2"
    out.mkdir(parents=True,exist_ok=True)
    root=ET.parse(a.xml).getroot()
    pdf=fitz.open(a.pdf)
    digest=hashlib.sha256(a.pdf.read_bytes()).hexdigest()
    xml_digest=hashlib.sha256(a.xml.read_bytes()).hexdigest()
    def tag(n): return n.tag.split("}")[-1]
    def text(n): return " ".join("".join(n.itertext()).split()) if n is not None else ""
    figures=[n for n in root.iter() if tag(n)=="fig"]
    rows=[]
    used=set()
    for fig in figures:
        label=text(next((n for n in fig if tag(n)=="label"),None))
        caption=text(next((n for n in fig if tag(n)=="caption"),None))
        number=re.fullmatch(r"(?:Fig(?:ure)?\.?\s*)(\d+)\.?",label,re.I)
        matches=[]
        if number:
            pattern=re.compile(r"^\s*Fig(?:ure)?\.?\s*"+number[1]+r"\s*\.",re.I)
            for i,page in enumerate(pdf):
                for b in page.get_text("blocks"):
                    if b[6]==0 and pattern.match(b[4]):
                        matches.append((i,b[:4]))
        row=dict(figure_id=fig.get("id"),label=label,caption=caption,
                 pdf_sha256=digest,xml_sha256=xml_digest,
                 caption_candidates=[dict(page=i+1,bbox=list(b)) for i,b in matches],
                 asset_candidates=[],verification_status="pending",
                 embed_candidate=False,scientific_claims=[])
        if len(matches)==1:
            i,b=matches[0]
            for j in (i,i-1):
                if j<0: continue
                for info in pdf[j].get_image_info():
                    rect=fitz.Rect(info["bbox"])
                    if rect.get_area()<0.08*pdf[j].rect.get_area(): continue
                    if j==i and rect.y1>b[1]+3: continue
                    if j!=i and rect.y1<pdf[j].rect.height*.65: continue
                    row["asset_candidates"].append(dict(page=j+1,bbox=list(rect),
                        width=info["width"],height=info["height"]))
            # Prefer a unique same-page image immediately above its caption.
            # Keep all original candidates for audit; never certify identity here.
            close=[x for x in row["asset_candidates"]
                   if x["page"]==i+1 and -3<=b[1]-x["bbox"][3]<=24
                   and min(b[2],x["bbox"][2])>max(b[0],x["bbox"][0])]
            eligible=close if len(close)==1 else row["asset_candidates"]
            row["selection_rule"]="unique_adjacent_same_page" if len(close)==1 else "unique_candidate"
            if len(eligible)==1:
                asset=eligible[0]
                row["selected_asset"]=asset
                key=(asset["page"],tuple(asset["bbox"]))
                if key not in used:
                    used.add(key)
                    path=out/("figure_"+number[1]+".png")
                    pdf[asset["page"]-1].get_pixmap(matrix=fitz.Matrix(2,2),
                        clip=fitz.Rect(asset["bbox"]),alpha=False).save(path)
                    asset["file"]=path.name
                    asset["sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
                    row["status"]="unique_raster_candidate"
                else: row["status"]="shared_region_review"
            else: row["status"]="ambiguous_or_vector_only_review"
        else: row["status"]="caption_location_review"
        rows.append(row)
    resolved=[r for r in rows if r["status"]=="unique_raster_candidate"]
    summary=dict(source_figures=len(figures),accounted_figures=len(rows),
        unique_raster_candidates=len(resolved),
        cross_page_candidates=sum(r["selected_asset"]["page"]!=r["caption_candidates"][0]["page"] for r in resolved),
        unresolved_figures=len(rows)-len(resolved),verified_visual_claims=0,
        embedding_ready=0,api_calls=0,database_writes=0,
        status="visual_asset_candidates_ready")
    for name,data in (("figures",rows),("summary",summary)):
        (out/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__":
    main()
