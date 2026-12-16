import argparse
import json
import re
import hashlib
import xml.etree.ElementTree as ET

from pathlib import Path
from collections import Counter


BACKEND = Path(__file__).resolve().parents[2]

INPUT = BACKEND / "data/v4_diagnostics/xml_benchmark/raw_xml"

OUTPUT = BACKEND / "data/v4_diagnostics/xml_evidence_validation_r3"

XLINK = "{http://www.w3.org/1999/xlink}href"

NON_EVIDENCE = {
    "acknowledgments",
    "acknowledgements",
    "funding",
    "references",
    "competing interests",
    "declaration of competing interest",
    "credit authorship contribution statement",
    "author contributions",
    "conflict of interest",
    "conflicts of interest"
}


NON_EVIDENCE.update({
    "data availability", "data availability statement", "code availability",
    "institutional review board statement", "informed consent statement",
    "ethics approval and consent to participate", "contributor information",
    "web resources", "disclosures", "author information",
    "availability of data and materials", "consent for publication",
})

# Corpus-observed headings; require matching document, section and short text.
RECOVERED_HEADINGS = {"methodology", "research question", "search query",
    "study selection", "epigenetic regulation", "immune-fibroblast interactions",
    "mechanotransduction", "etiological factors", "ischemic heart disease",
    "hypertension", "diabetes mellitus", "diagnostic tools", "imaging",
    "biomarkers", "pharmacological treatments", "plant-based compounds",
    "gene therapy", "discussion"}


def clean(text):
    return re.sub(r"\s+", " ", (text or "").replace("\u200b", "").replace("\ufeff", "")).strip()


def get_text(element):
    if element is None:
        return ""

    return clean("".join(element.itertext()))


def normalize_tags(root):
    for element in root.iter():
        if isinstance(element.tag, str):
            element.tag = element.tag.split("}")[-1]


def get_references(element):
    return [
        {
            "type": ref.get("ref-type"),
            "target": ref.get("rid"),
            "label": get_text(ref)
        }
        for ref in element.iter("xref")
    ]


def extract_figure(element, section_path):
    return {
        "type": "figure",
        "source_id": element.get("id"),
        "section_path": section_path,
        "label": get_text(element.find("label")),
        "caption": get_text(element.find("caption")),
        "graphics": [
            {
                "href": graphic.get(XLINK),
                "content_type": graphic.get("content-type")
            }
            for graphic in element.iter("graphic")
        ],
        "references": get_references(element)
    }


def extract_table(element, section_path):
    rows = []

    for row in element.findall(".//table//tr"):
        cells = []

        for cell in row:
            if cell.tag not in {"th", "td"}:
                continue

            cells.append({
                "text": get_text(cell),
                "type": cell.tag,
                "rowspan": cell.get("rowspan", "1"),
                "colspan": cell.get("colspan", "1"),
                "references": get_references(cell)
            })

        rows.append(cells)

    return {
        "type": "table",
        "source_id": element.get("id"),
        "section_path": section_path,
        "label": get_text(element.find("label")),
        "caption": get_text(element.find("caption")),
        "rows": rows,
        "footnotes": [
            get_text(fn)
            for fn in element.findall(".//table-wrap-foot")
        ],
        "row_count": len(rows)
    }


OBJECT_TAGS = {"fig", "table-wrap"}
OBJECT_GROUPS = {"fig-group", "table-wrap-group"}


def paragraph_text(element):
    parts = []
    def visit(node):
        parts.append(node.text or "")
        for child in node:
            if child.tag in OBJECT_TAGS | OBJECT_GROUPS:
                parts.append(" ")
            else:
                visit(child)
            parts.append(child.tail or "")
    visit(element)
    return clean("".join(parts))


def paragraph_references(element):
    refs = []
    def visit(node):
        for child in node:
            if child.tag in OBJECT_TAGS | OBJECT_GROUPS:
                continue
            if child.tag == "xref":
                refs.append({"type": child.get("ref-type"),
                             "target": child.get("rid"),
                             "label": get_text(child)})
            visit(child)
    visit(element)
    return refs


