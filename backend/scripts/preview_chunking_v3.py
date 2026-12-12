import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from app.scientific_extraction_v31 import extract_pdf
from app.scientific_structure_v3 import reconstruct, merge_tables
from app.scientific_chunking_v3 import build_chunks
from app.chunk_quality_v3 import validate, estimate
from app.scientific_preparation_v3 import prepare, coverage
from app.scientific_tables_v3 import extract_tables

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--input",type=Path,default=Path("knowledge_base"))
    p.add_argument("--pdf",action="append",type=Path)
    p.add_argument("--output",type=Path,default=Path("data/chunking_v3"))
    p.add_argument("--no-tables",action="store_true")
    a=p.parse_args()
    paths=a.pdf or sorted(a.input.glob("*.pdf"))
    if not paths: p.error("No PDFs found")
    a.output.mkdir(parents=True,exist_ok=True)
    rows=[]
    for i,path in enumerate(paths,1):
        extracted=extract_pdf(path)
        tables,warnings=([],[]) if a.no_tables else extract_tables(path)
        structured=prepare(merge_tables(reconstruct(extracted),tables))
        result=build_chunks(structured,hashlib.sha256(path.read_bytes()).hexdigest())
        errors=validate(result)
        row={"filename":path.name,"pages":len(extracted["pages"]),"parents":len(result["parents"]),"chunks":len(result["chunks"]),"types":dict(Counter(c["kind"] for c in result["chunks"])),"deferred":len(result["deferred"]),"errors":errors,**estimate(result),**coverage(structured,result),**structured['preparation']}
        row["table_warnings"]=warnings
        rows.append(row)
        def strip(records):
            out=[]
            for r in records:
                c=dict(r)
                if c.get("assets"):
                    c["assets"]=[{k:v for k,v in asset.items() if k!="data"} for asset in c["assets"]]
                out.append(c)
            return out
        dumpable={**result,"parents":strip(result["parents"]),"chunks":strip(result["chunks"]),"deferred":strip(result["deferred"])}
        (a.output/f"{i:02d}_{path.stem}.chunks.json").write_text(json.dumps(dumpable,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps(row))
    total=sum(r["parent_bytes"]+r["chunk_bytes_with_vectors"] for r in rows)
    deferred=sum(r["deferred_bytes"] for r in rows)
    summary={"papers":rows,"projected_200_parent_chunk_mib":round(total/len(rows)*200/1048576,2),"projected_200_deferred_mib":round(deferred/len(rows)*200/1048576,2),"scope":"BSON parents and embedded chunks only; excludes pages, deferred records, indexes and operational overhead"}
    (a.output/"summary.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in summary.items() if k!="papers"}))
    if any(r["errors"] for r in rows): raise SystemExit(1)

if __name__=="__main__": main()
