"""Run the researcher's 10 questions and score the answers (0/1/2 per expected point).

Expected points/criteria are used ONLY for scoring, never given to the answer pipeline.
Usage (from backend/):  python -X utf8 scripts/benchmark_researcher_qa.py [--only Q1 Q4] [--no-judge]
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.answer_v4 import answer_question, llm, RULES  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--only", nargs="*")
ap.add_argument("--no-judge", action="store_true")
args = ap.parse_args()

data = json.loads((ROOT / "benchmarks/researcher_qa.json").read_text(encoding="utf-8"))["questions"]
if args.only:
    data = [q for q in data if q["id"] in args.only]

results, out_dir = [], ROOT / "benchmarks/results"
out_dir.mkdir(exist_ok=True)
for q in data:
    t0 = time.time()
    try:
        r = answer_question(q["question"])
    except Exception as exc:
        r = {"status": "error", "answer": "", "claims": [], "citations": [], "error": f"{type(exc).__name__}: {exc}"}
    exp = set(q["pmids"])
    retrieved, cited = set(r.get("retrieved_pmids", [])), set(r.get("cited_pmids", []))
    kept, dropped = len(r.get("claims", [])), r.get("dropped_claims", 0)
    row = {"id": q["id"], "question": q["question"], "status": r["status"], "seconds": round(time.time() - t0, 1),
           "expected_pmids": sorted(exp), "retrieved_pmids": sorted(retrieved), "cited_pmids": sorted(cited),
           "retrieval_recall": round(len(exp & retrieved) / len(exp), 2),
           "citation_recall": round(len(exp & cited) / len(exp), 2),
           "claims_kept": kept, "claims_dropped": dropped,
           "unsupported_rate": round(dropped / (kept + dropped), 2) if kept + dropped else None,
           "answer": r["answer"], "error": r.get("error")}
    if not args.no_judge and r["status"] == "supported":
        j = llm(RULES + "You are grading a generated answer against an expert's expected key points. For each point score "
                "0 = absent/incorrect, 1 = partly correct or weakly supported, 2 = accurate and adequately covered. "
                "Judge only from the answer text. Return {\"scores\":[{\"point\":string,\"score\":0|1|2,\"note\":string}]}.",
                {"answer": r["answer"], "expected_points": q["expected_points"], "criteria": q["criteria"]}, 4096)
        sc = [s for s in j.get("scores", []) if s.get("score") in (0, 1, 2)]
        row["point_scores"] = sc
        row["coverage"] = round(sum(s["score"] for s in sc) / (2 * len(q["expected_points"])), 2)
    results.append(row)
    print(f"{q['id']:>3} {row['status']:<22} retrieval={row['retrieval_recall']} cite={row['citation_recall']} "
          f"claims={kept}/{kept + dropped} coverage={row.get('coverage')} {row['seconds']}s {row['error'] or ''}")

stamp = time.strftime("%Y%m%d-%H%M%S")
(out_dir / f"run-{stamp}.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
md = ["# Researcher benchmark\n", "| Q | status | retrieval | citation | coverage | unsupported |", "|---|---|---|---|---|---|"]
for r in results:
    md.append(f"| {r['id']} | {r['status']} | {r['retrieval_recall']} | {r['citation_recall']} | {r.get('coverage')} | {r['unsupported_rate']} |")
for r in results:
    md.append(f"\n## {r['id']}: {r['question']}\n\n{r['answer']}\n")
(out_dir / f"run-{stamp}.md").write_text("\n".join(md), encoding="utf-8")
print("saved", out_dir / f"run-{stamp}.md")
