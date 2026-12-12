"""Experimental evidence reconstruction; no embeddings or database writes."""
import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
import xml.etree.ElementTree as ET

OBJECTS = {"fig", "table-wrap", "disp-formula", "supplementary-material"}
UNITS = OBJECTS | {"p", "ref", "sec", "abstract", "fn"}
def tag(e):
    return e.tag.rsplit("}", 1)[-1]

def reconstruct(root, links):
    by_source = defaultdict(list)
    for link in links:
        by_source[link["source"]].append(link)
    records = []
    def text_without_objects(e):
        parts = [e.text or ""]
        for c in e:
            parts.append(" " if tag(c) in OBJECTS else text_without_objects(c))
            parts.append(c.tail or "")
        return "".join(parts)
    def walk(e, path, section, ancestors):
        k = tag(e)
        if k == "sec":
            title = next((c for c in e if tag(c) == "title"), None)
            if title is not None:
                section = section + ["".join(title.itertext()).strip()]
        if k in UNITS:
            nested = any(a in OBJECTS | {"ref", "fn"} for a in ancestors)
            category = ("nested_component" if nested else
                        "structural" if k in {"sec", "abstract"} else
                        "citation" if k == "ref" else
                        "supplementary" if k == "supplementary-material" else
                        "scientific_object_candidate" if k in OBJECTS else
                        "prose_candidate" if k == "p" and ("body" in ancestors or "abstract" in ancestors) else
                        "metadata_or_review")
            text = text_without_objects(e) if k == "p" else "".join(e.itertext())
            records.append({"xml_path": path, "type": k, "source_id": e.get("id"),
                            "section_path": section, "category": category,
                            "text": text.strip() if k not in {"sec", "abstract"} else "",
                            "raw_xml": ET.tostring(e, encoding="unicode") if k not in {"sec", "abstract"} else None,
                            "relationships": by_source.get(path, []),
                            "validation_status": "pending"})
        counts = Counter()
        for c in e:
            t = tag(c)
            counts[t] += 1
            walk(c, f"{path}/{t}[{counts[t]}]", section, ancestors + [k])
    walk(root, f"/{tag(root)}[1]", [], [])
    paths = {r["xml_path"] for r in records}
    unassigned = [r for r in links if r["source"] not in paths]
    summary = {"records": len(records), "types": dict(Counter(r["type"] for r in records)),
               "categories": dict(Counter(r["category"] for r in records)),
               "input_relationships": len(links),
               "attached_relationships": sum(len(r["relationships"]) for r in records),
               "unassigned_relationships": len(unassigned),
               "validation_status": "pending",
               "limitations": ["Candidate records only; nested components must not be independently embedded",
                               "No PDF alignment, semantic validation or scientific metadata filtering"]}
    return records, unassigned, summary

def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("xml", "relationships", "output"):
        p.add_argument("--" + name, required=True, type=Path)
    a = p.parse_args()
    links = json.loads(a.relationships.read_text(encoding="utf-8-sig"))
    records, unassigned, summary = reconstruct(ET.parse(a.xml).getroot(), links)
    summary["xml_sha256"] = hashlib.sha256(a.xml.read_bytes()).hexdigest()
    a.output.mkdir(parents=True, exist_ok=True)
    for name, value in (("evidence_candidates", records), ("unassigned_relationships", unassigned), ("summary", summary)):
        (a.output / (name + ".json")).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))

if __name__ == "__main__":
    main()
