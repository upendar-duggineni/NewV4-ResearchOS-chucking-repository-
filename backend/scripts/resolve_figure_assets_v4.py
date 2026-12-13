"""F2/F3: resolve assets from an article-specific extracted source package.
No network access, archive extraction, or inferred visual identity.
"""
import argparse,json,hashlib
from pathlib import Path
from collections import Counter
from urllib.parse import unquote,urlsplit
import xml.etree.ElementTree as ET
from PIL import Image

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def tag(e): return e.tag.rsplit("}",1)[-1]
def walk(e,path):
    yield path,e
    counts=Counter()
    for c in e:
        n=tag(c); counts[n]+=1
        yield from walk(c,f"{path}/{n}[{counts[n]}]")
def load(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pilot",type=Path,required=True)
    p.add_argument("--xml",type=Path,required=True)
    p.add_argument("--asset-dir",type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.asset_dir and not a.asset_dir.is_dir(): p.error("Asset directory must exist")
    source=load(a.pilot/"figure_inventory_f1"/"figures.json")
    nodes=dict(walk(ET.parse(a.xml).getroot(),"/article[1]"))
    xml_hash=sha(a.xml)
    if Counter(r["xml_path"] for r in source)!=Counter([k for k,v in nodes.items() if tag(v)=="fig"]): raise ValueError("Figure inventory mismatch")
    files=[f for f in a.asset_dir.rglob("*") if f.is_file() and f.resolve().is_relative_to(a.asset_dir.resolve())] if a.asset_dir else []
    by_name={}
    for f in files: by_name.setdefault(f.name,[]).append(f)
    a.output.mkdir(parents=True,exist_ok=False)
    records=[]; issues=[]
    for r in source:
        path=r["xml_path"]; e=nodes[path]
        if r["source_xml_sha256"]!=xml_hash or r["source_id"]!=e.get("id"): raise ValueError("Source identity mismatch")
        captions=["".join(c.itertext()) for c in e if tag(c)=="caption"]
        if captions!=r["captions"]: raise ValueError("Caption mismatch")
        refs=[]; candidates=[]
        for g in r["graphic_references"]:
            href=g["attributes"].get("{http://www.w3.org/1999/xlink}href") or g["attributes"].get("href")
            ref={"reference":g,"href":href,"status":"unresolved","assets":[]}
            if href:
                u=urlsplit(href)
                name=Path(unquote(u.path)).name
                matches=by_name.get(name,[]) if not u.scheme and not u.netloc else []
                if not matches and name and not Path(name).suffix and not u.scheme and not u.netloc:
                    matches=[f for f in files if f.stem==name]
                for f in matches:
                    try:
                        if f.stat().st_size>100*1024*1024: raise ValueError("Asset exceeds size limit")
                        with Image.open(f) as im:
                            w,h=im.size; fmt=im.format
                            if w*h>50_000_000: raise ValueError("Image pixel limit exceeded")
                            im.verify()
                        item={"relative_path":str(f.relative_to(a.asset_dir)),"sha256":sha(f),"width":w,"height":h,"format":fmt,"href":href}
                        ref["assets"].append(item)
                    except Exception as exc:
                        ref.setdefault("errors",[]).append(str(exc))
                if len(matches)==1 and len(ref["assets"])==1:
                    ref["status"]="filename_matched_candidate"
                    candidates.extend(ref["assets"])
                elif matches: ref["status"]="ambiguous_or_invalid"
            refs.append(ref)
        unique={c["sha256"]:c for c in candidates}
        ranked=sorted(unique.values(),key=lambda c:(c["width"]*c["height"],c["sha256"]),reverse=True)
        # Resolution is a ranking heuristic, not proof that alternatives are equivalent.
        selected=ranked[0] if ranked else None
        records.append({"xml_path":path,"source_id":r["source_id"],"source_xml_sha256":xml_hash,"source_pdf_sha256":r["source_pdf_sha256"],"captions":captions,"labels":r["labels"],"references":r["references"],"graphic_resolution":refs,"candidate_original_asset":selected,"alternative_candidates":ranked[1:],"fallback_page_assets":r["candidate_assets"],"status":"original_asset_candidate" if selected else "pdf_region_extraction_required","verified_visual_identity":False,"license_status":"not_verified","embed_candidate":False})
    summary={"figures":len(records),"graphic_references":sum(len(r["graphic_resolution"]) for r in records),"reference_statuses":dict(Counter(g["status"] for r in records for g in r["graphic_resolution"])),"figure_statuses":dict(Counter(r["status"] for r in records)),"captions_source_matched":len(records),"verified_visual_identities":0,"issues":issues,"limitations":["Local article-specific package required for original assets","Filename matches and resolution ranking are candidates only","No license or package identity verification","No PDF crops or visual interpretation performed"]}
    for name,obj in [("registry",records),("summary",summary)]:
        (a.output/(name+".json")).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
