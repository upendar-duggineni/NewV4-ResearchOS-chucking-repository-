"""Offline XML/PDF visual evidence benchmark. Candidates, not verified visual semantics."""
import argparse,collections,hashlib,json,re,unicodedata
from pathlib import Path
import xml.etree.ElementTree as ET
import fitz

def tag(e): return e.tag.rsplit("}",1)[-1]
def walk(e,path):
    yield path,e
    counts=collections.Counter()
    for c in e:
        n=tag(c); counts[n]+=1
        yield from walk(c,f"{path}/{n}[{counts[n]}]")
def txt(e): return " ".join("".join(e.itertext()).split())
def tok(s): return re.findall(r"\w+",unicodedata.normalize("NFKC",s).casefold())
def grams(s,n=3):
    t=tok(s); return set(zip(*(t[i:] for i in range(n))))
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def dump(p,o): p.write_text(json.dumps(o,ensure_ascii=False,indent=2),encoding="utf-8")
def classify(s):
    rules={"graph":r"\b(plot|histogram|curve|axis|scatter|bar chart|heatmap|manhattan)\b","network":r"\b(network|nodes|edges|chord diagram)\b","diagram":r"\b(schema|schematic|diagram|workflow|mechanism)\b","microscopy":r"\b(microscopy|micrograph|staining|histology)\b"}
    return [k for k,v in rules.items() if re.search(v,s,re.I)] or ["unknown"]
def label_kind(s):
    if re.fullmatch(r"(?:chr)?\w+:\d+:[ACGTN]+:[ACGTN]+",s.strip(),re.I): return "variant"
    if re.fullmatch(r"[\d\s.,+−–%eE-]+",s.strip()): return "numeric"
    return "unclassified"
