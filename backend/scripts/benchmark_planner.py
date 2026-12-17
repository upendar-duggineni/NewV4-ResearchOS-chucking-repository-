"""Compare query planners by what they RETRIEVE (no answer writing, no judge: ~1-2k tokens per planner call).

For each question and planner variant: plan queries (small LLM call), retrieve 30 passages, then measure
  - recall of the researcher's expected papers (must stay 1.0),
  - how many of the expected concepts (benchmarks/concepts.json, evaluation only) appear in the retrieved passages,
  - how many passages carry at least one concept.
Presence of a concept in the passages is a proxy: it shows the answer step COULD use it, not that it does.

Usage (from backend/):  python -X utf8 scripts/benchmark_planner.py [--only Q8 Q1] [--variants v1 v2 v2x8] [--dry-run]
Variants: v1 = current planner, v2 = new planner, v2x8 = new planner with up to 8 queries.
"""
import argparse
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["V4_CACHE"] = "off"
from app import answer_v4 as a  # noqa: E402
from app import retrieval_v4 as rv

ap = argparse.ArgumentParser()
ap.add_argument("--only", nargs="*")
ap.add_argument("--variants", nargs="*", default=["v1", "v2", "v2x8"])
ap.add_argument("--dry-run", action="store_true")
args = ap.parse_args()
VARIANTS = {"v1": ("v1", None), "v2": ("v2", None), "v2x8": ("v2", 8)}
for v in args.variants:
    if v not in VARIANTS:
        sys.exit(f"unknown variant {v}; choose from {list(VARIANTS)}")
qa = json.loads((ROOT / "benchmarks/researcher_qa.json").read_text(encoding="utf-8"))["questions"]
concepts = json.loads((ROOT / "benchmarks/concepts.json").read_text(encoding="utf-8"))
if args.only:
    qa = [q for q in qa if q["id"] in args.only]
if args.dry_run:
    n = len(qa) * len(args.variants)
    print(f"Plan: {len(qa)} questions x variants {args.variants} = {n} planner calls (~1-2k tokens each, about {n * 2}k total) "
          f"+ {n} retrieval runs (embeddings only). No answer writing.")
    sys.exit(0)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
pub = rv.publications()
LIMIT = ("RESOURCE_EXHAUSTED", "spending cap", "429")


def has(rx, text):
    return re.search(rx, unicodedata.normalize("NFKC", text), re.I) is not None


rows = []
try:
    for q in qa:
        cs = concepts[q["id"]]
        for name in args.variants:
            planner, mq = VARIANTS[name]
            t0 = time.time()
            queries = a.plan_queries(q["question"], planner=planner, max_queries=mq)
            chunks = rv.retrieve_v4(queries, limit=30)
            texts = [c["text"] for c in chunks]
            got = {pub.get(c["publication_id"]) for c in chunks}
            exp = set(q["pmids"])
            found = [k for k, rx in cs.items() if any(has(rx, t) for t in texts)]
            bearing = sum(any(has(rx, t) for rx in cs.values()) for t in texts)
            row = {"id": q["id"], "variant": name, "queries": queries, "n_queries": len(queries),
                   "paper_recall": round(len(exp & got) / len(exp), 2), "papers": len(got),
                   "concepts_found": found, "concepts_missing": [k for k in cs if k not in found],
                   "concepts": f"{len(found)}/{len(cs)}", "concept_passages": bearing, "seconds": round(time.time() - t0, 1)}
            rows.append(row)
            print(f"{q['id']:>3} {name:<5} queries={len(queries)} recall={row['paper_recall']} concepts={row['concepts']} "
                  f"concept-passages={bearing}/30 missing={row['concepts_missing']}")
except Exception as exc:
    if any(k in str(exc) for k in LIMIT):
        print(f"\nSTOPPED EARLY - API limit reached ({str(exc)[:160]}). Saving {len(rows)} rows.")
    else:
        raise
if not rows:
    sys.exit("No results.")
out = ROOT / "benchmarks/results"
stamp = time.strftime("%Y%m%d-%H%M%S")
(out / f"planner-{stamp}.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
md = ["# Planner comparison (retrieval only)\n", "| Variant | questions | mean concepts found | mean concept passages | mean paper recall | mean queries |", "|---|---|---|---|---|---|"]
for name in args.variants:
    r = [x for x in rows if x["variant"] == name]
    if not r:
        continue
    frac = [len(x["concepts_found"]) / (len(x["concepts_found"]) + len(x["concepts_missing"])) for x in r]
    md.append(f"| {name} | {len(r)} | {sum(frac) / len(frac):.2f} | {sum(x['concept_passages'] for x in r) / len(r):.1f} | "
              f"{sum(x['paper_recall'] for x in r) / len(r):.2f} | {sum(x['n_queries'] for x in r) / len(r):.1f} |")
print("\n" + "\n".join(md[2:]))
md += ["", "| Q | variant | concepts | concept passages | recall | still missing |", "|---|---|---|---|---|---|"]
md += [f"| {x['id']} | {x['variant']} | {x['concepts']} | {x['concept_passages']} | {x['paper_recall']} | {', '.join(x['concepts_missing'])} |" for x in rows]
(out / f"planner-{stamp}.md").write_text("\n".join(md), encoding="utf-8")
print("saved", out / f"planner-{stamp}.md")
