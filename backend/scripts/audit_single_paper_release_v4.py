"""Read-only single-paper release audit and evidence review inventory."""
import argparse, hashlib, json
from pathlib import Path
from collections import Counter
import xml.etree.ElementTree as ET
import numpy as np
import pymupdf as fitz

def read(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def sha(t): return hashlib.sha256(t.encode()).hexdigest()
def tag(e): return e.tag.split("}")[-1]
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--pilot",type=Path,required=True)
    p.add_argument("--xml",type=Path,required=True)
    p.add_argument("--pdf",type=Path,required=True)
    a=p.parse_args()
    b=a.pilot
    old=read(b/"unified_final_v4/chunks.json")
    new=read(b/"unified_final_v4_r2/chunks.json")
    manifest=read(b/"embeddings_final_v4/manifest.json")
    ms=read(b/"embeddings_final_v4/summary.json")
    issues=[]
    if hashlib.sha256((b/"embeddings_final_v4/manifest.json").read_bytes()).hexdigest()!=ms["manifest_sha256"]: issues.append("manifest_hash")
    m={r["id"]:r for r in manifest}
    o={r["id"]:r for r in old}
    n={r["id"]:r for r in new}
    if len(o)!=len(old) or len(n)!=len(new) or len(m)!=len(manifest): issues.append("duplicate_ids")
    if set(m)!=set(o): issues.append("baseline_manifest_ids")
    for i,r in o.items():
        if i not in m or m[i]["text"]!=r["embedding_text_candidate"] or m[i]["input_sha256"]!=sha(r["embedding_text_candidate"]): issues.append("manifest_input:"+i)
    with np.load(b/"embeddings_final_v4/vectors.npz",allow_pickle=False) as f:
        ids=f["ids"].tolist(); v=f["vectors"]
        if len(ids)!=len(m) or set(ids)!=set(m) or v.shape!=(len(m),768) or not np.isfinite(v).all() or np.any(np.linalg.norm(v.astype(float),axis=1)==0): issues.append("vector_integrity")
    root=ET.parse(a.xml).getroot()
    nodes={}
    def walk(e,path):
        nodes[path]=e
        counts=Counter()
        for c in e:
            t=tag(c); counts[t]+=1; walk(c,path+"/"+t+"["+str(counts[t])+"]")
    walk(root,"/"+tag(root)+"[1]")
    digest=hashlib.sha256(a.xml.read_bytes()).hexdigest()
    reports={}
    for name,rows in (("baseline",old),("revision",new)):
        folder="unified_final_v4" if name=="baseline" else "unified_final_v4_r2"
        parents=read(b/folder/"parents.json")
        parent_ids={r["id"] for r in parents}
        cells=set(); paths=set(); missing=[]; bad=[]
        for r in rows:
            c=r["source_record"]
            if c["source_xml_sha256"]!=digest or sha(r["text"])!=c["text_sha256"] or sha(r["embedding_text_candidate"])!=r["input_sha256"]: bad.append(r["id"])
            if c.get("parent_id") and c["parent_id"] not in parent_ids: missing.append(r["id"])
            cells.update(c.get("source_cell_ids",[])); paths.update(c.get("source_paths",[]))
        absent=sorted((cells|paths)-nodes.keys())
        reports[name]={"chunks":len(rows),"kinds":dict(Counter(r["kind"] for r in rows)),"parents":len(parents),"unique_table_cells":len(cells),"source_paths":len(paths),"missing_source_paths":absent,"missing_parent_targets":missing,"hash_failures":bad,"duplicate_inputs":len(rows)-len({r["input_sha256"] for r in rows})}
        if absent or missing or bad: issues.append(name+"_integrity")
    objects=[]
    for path,e in nodes.items():
        if tag(e) in {"fig","table-wrap","inline-formula","disp-formula","supplementary-material"}:
            objects.append({"path":path,"kind":tag(e),"id":e.get("id"),"text":" ".join("".join(e.itertext()).split()),"links":[v for c in e.iter() for k,v in c.attrib.items() if k.endswith("}href") or k=="href"],"verification_status":"pending"})
    with fitz.open(a.pdf) as pdf:
        pages=len(pdf)
    changed=[{"id":i,"source_text_changed":o[i]["text"]!=n[i]["text"],"embedding_input_changed":o[i]["input_sha256"]!=n[i]["input_sha256"],"baseline_text":o[i]["embedding_text_candidate"],"revision_text":n[i]["embedding_text_candidate"]} for i in sorted(o.keys()&n.keys()) if o[i]["input_sha256"]!=n[i]["input_sha256"] or o[i]["text"]!=n[i]["text"]]
    result={"pdf_pages":pages,"xml_objects":dict(Counter(r["kind"] for r in objects)),"versions":reports,"unchanged_ids":len(o.keys()&n.keys()),"added_ids":len(n.keys()-o.keys()),"removed_ids":len(o.keys()-n.keys()),"changed_common_ids":len(changed),"changed_source_texts":sum(r["source_text_changed"] for r in changed),"issues":issues,"semantic_review":"pending","atlas_readback":"not_run","api_calls":0,"database_writes":0}
    out=b/"phase2_phase3_audit"; out.mkdir(exist_ok=True)
    for name,value in (("summary",result),("object_review",objects),("revision_changes",changed)):
        (out/(name+".json")).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,indent=2))
if __name__=="__main__": main()