def nested_objects(element):
    for child in element:
        if child.tag in OBJECT_TAGS:
            yield child
        else:
            yield from nested_objects(child)


def extract_document(path):
    raw = path.read_bytes()

    root = ET.fromstring(raw)
    normalize_tags(root)

    title = get_text(root.find(".//article-title"))

    article_ids = {
        element.get("pub-id-type"): get_text(element)
        for element in root.findall(
            "./front/article-meta/article-id"
        )
    }

    paths = {}
    parents = {}
    def index(node, location):
        paths[node] = location
        counts = Counter()
        for child in node:
            counts[child.tag] += 1
            parents[child] = node
            index(child, f"{location}/{child.tag}[{counts[child.tag]}]")
    index(root, f"/{root.tag}[1]")
    seen = set()
    evidence = []
    excluded = []
    review = []
    metadata = []
    supplementary = []
    headings = []



    def add_record(record, is_excluded=False, element=None, destination=None):
        if element is not None:
            if element in seen:
                return
            seen.add(element)
            record["xml_path"] = paths[element]
        key = record.get("xml_path", str(len(evidence)+len(review)+len(excluded)))
        record["evidence_id"] = f"{path.stem}:" + hashlib.sha256(
            (record["type"] + ":" + key).encode("utf-8")
        ).hexdigest()[:24]

        if destination is not None:
            destination.append(record)
            return

        if is_excluded:
            excluded.append(record)
            return

        kind = record["type"]

        if kind == "unsupported_element":
            review.append(record)

        elif kind == "paragraph" and not record["text"]:
            record["review_reason"] = "empty_paragraph"
            review.append(record)

        elif kind == "figure" and not record["caption"]:
            record["review_reason"] = "missing_caption"
            review.append(record)

        elif kind == "table" and not record["rows"]:
            record["review_reason"] = "missing_structured_rows"
            review.append(record)

        else:
            evidence.append(record)

    def extract_object(obj, section_path, is_excluded=False):
        record = (extract_figure(obj, section_path) if obj.tag == "fig"
                  else extract_table(obj, section_path))
        add_record(record, is_excluded, obj)

    def walk(element, section_path, is_excluded=False):

        base_path = section_path
        for child in element:

            if child.tag == "supplementary-material":
                add_record({"type": "supplementary_asset", "source_id": child.get("id"),
                    "section_path": section_path, "text": get_text(child),
                    "links": [n.get(XLINK) for n in child.iter() if n.get(XLINK)],
                    "references": get_references(child)}, element=child, destination=supplementary)

            elif child.tag == "fn-group":
                for fn in child.findall("fn"):
                    text = get_text(fn)
                    low = text.casefold()
                    administrative = low.startswith(("publisher", "disclaimer", "these authors", "a list of authors", "a full list of members", "conflicts of interest", "supplemental information", "supplementary data")) or is_excluded
                    record = {"type": "footnote", "source_id": fn.get("id"), "section_path": section_path,
                              "text": text, "references": get_references(fn)}
                    if administrative:
                        add_record(record, element=fn, destination=metadata)
                    else:
                        record.update(type="unsupported_element", tag="fn", review_reason="footnote_requires_classification")
                        add_record(record, element=fn)
                if not child.findall("fn") or any(n.tag not in {"fn", "title", "label"} for n in child):
                    add_record({"type":"unsupported_element", "tag":"fn-group", "text":get_text(child), "section_path":section_path,"review_reason":"unhandled_footnote_structure"}, element=child)

            elif child.tag == "sec":
                heading = get_text(child.find("title"))
                heading = heading or "Untitled section"

                new_path = section_path + [heading]

                section_excluded = (
                    is_excluded
                    or heading.casefold() in NON_EVIDENCE
                )

                walk(child, new_path, section_excluded)

            elif child.tag == "p":
                text = paragraph_text(child)
                objects = list(nested_objects(child))
                if (path.stem == "PMC12032538" and base_path == ["Body", "Review"]
                        and text.casefold() in RECOVERED_HEADINGS and not objects):
                    section_path = base_path + [text]
                    add_record({"type":"heading", "text":text, "section_path":section_path,
                                "source_id":child.get("id"), "references":paragraph_references(child)},
                               element=child, destination=headings)
                    continue
                if text or not objects:
                    add_record({
                        "type": "paragraph",
                        "source_id": child.get("id"),
                        "section_path": section_path,
                        "text": text,
                        "word_count": len(text.split()),
                        "references": paragraph_references(child),
                        "linked_objects": [
                            {"type": "figure" if obj.tag == "fig" else "table",
                             "source_id": obj.get("id"), "xml_path": paths[obj]}
                            for obj in objects
                        ]
                    }, element=child, destination=metadata if is_excluded else None)
                for obj in objects:
                    extract_object(obj, section_path, is_excluded)

            elif child.tag in OBJECT_TAGS:
                extract_object(child, section_path, is_excluded)

            elif child.tag in {
                "fig-group",
                "table-wrap-group",
                "list",
                "list-item",
                "boxed-text",
                "disp-quote"
            }:
                walk(child, section_path, is_excluded)

            elif child.tag not in {"title", "label"}:
                add_record({
                    "type": "unsupported_element",
                    "tag": child.tag,
                    "source_id": child.get("id"),
                    "section_path": section_path,
                    "text": get_text(child),
                    "review_reason": "requires_schema_support"
                }, is_excluded, child)

    # Extract primary scientific abstracts.
    for abstract in root.findall(
        "./front/article-meta/abstract"
    ):
        if abstract.get("abstract-type") == "web-summary":
            continue

        walk(abstract, ["Abstract"])

    # Extract the scientific article body.
    body = root.find("body")

    if body is not None:
        walk(body, ["Body"])

    # Floats are article-level objects; use explicit xrefs, never proximity guesses.
    for group in root.findall("./floats-group"):
        walk(group, ["Floats group"])
    by_id = {}
    for record in evidence + review + excluded:
        if record["type"] in {"figure", "table"} and record.get("source_id"):
            by_id.setdefault(record["source_id"], []).append(record)
    for record in evidence:
        if record["type"] != "paragraph":
            continue
        for ref in record.get("references", []):
            if ref.get("type") not in {"fig", "table"}:
                continue
            for target in (ref.get("target") or "").split():
                matches = by_id.get(target, [])
                if len(matches) != 1:
                    continue
                obj = matches[0]
                if obj["type"] != {"fig":"figure", "table":"table"}[ref["type"]]:
                    continue
                link = {"type":obj["type"], "source_id":target, "xml_path":obj["xml_path"]}
                if link not in record["linked_objects"]:
                    record["linked_objects"].append(link)
                backlink = {"evidence_id":record["evidence_id"], "section_path":record["section_path"], "xml_path":record["xml_path"]}
                if backlink not in obj.setdefault("referencing_paragraphs", []):
                    obj["referencing_paragraphs"].append(backlink)

    # Account for every source object, including outside body scope.
    # Unhandled objects are reviewed, not silently accepted.
    for obj in root.iter():
        if obj.tag not in OBJECT_TAGS or obj in seen:
            continue
        ancestors = []
        parent = parents.get(obj)
        while parent is not None:
            ancestors.append(parent)
            parent = parents.get(parent)
        section_path = ["Body" if body in ancestors else "Outside body"]
        section_path += [get_text(a.find("title")) or "Untitled section"
                         for a in reversed(ancestors) if a.tag == "sec"]
        record = (extract_figure(obj, section_path) if obj.tag == "fig"
                  else extract_table(obj, section_path))
        record["review_reason"] = "unhandled_object_location"
        record["xml_path"] = paths[obj]
        record["evidence_id"] = f"{path.stem}:" + hashlib.sha256(
            (record["type"] + ":" + paths[obj]).encode("utf-8")
        ).hexdigest()[:24]
        review.append(record)
        seen.add(obj)

    coverage = {}
    for tag, kind in [("fig", "figure"), ("table-wrap", "table")]:
        source = {paths[obj] for obj in root.iter(tag)}
        buckets = {name: [r["xml_path"] for r in records if r["type"] == kind]
                   for name, records in [("accepted", evidence), ("review", review),
                                         ("excluded", excluded)]}
        accounted = Counter(p for values in buckets.values() for p in values)
        coverage[kind] = {"source_count": len(source),
                          **{name: len(values) for name, values in buckets.items()},
                          "unaccounted_paths": sorted(source - set(accounted)),
                          "duplicate_paths": sorted(p for p, n in accounted.items() if n > 1)}

    counts = Counter(
        record["type"] for record in evidence
    )

    paragraph_words = sum(
        record.get("word_count", 0)
        for record in evidence
        if record["type"] == "paragraph"
    )

    short_paragraphs = [
        record for record in evidence
        if record["type"] == "paragraph"
        and record["word_count"] <= 3
    ]

    text_counts = Counter(
        record["text"]
        for record in evidence
        if record["type"] == "paragraph"
    )

    duplicate_occurrences = sum(
        count - 1
        for count in text_counts.values()
        if count > 1
    )

    return {
        "experiment": "v4_xml_evidence_validation_r3",
        "object_coverage": coverage,
        "filename": path.name,
        "document_id": path.stem,
        "title": title,
        "article_ids": article_ids,
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "source_bytes": len(raw),
        "licenses": [
            get_text(license_element)
            for license_element in root.findall(
                ".//permissions/license"
            )
        ],
        "has_body": body is not None,
        "statistics": {
            "accepted_evidence_units": len(evidence),
            "source_figures": coverage["figure"]["source_count"],
            "source_tables": coverage["table"]["source_count"],
            "unaccounted_objects": sum(len(c["unaccounted_paths"]) for c in coverage.values()),
            "duplicate_object_paths": sum(len(c["duplicate_paths"]) for c in coverage.values()),
            "objects_in_review": sum(c["review"] for c in coverage.values()),
            "objects_excluded": sum(c["excluded"] for c in coverage.values()),
            "paragraphs": counts["paragraph"],
            "figures": counts["figure"],
            "tables": counts["table"],
            "paragraph_words": paragraph_words,
            "short_paragraphs": len(short_paragraphs),
            "exact_duplicate_paragraph_occurrences":
                duplicate_occurrences,
            "metadata_records": len(metadata),
            "supplementary_records": len(supplementary),
            "recovered_headings": len(headings),
            "review_records": len(review),
            "excluded_records": len(excluded)
        },
        "metadata": metadata,
        "supplementary": supplementary,
        "headings": headings,
        "evidence": evidence,
        "review": review,
        "excluded": excluded
    }


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--pmc",
        help="Process a single PMC identifier"
    )

    args = parser.parse_args()

    OUTPUT.mkdir(parents=True, exist_ok=True)

    files = sorted(INPUT.glob("*.xml"))

    if args.pmc:
        files = [
            path for path in files
            if path.stem.casefold() == args.pmc.casefold()
        ]

    if not files:
        parser.error(f"No matching XML files in {INPUT}")

    summary = []
    totals = Counter()
    failures = []

    for path in files:
        try:
            result = extract_document(path)

            output_path = OUTPUT / (
                f"{path.stem}.evidence.json"
            )

            output_path.write_text(
                json.dumps(
                    result,
                    indent=2,
                    ensure_ascii=False
                ),
                encoding="utf-8"
            )

            stats = result["statistics"]
            totals.update(stats)

            summary.append({
                "filename": path.name,
                "title": result["title"],
                "has_body": result["has_body"],
                **stats
            })

            print(f"\n{path.name}")
            print(json.dumps(stats, indent=2))

        except Exception as error:
            failures.append({
                "filename": path.name,
                "error": str(error)
            })

            print(f"FAILED: {path.name}: {error}")

    report = {
        "total_files": len(files),
        "successful": len(summary),
        "failed": len(failures),
        "totals": dict(totals),
        "documents": summary,
        "failures": failures
    }

    report_name = (
        f"{args.pmc}.summary.json"
        if args.pmc else "summary.json"
    )

    (OUTPUT / report_name).write_text(
        json.dumps(
            report,
            indent=2,
            ensure_ascii=False
        ),
        encoding="utf-8"
    )

    print("\nGLOBAL SUMMARY")
    print(json.dumps(report["totals"], indent=2))
    print(f"\nReports saved to: {OUTPUT}")


if __name__ == "__main__":
    main()
