"""Classify explicit XML reference occurrences without inferring scientific claims."""
import argparse
import json
from pathlib import Path
from collections import Counter

POLICY = {
    "fig": ("scientific_object", {"fig"}),
    "table": ("scientific_object", {"table-wrap", "table"}),
    "bibr": ("citation", {"ref"}),
    "supplementary-material": ("supplementary", {"supplementary-material"}),
    "sec": ("structural", {"sec"}),
    "aff": ("metadata", {"aff"}),
    "author-notes": ("metadata", {"fn", "corresp", "author-notes"}),
    "fn": ("footnote", {"fn"}),
}

def classify(records, inventory):
    nodes = {n["id"]: n for n in inventory}
    output = []
    for i, r in enumerate(records):
        category, expected = POLICY.get(r.get("type"), ("review", set()))
        paths = r.get("target_paths", [])
        target = nodes.get(paths[0]) if len(paths) == 1 else None
        valid = (r.get("status") == "resolved" and target is not None
                 and target.get("type") in expected
                 and target.get("source_id") == r.get("target_id")
                 and r.get("source") in nodes and r.get("xref_path") in nodes)
        output.append({**r, "occurrence_index": i, "category": category,
                       "predicate": "references", "target_type": target.get("type") if target else None,
                       "validation_status": "structurally_valid" if valid else "review",
                       "semantic_support": "not_assessed"})
    return output

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    def read(name):
        return json.loads((a.input / name).read_text(encoding="utf-8-sig"))
    records = read("relationships.json")
    result = classify(records, read("xml_inventory.json"))
    summary = {"input_occurrences": len(records), "output_occurrences": len(result),
               "categories": dict(Counter(r["category"] for r in result)),
               "validation": dict(Counter(r["validation_status"] for r in result)),
               "semantic_support": "not_assessed"}
    a.output.mkdir(parents=True, exist_ok=True)
    for name, data in (("classified_relationships", result), ("summary", summary),
                       ("review", [r for r in result if r["validation_status"] == "review"])):
        (a.output / (name + ".json")).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))

if __name__ == "__main__":
    main()
