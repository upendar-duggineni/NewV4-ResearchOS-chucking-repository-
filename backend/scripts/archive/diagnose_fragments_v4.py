
import json
import re
import argparse
from pathlib import Path
from collections import Counter, defaultdict


def classify(text):
    text = text.strip()

    if not text:
        return "empty"

    if re.search(r"doi\.org|doi:|pmid:", text, re.I):
        return "reference_candidate"

    if re.search(
        r"\d+(?:\.\d+)?\s*(?:mg|kg|ml|μm|µm|nm|mm|%)",
        text, re.I
    ):
        return "measurement_candidate"

    if re.search(r"\bp\s*[<=>≤≥]", text, re.I):
        return "statistical_candidate"

    if re.fullmatch(r"[\d\s.,+\-−±<>=≤≥%()]+", text):
        return "numeric_fragment"

    if not any(c.isalnum() for c in text):
        return "symbol_fragment"

    if re.fullmatch(r"[A-Za-z]", text):
        return "single_letter"

    if len(text.split()) <= 3:
        return "short_text_fragment"

    return "longer_text_fragment"


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--input",
        type=Path,
        default=Path("data/chunking_v3_release")
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/v4_diagnostics/fragments")
    )

    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    paths = sorted(args.input.glob("*.chunks.json"))

    if not paths:
        parser.error("No chunk preview files found")

    global_counts = Counter()
    summary = []

    for path in paths:
        doc = json.loads(path.read_text(encoding="utf-8"))

        counts = Counter()
        samples = defaultdict(list)
        records = []

        for item in doc["deferred"]:
            if item.get("reason") != "uncertain_fragment":
                continue

            text = item.get("text", "")
            category = classify(text)

            counts[category] += 1
            global_counts[category] += 1

            record = {
                "category": category,
                "text": text,
                "words": len(text.split()),
                "section": item.get("section"),
                "sources": item.get("sources", [])
            }

            records.append(record)

            if len(samples[category]) < 15:
                samples[category].append(record)

        result = {
            "filename": path.name,
            "total_uncertain": sum(counts.values()),
            "categories": dict(counts),
            "samples": dict(samples),
            "records": records
        }

        output_file = args.output / (
            path.name + ".fragments.json"
        )

        output_file.write_text(
            json.dumps(result, indent=2, ensure_ascii=False),
            encoding="utf-8"
        )

        row = {
            "filename": path.name,
            "total_uncertain": sum(counts.values()),
            "categories": dict(counts)
        }

        summary.append(row)
        print(json.dumps(row, ensure_ascii=False))

    final_report = {
        "papers": len(paths),
        "total_uncertain": sum(global_counts.values()),
        "global_categories": dict(global_counts),
        "documents": summary
    }

    (args.output / "summary.json").write_text(
        json.dumps(final_report, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )

    print("\n===== GLOBAL FRAGMENT SUMMARY =====")

    print(json.dumps(
        final_report["global_categories"],
        indent=2
    ))

    print("Total uncertain:", sum(global_counts.values()))


if __name__ == "__main__":
    main()
