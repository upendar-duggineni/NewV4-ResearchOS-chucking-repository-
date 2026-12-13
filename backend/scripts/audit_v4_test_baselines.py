"""Read-only regression gate for measured V4 corpus baselines."""
import argparse,json
from pathlib import Path
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data",type=Path,default=Path("data/v4_diagnostics"))
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    specs=[
      ("table_release","table_release_audit_v4",{"documents":20,"chunks":397,"terminology_records":33,"issues":[]}),
      ("visual_candidates","visual_corpus_benchmark_v4_run2",{"processed_documents":20,"source_figures":104,"accounted_figures":104,"figures_with_candidates":104,"errors":[],"documents_with_audit_issues":0}),
      ("remaining_inventory","remaining_evidence_benchmark_v4",{"processed_xml_documents":20,"evidence_counts":{"supplementary-material":67,"disp-formula":1,"inline-formula":38},"errors":[],"documents_with_accounting_issues":0})
    ]
    results=[]
    for name,folder,expected in specs:
        path=a.data/folder/"summary.json"
        try:
            actual=json.loads(path.read_text(encoding="utf-8-sig"))
            differences=[{"field":k,"expected":v,"actual":actual.get(k)} for k,v in expected.items() if actual.get(k)!=v]
            results.append({"test":name,"source":str(path),"status":"baseline_match" if not differences else "review_required","differences":differences})
        except Exception as exc: results.append({"test":name,"status":"blocked","reason":str(exc)})
    report={"tests":results,"baseline_matches":sum(r["status"]=="baseline_match" for r in results),"status":"baseline_checks_only","pending":["corpus adaptive text","visual semantics","equation semantics","supplementary contents","PDF reconstruction","unified schema","independent quality audit","retrieval","incremental ingestion","storage","scale"],"limitations":["Compares saved summaries, does not rerun extraction or independently validate source evidence","Expected counts fixed to current corpus"]}
    a.output.parent.mkdir(parents=True,exist_ok=True)
    with a.output.open("x",encoding="utf-8") as f: json.dump(report,f,indent=2)
    print(json.dumps(report,indent=2))
if __name__=="__main__": main()
