"""Route reconstructed evidence without deleting or rewriting source records."""
import argparse
import json
from pathlib import Path
from collections import Counter, defaultdict

METADATA = {"acknowledgements", "acknowledgments", "author contributions",
            "competing interests", "contributor information", "peer review",
            "peer review information", "online content"}
RESOURCES = {"data availability", "code availability", "data availability statement",
             "associated data", "reporting summary", "supplementary information"}
SCIENCE = {"main", "results", "discussion", "methods", "introduction",
           "abstract", "conclusion", "conclusions"}

def classify(records):
    output = []
    resource_groups = defaultdict(list)
    for r in records:
        section = {s.strip().casefold() for s in r.get("section_path", [])}
        category = r["category"]
        route = category
        if category == "prose_candidate":
            if section & METADATA:
                route = "publication_metadata"
            elif section & RESOURCES:
                route = "resource_registry"
            elif section & SCIENCE and r.get("text", "").strip():
                route = "scientific_prose_candidate"
            else:
                route = "review"
        elif category == "scientific_object_candidate":
            route = "scientific_object_candidate"
        elif category == "metadata_or_review":
            route = "review"
        item = {**r, "route": route, "quality_status": "pending"}
        output.append(item)
        if route == "resource_registry":
            resource_groups[" ".join(r.get("text", "").split())].append(r["xml_path"])
    duplicates = [paths for text, paths in resource_groups.items() if text and len(paths) > 1]
    return output, duplicates

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    a = p.parse_args()
    records = json.loads((a.input / "evidence_candidates.json").read_text(encoding="utf-8-sig"))
    links = json.loads((a.input / "unassigned_relationships.json").read_text(encoding="utf-8-sig"))
    result, duplicates = classify(records)
    summary = {"input_records": len(records), "output_records": len(result),
               "routes": dict(Counter(r["route"] for r in result)),
               "prose_routes": dict(Counter(r["route"] for r in result if r["category"] == "prose_candidate")),
               "duplicate_resource_groups": len(duplicates),
               "duplicate_resource_occurrences": sum(len(g)-1 for g in duplicates),
               "unassigned_relationship_categories": dict(Counter(r.get("category", "unknown") for r in links)),
               "quality_status": "pending"}
    a.output.mkdir(parents=True, exist_ok=True)
    for name, value in (("summary", summary), ("classified_evidence", result),
                        ("duplicate_resources", duplicates), ("unassigned_relationships", links),
                        ("review", [r for r in result if r["route"] == "review"])):
        (a.output / (name + ".json")).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))

if __name__ == "__main__":
    main()
