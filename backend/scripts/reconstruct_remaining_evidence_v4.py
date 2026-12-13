"""Offline remaining-evidence candidates; never infer missing scientific content."""
import argparse,json,hashlib,re
from pathlib import Path
from collections import Counter
import xml.etree.ElementTree as ET
import fitz
def tag(e): return e.tag.rsplit("}",1)[-1]
def dump(p,o): p.write_text(json.dumps(o,ensure_ascii=False,indent=2),encoding="utf-8")
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--xml-dir",type=Path,required=True); p.add_argument("--pdf-dir",type=Path,required=True); p.add_argument("--output",type=Path,required=True)
    a=p.parse_args(); files=sorted(a.xml_dir.glob("*.xml"))
    if not files: p.error("No XML files")
    a.output.mkdir(parents=True,exist_ok=False)
    counts=Counter(); errors=[]; equations=[]; supplements=[]; fallback=[]
    for f in files:
        try:
            root=ET.parse(f).getroot(); digest=sha(f)
            def walk(e,path,owner):
                t=tag(e)
                if t in ("p","sec","fig","table-wrap"): owner=path
                if t in ("disp-formula","inline-formula","supplementary-material"):
                    raw=ET.tostring(e,encoding="unicode")
                    r={"document":f.stem,"source_sha256":digest,"xml_path":path,"owner_path":owner,"kind":t,"raw_xml":raw,"source_text":"".join(e.itertext()),"embed_candidate":False}
                    if t=="supplementary-material":
                        r["references"]=[v for x in e.iter() for k,v in x.attrib.items() if k.rsplit("}",1)[-1]=="href"]
                        r["status"]="attachment_content_not_inspected"; supplements.append(r)
                    else:
                        r["representations"]=[{"type":tag(x),"xml":ET.tostring(x,encoding="unicode")} for x in e.iter() if tag(x) in ("math","tex-math","graphic")]
                        r["status"]="representation_preserved_semantics_pending"; equations.append(r)
                    counts[t]+=1
                seen=Counter()
                for child in e:
                    k=tag(child); seen[k]+=1; walk(child,f"{path}/{k}[{seen[k]}]",owner)
            walk(root,f"/{tag(root)}[1]",None); counts["xml_documents"]+=1
        except Exception as exc: errors.append({"file":f.name,"error":str(exc)})
    xml_ids={f.stem for f in files}
    for f in sorted(a.pdf_dir.glob("*.pdf")):
        if f.stem.split(".")[0] in xml_ids: continue
        try:
            digest=sha(f); pages=[]
            with fitz.open(f) as doc:
                for i,page in enumerate(doc,1):
                    blocks=[]
                    for j,b in enumerate(page.get_text("blocks",sort=True)):
                        if len(b)>6 and b[6]!=0: continue
                        if not b[4].strip(): continue
                        blocks.append({"id":f"{digest}:p{i}:b{j}","bbox":list(b[:4]),"text":b[4],"status":"reading_order_unverified","embed_candidate":False})
                    pages.append({"page":i,"blocks":blocks,"image_regions":len(page.get_image_info()),"vector_objects":len(page.get_drawings()),"ocr_review":not bool(blocks)})
                    counts["pdf_text_blocks"]+=len(blocks)
                counts["pdf_pages"]+=len(pages)
            fallback.append({"document":f.name,"source_sha256":digest,"pages":pages}); counts["pdf_only_documents"]+=1
        except Exception as exc: errors.append({"file":f.name,"error":str(exc)})
    for name,data in [("equations.json",equations),("supplementary_registry.json",supplements),("pdf_fallback_candidates.json",fallback)]: dump(a.output/name,data)
    summary={**counts,"errors":errors,"status":"remaining_evidence_candidates_only","limitations":["Equation representations preserved, mathematical meaning not verified","Supplementary references only; attachments not downloaded","PDF blocks retain page and bbox but reading order and scientific reconstruction unverified","No OCR or visual interpretation","No embeddings or storage writes"]}
    dump(a.output/"summary.json",summary); print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
