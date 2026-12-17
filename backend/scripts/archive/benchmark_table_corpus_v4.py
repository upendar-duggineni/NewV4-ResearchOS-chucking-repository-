"""Run T1-T5 per XML in a fresh offline corpus directory."""
import argparse,json,subprocess,sys,time,xml.etree.ElementTree as ET
from pathlib import Path
from collections import Counter
from audit_scientific_tables_v4 import audit,tag

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--xml-dir",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if not a.xml_dir.is_dir(): p.error("XML directory missing")
    files=sorted(a.xml_dir.glob("*.xml"))
    if not files: p.error("No XML files")
    a.output.mkdir(parents=True,exist_ok=False)
    scripts=Path(__file__).resolve().parent
    reports=[]
    for xml in files:
        start=time.perf_counter()
        pilot=a.output/xml.stem; pilot.mkdir()
        r={"document":xml.stem,"source_tables":None,"source_wrappers":None,"status":"failed","stages":[]}
        try:
            root=ET.parse(xml).getroot()
            r["source_tables"]=sum(tag(e)=="table" for e in root.iter())
            r["source_wrappers"]=sum(tag(e)=="table-wrap" for e in root.iter())
            if not r["source_tables"]:
                r.update(audit(xml,pilot))
            else:
                stages=[
                    ("reconstruct_scientific_tables_v4.py",["--xml",str(xml),"--output",str(pilot/"table_reconstruction")],"table_reconstruction"),
                    ("associate_table_context_v4.py",["--input",str(pilot/"table_reconstruction"),"--output",str(pilot/"table_context_association")],"table_context_association"),
                    ("enrich_table_context_v4.py",["--input",str(pilot/"table_context_association"),"--output",str(pilot/"table_context_enrichment")],"table_context_enrichment"),
                    ("chunk_scientific_tables_v4.py",["--pilot",str(pilot)],"scientific_table_chunks"),
                    ("audit_scientific_tables_v4.py",["--xml",str(xml),"--pilot",str(pilot)],"scientific_table_audit")]
                for script,args,folder in stages:
                    t=time.perf_counter()
                    proc=subprocess.run([sys.executable,str(scripts/script),*args],capture_output=True,encoding="utf-8",errors="replace",timeout=300)
                    (pilot/(folder+".log")).write_text(proc.stdout+"\n"+proc.stderr,encoding="utf-8")
                    stage={"name":folder,"returncode":proc.returncode,"seconds":time.perf_counter()-t}
                    r["stages"].append(stage)
                    if proc.returncode: raise RuntimeError(folder+" failed; inspect log")
                    s=json.loads((pilot/folder/"summary.json").read_text(encoding="utf-8-sig"))
                    stage["status"]=s["status"]
                    if folder=="scientific_table_audit": r.update(s)
                    elif folder=="scientific_table_chunks":
                        r["chunk_metrics"]=s
                    if s["status"]!="structural_checks_passed":
                        r["status"]="review_required"; r["blocked_stage"]=folder
                        break
        except Exception as e:
            r["status"]="failed"; r["error"]=str(e)
        r["seconds"]=time.perf_counter()-start
        reports.append(r)
        (pilot/"corpus_document_report.json").write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding="utf-8")
        print(xml.stem,r["status"],flush=True)
    passed=[r for r in reports if r["status"]=="structural_checks_passed"]
    summary={"documents":len(reports),"document_statuses":dict(Counter(r["status"] for r in reports)),"source_tables_inventory":sum(r["source_tables"] or 0 for r in reports),"source_wrappers_inventory":sum(r["source_wrappers"] or 0 for r in reports),"inventory_unknown_documents":sum(r["source_tables"] is None for r in reports),"audited_passing_tables":sum(r["source_tables"] for r in passed),"passing_chunks":sum(r["chunks"] for r in passed),"passing_source_data_cells":sum(r["source_data_cells"] for r in passed),"passing_covered_data_cells":sum(r["covered_data_cells"] for r in passed),"passing_embedding_words":sum(r["chunk_metrics"]["embedding_words"] for r in passed),"passing_oversize_chunks":sum(r["chunk_metrics"]["embedding_over_260_words"] for r in passed),"passing_notation_review_records":sum(len(r["review"]) for r in passed),"seconds":sum(r["seconds"] for r in reports),"documents_detail":reports,"limitations":["Passing-cell totals exclude blocked documents; not corpus-wide coverage","XML only; PDF fallback not tested","Structural pass does not resolve semantic or notation review","No embeddings or storage writes"]}
    (a.output/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in summary.items() if k!="documents_detail"},indent=2))
if __name__=="__main__": main()