def process(xml,pdf,out,dpi):
    root=ET.parse(xml).getroot(); nodes=dict(walk(root,f"/{tag(root)}[1]"))
    figs={p:e for p,e in nodes.items() if tag(e)=="fig"}
    xhash=sha(xml); phash=sha(pdf) if pdf else None
    records=[]; chunks=[]; reviews=[]; issues=[]
    doc=fitz.open(pdf) if pdf else None
    try:
        pages=[]
        if doc:
            for page in doc:
                blocks=[b for b in page.get_text("blocks") if b[6]==0]
                pages.append([(b,grams(b[4])) for b in blocks])
        for i,(path,e) in enumerate(figs.items(),1):
            fid=e.get("id"); captions=[txt(c) for c in e if tag(c)=="caption"]
            labels=[txt(c) for c in e if tag(c)=="label"]
            caption=" ".join(captions); label=" ".join(labels)
            rid=hashlib.sha256((xhash+path).encode()).hexdigest()
            refs=[{"path":p,"text":txt(n)} for p,n in nodes.items() if tag(n)=="xref" and fid and fid in n.get("rid","").split()]
            graphics=[{"path":p,"attributes":n.attrib} for p,n in nodes.items() if p.startswith(path+"/") and tag(n) in {"graphic","inline-graphic","media"}]
            # Panel labels are author-caption hypotheses, not segmented assets.
            panels=[{"label":m.group(1),"caption_offset":m.start(1),"status":"caption_marker_candidate"} for m in re.finditer(r"(?:^|[.;]\s*|\s)([a-z]),\s+(?=[A-Z])",caption)]
            rec={"id":rid,"xml_path":path,"source_id":fid,"source_xml_sha256":xhash,"source_pdf_sha256":phash,"labels":labels,"captions":captions,"references":refs,"graphics":graphics,"panel_candidates":panels,"visual_types":classify(caption),"assets":[],"verified_visual_identity":False,"graph_values_verified":False,"diagram_relationships_verified":False}
            target=grams(" ".join(tok(caption)[:45])); ranked=[]
            if doc and target:
                for pn,blocks in enumerate(pages):
                    for j,(b,g) in enumerate(blocks):
                        # Adjacent blocks may contain split caption columns.
                        union=g | (blocks[j+1][1] if j+1<len(blocks) else set())
                        score=len(target&union)/len(target)
                        if score>=.25: ranked.append((score,pn,j,b))
            ranked.sort(key=lambda x:(-x[0],x[1],x[2]))
            rec["caption_candidates"]=[{"page":pn+1,"score":s,"bbox":list(b[:4]),"text":b[4]} for s,pn,j,b in ranked[:5]]
            if ranked:
                score,pn,j,b=ranked[0]; page=doc[pn]; cap=fitz.Rect(b[:4])
                # Preserve full page as a loss-minimizing fallback; region is provisional.
                zones={"above":fitz.Rect(0,0,page.rect.width,cap.y0),"below":fitz.Rect(0,cap.y1,page.rect.width,page.rect.height)}
                visual=[fitz.Rect(v["bbox"]) for v in page.get_image_info()]+[fitz.Rect(v["rect"]) for v in page.get_drawings()]
                zones["full_page"]=page.rect
                for direction,zone in zones.items():
                    if zone.is_empty or zone.height<30: continue
                    if direction!="full_page" and not any(v.intersects(zone) for v in visual): continue
                    f=out/f"fig_{i:03d}_p{pn+1:03d}_{direction}.png"
                    page.get_pixmap(dpi=dpi,clip=zone,alpha=False).save(str(f))
                    words=[{"bbox":list(w[:4]),"text":w[4],"kind":label_kind(w[4])} for w in page.get_text("words") if fitz.Rect(w[:4]).intersects(zone)]
                    rec["assets"].append({"file":f.name,"sha256":sha(f),"page":pn+1,"bbox":list(zone),"scope":direction,"text_labels":words,"status":"unverified"})
            rec["status"]="visual_candidate" if rec["assets"] else "visual_unresolved"
            records.append(rec)
            # Caption is the only text promoted to chunk candidate. No guessed chart values.
            if caption:
                text=" ".join(x for x in [label,caption] if x)
                chunks.append({"id":rid+":caption","figure_id":rid,"type":"scientific_figure_caption","text":text,"text_sha256":hashlib.sha256(text.encode()).hexdigest(),"source_xml_sha256":xhash,"source_paths":[path],"references":refs,"embed_candidate":True,"visual_semantics_verified":False,"word_count":len(text.split())})
            reviews.append({"figure_id":rid,"source_id":fid,"reasons":["visual_identity_and_boundaries","panel_boundaries","graph_or_diagram_semantics"]+([] if rec["assets"] else ["missing_visual_candidate"])})
        # Reparse source for accounting and exact caption/hash checks.
        independent=dict(walk(ET.parse(xml).getroot(),f"/{tag(root)}[1]"))
        expected={p for p,e in independent.items() if tag(e)=="fig"}
        if collections.Counter(r["xml_path"] for r in records)!=collections.Counter(expected): issues.append("figure_coverage")
        byid={c["figure_id"]:c for c in chunks}
        for r in records:
            e=independent[r["xml_path"]]
            if r["captions"]!=[txt(c) for c in e if tag(c)=="caption"]: issues.append("caption_mismatch:"+r["id"])
            expected_text=" ".join(x for x in [" ".join(r["labels"])," ".join(r["captions"])] if x)
            if any(r["captions"]) and (r["id"] not in byid or byid[r["id"]]["text"]!=expected_text): issues.append("chunk_mismatch:"+r["id"])
            for asset in r["assets"]:
                if sha(out/asset["file"])!=asset["sha256"]: issues.append("asset_hash:"+r["id"])
        dump(out/"figures.json",records); dump(out/"caption_chunks.json",chunks); dump(out/"review.json",reviews)
        return {"document":xml.stem,"pdf":str(pdf) if pdf else None,"identity_status":"filename_match_only" if pdf else "pdf_missing","source_figures":len(figs),"accounted_figures":len(records),"figures_with_candidates":sum(bool(r["assets"]) for r in records),"unresolved_figures":sum(not r["assets"] for r in records),"caption_chunks":len(chunks),"panel_marker_candidates":sum(len(r["panel_candidates"]) for r in records),"verified_visual_identities":0,"verified_graph_values":0,"verified_diagram_relationships":0,"issues":issues}
    finally:
        if doc: doc.close()
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--xml-dir",type=Path,required=True); p.add_argument("--pdf-dir",type=Path,required=True); p.add_argument("--output",type=Path,required=True); p.add_argument("--pmc"); p.add_argument("--dpi",type=int,default=150)
    a=p.parse_args()
    if not 72<=a.dpi<=300: p.error("DPI must be 72-300")
    xmls=sorted(a.xml_dir.glob("*.xml")); pdfs=sorted(a.pdf_dir.glob("*.pdf"))
    if a.pmc: xmls=[x for x in xmls if x.stem==a.pmc]
    if not xmls: p.error("No matching XML files")
    a.output.mkdir(parents=True,exist_ok=False)
    reports=[]; errors=[]; matched=set()
    for xml in xmls:
        candidates=[p for p in pdfs if p.stem.split(".")[0].casefold()==xml.stem.casefold()]
        pdf=candidates[0] if len(candidates)==1 else None
        if pdf: matched.add(pdf)
        out=a.output/xml.stem; out.mkdir()
        try: reports.append(process(xml,pdf,out,a.dpi))
        except Exception as exc: errors.append({"document":xml.stem,"error":str(exc)})
    keys=["source_figures","accounted_figures","figures_with_candidates","unresolved_figures","caption_chunks","panel_marker_candidates","verified_visual_identities","verified_graph_values","verified_diagram_relationships"]
    summary={"xml_documents":len(xmls),"processed_documents":len(reports),**{k:sum(r[k] for r in reports) for k in keys},"errors":errors,"documents_with_audit_issues":sum(bool(r["issues"]) for r in reports),"pdfs_not_matched":[p.name for p in pdfs if p not in matched],"documents":reports,"status":"candidate_benchmark_only","limitations":["PDF identity based on filename only","No original graphic acquisition","Caption candidates use partial text overlap","Regions are coarse alternatives, not verified crops","Panel markers and visual types are caption-derived hypotheses","No graph digitization or diagram relationship inference","Audit checks accounting and hashes, not scientific semantics","PDF-only documents listed but not processed"]}
    dump(a.output/"summary.json",summary); print(json.dumps({k:v for k,v in summary.items() if k!="documents"},indent=2))
if __name__=="__main__": main()
