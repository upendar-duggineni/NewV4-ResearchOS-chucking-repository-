"""Compare V2 and experimental V3 extraction locally, without API or DB calls."""
import argparse
import json
from pathlib import Path
from time import perf_counter
import fitz
from app.scientific_extraction_v3 import extract_pdf
from app.scientific_extraction_v31 import refine
from copy import deepcopy

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pdf", type=Path, action="append")
    parser.add_argument("--input", type=Path, default=Path("knowledge_base"))
    parser.add_argument("--output", type=Path, default=Path("data/extraction_v3"))
    args = parser.parse_args()
    files = args.pdf or sorted(args.input.glob("*.pdf"))
    if not files:
        parser.error("No PDFs found; supply --pdf or --input")
    args.output.mkdir(parents=True, exist_ok=True)
    report = []
    for i,path in enumerate(files):
        start = perf_counter()
        with fitz.open(path) as pdf:
            baseline = [p.get_text(sort=True) for p in pdf]
        v2_seconds = perf_counter()-start
        start = perf_counter()
        result = extract_pdf(path)
        v3_seconds = perf_counter()-start
        pages = result["pages"]
        prefix = args.output / f"{i+1}_{path.stem}"
        prefix.with_suffix(".v2.txt").write_text("\n\n".join(f"=== PAGE {j+1} ===\n{t}" for j,t in enumerate(baseline)),encoding="utf-8")
        prefix.with_suffix(".v3.txt").write_text("\n\n".join(f"=== PAGE {p['page']} ===\n{p['text']}" for p in pages),encoding="utf-8")
        prefix.with_suffix(".v3.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        row = dict(filename=path.name,pages=len(pages),v2_words=sum(len(t.split()) for t in baseline),v3_words=sum(len(p["text"].split()) for p in pages),two_column_candidates=sum(p["layout"]=="two_column_candidate" for p in pages),duplicates_removed=sum(p["duplicates_removed"] for p in pages),empty_pages=sum(not p["text"] for p in pages),v2_seconds=round(v2_seconds,3),v3_seconds=round(v3_seconds,3))
        refined = refine(deepcopy(result))
        prefix.with_suffix(".v31.json").write_text(json.dumps(refined,ensure_ascii=False,indent=2),encoding="utf-8")
        prefix.with_suffix(".v31.txt").write_text("\n\n".join(f"=== PAGE {p['page']} ===\n{p['text']}" for p in refined["pages"]),encoding="utf-8")
        row["v31_words"] = sum(len(p["text"].split()) for p in refined["pages"])
        row["v31_excluded_blocks"] = sum(len(p["excluded_block_ids"]) for p in refined["pages"])
        report.append(row)
        print(json.dumps(row))
    (args.output/"summary.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print("Outputs:",args.output)

if __name__ == "__main__":
    main()
