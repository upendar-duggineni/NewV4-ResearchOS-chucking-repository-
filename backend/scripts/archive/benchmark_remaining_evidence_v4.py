"""Offline evidence inventory. No inferred equations or supplementary contents."""
import argparse,json,hashlib,re
from pathlib import Path
from collections import Counter
import xml.etree.ElementTree as ET
import pymupdf as fitz

def tag(e): return e.tag.rsplit("}",1)[-1]
def walk(e,p):
    yield p,e
    counts=Counter()
    for c in e:
        n=tag(c); counts[n]+=1
        yield from walk(c,f"{p}/{n}[{counts[n]}]")
def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1048576),b""): h.update(b)
    return h.hexdigest()
def dump(p,o): p.write_text(json.dumps(o,ensure_ascii=False,indent=2),encoding="utf-8")
def xml_inventory(p,out):
    root=ET.parse(p).getroot(); nodes=dict(walk(root,f"/{tag(root)}[1]"))
    digest=sha(p); records=[]
    for path,e in nodes.items():
        kind=tag(e)
        if kind not in {"disp-formula","inline-formula","supplementary-material"}: continue
        fid=e.get("id")
        refs=[{"path":q,"text":"".join(n.itertext())} for q,n in nodes.items() if tag(n)=="xref" and fid and fid in n.get("rid","").split()]
        representations=[{"path":q,"type":tag(n),"xml":ET.tostring(n,encoding="unicode")} for q,n in nodes.items() if q.startswith(path+"/") and tag(n) in {"math","tex-math","graphic","inline-graphic","media"}]
        links=[{"path":q,"attributes":n.attrib} for q,n in nodes.items() if (q==path or q.startswith(path+"/")) and any(k.endswith("href") for k in n.attrib)]
        owner=next((q for q in sorted(nodes,key=len,reverse=True) if path.startswith(q+"/") and tag(nodes[q]) in {"p","sec","fig","table-wrap"}),None)
        records.append({"id":hashlib.sha256((digest+path).encode()).hexdigest(),"kind":kind,"source_xml_sha256":digest,"path":path,"source_id":fid,"owner_path":owner,"raw_xml":ET.tostring(e,encoding="unicode"),"source_text":"".join(e.itertext()),"representations":representations,"links":links,"references":refs,"status":"external_content_unverified" if kind=="supplementary-material" else "notation_review_required","embed_candidate":False})
    expected=Counter(tag(e) for e in root.iter() if tag(e) in {"disp-formula","inline-formula","supplementary-material"})
    actual=Counter(r["kind"] for r in records)
    dump(out/"evidence.json",records)
    return {"document":p.stem,"source_counts":dict(expected),"accounted_counts":dict(actual),"issues":[] if expected==actual else ["object_count_mismatch"]}
def pdf_inventory(p,out):
    digest=sha(p); pages=[]
    with fitz.open(p) as doc:
        for page in doc:
            blocks=[]
            for b in page.get_text("blocks"):
                if b[6]!=0: continue
                s=b[4]
                blocks.append({"id":f"p{page.number+1}:b{b[5]}","bbox":list(b[:4]),"text":s,"kind":"caption_candidate" if re.match(r"\s*(?:fig(?:ure)?\.?|table)\s+\d+",s,re.I) else "unclassified_text","embed_candidate":False})
            images=[{"bbox":list(x["bbox"]),"width":x["width"],"height":x["height"]} for x in page.get_image_info()]
            drawings=page.get_drawings()
            pages.append({"page":page.number+1,"page_rect":list(page.rect),"blocks":blocks,"image_regions":images,"vector_drawing_count":len(drawings),"ocr_review_required":not any(b["text"].strip() for b in blocks)})
    dump(out/"pages.json",{"source_pdf_sha256":digest,"pages":pages})
    return {"document":p.name,"pages":len(pages),"text_blocks":sum(len(x["blocks"]) for x in pages),"image_regions":sum(len(x["image_regions"]) for x in pages),"vector_drawing_objects":sum(x["vector_drawing_count"] for x in pages),"ocr_review_pages":sum(x["ocr_review_required"] for x in pages),"status":"layout_inventory_only"}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ["xml-dir","pdf-dir","output"]: p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args(); xmls=sorted(a.xml_dir.glob("*.xml")); pdfs=sorted(a.pdf_dir.glob("*.pdf"))
    if not xmls or not pdfs: p.error("Expected XML and PDF input files")
    a.output.mkdir(parents=True,exist_ok=False)
    reports=[]; fallback=[]; errors=[]
    for x in xmls:
        out=a.output/x.stem; out.mkdir()
        try: reports.append(xml_inventory(x,out))
        except Exception as exc: errors.append({"document":x.name,"error":str(exc)})
    names={x.stem.casefold() for x in xmls}
    for f in pdfs:
        if f.stem.split(".")[0].casefold() in names: continue
        out=a.output/(f.stem+"_pdf_fallback"); out.mkdir()
        try: fallback.append(pdf_inventory(f,out))
        except Exception as exc: errors.append({"document":f.name,"error":str(exc)})
    totals=Counter()
    for r in reports: totals.update(r["accounted_counts"])
    summary={"xml_documents":len(xmls),"processed_xml_documents":len(reports),"evidence_counts":dict(totals),"pdf_fallback_documents":fallback,"documents_with_accounting_issues":sum(bool(r["issues"]) for r in reports),"errors":errors,"documents":reports,"status":"inventory_only","limitations":["Formula XML preserved but mathematical semantics not validated","Supplementary links only; no attachment acquisition","PDF fallback inventories layout, not reconstructed evidence","Filename matching does not establish article identity","No OCR, embeddings or storage writes"]}
    dump(a.output/"summary.json",summary)
    print(json.dumps({k:v for k,v in summary.items() if k!="documents"},indent=2))
if __name__=="__main__": main()
