"""Offline single-document inventory; no database or network writes."""
import argparse
import hashlib
import json
from pathlib import Path
from collections import Counter
import xml.etree.ElementTree as ET
import fitz

def tag(e):
    return e.tag.rsplit("}", 1)[-1]

def profile(pdf, xml):
    pages = []
    with fitz.open(pdf) as doc:
        for i, page in enumerate(doc, 1):
            blocks = page.get_text("blocks")
            pages.append({"page": i, "text_blocks": [
                {"bbox": list(b[:4]), "text": b[4]}
                for b in blocks if b[6] == 0],
                "image_regions": [{"bbox": list(x["bbox"])} for x in page.get_image_info()],
                "vector_paths": len(page.get_drawings()),
                "links": len(page.get_links()),
                "requires_text_review": not bool(page.get_text().strip())})
    root = ET.parse(xml).getroot()
    inventory, references, targets = [], [], {}
    def walk(e, path, section, owner=None):
        kind = tag(e)
        if kind == "sec":
            title = next((c for c in e if tag(c) == "title"), None)
            section = section + (["".join(title.itertext()).strip()] if title is not None else [])
        record = {"id": path, "type": kind, "section_path": section,
                  "source_id": e.get("id"), "status": "inventoried"}
        inventory.append(record)
        if e.get("id"):
            targets.setdefault(e.get("id"), []).append(path)
        if kind in {"p", "fig", "table-wrap", "disp-formula", "inline-formula", "ref", "supplementary-material", "sec"}:
            owner = path
        if kind == "xref":
            for rid in e.get("rid", "").split():
                references.append({"source": owner or path, "xref_path": path,
                                   "type": e.get("ref-type"), "target_id": rid})
        counts = Counter()
        for c in e:
            k = tag(c)
            counts[k] += 1
            walk(c, f"{path}/{k}[{counts[k]}]", section, owner)
    walk(root, f"/{tag(root)}[1]", [])
    for r in references:
        matches = targets.get(r["target_id"], [])
        r["target_paths"] = matches
        r["status"] = "resolved" if len(matches) == 1 else "ambiguous" if matches else "unresolved"
    summary = {"pdf_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
               "xml_sha256": hashlib.sha256(xml.read_bytes()).hexdigest(),
               "source_identity": "unverified",
               "pages": len(pages), "xml_elements": dict(Counter(r["type"] for r in inventory)),
               "reference_status": dict(Counter(r["status"] for r in references)),
               "limitations": ["Inventory only; no semantic validation or source alignment",
                               "Vector paths are not figures", "No OCR or visual interpretation"]}
    return {"summary": summary, "page_inventory": pages,
            "xml_inventory": inventory, "relationships": references}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("pdf", "xml", "output"):
        p.add_argument("--" + name, type=Path, required=True)
    args = p.parse_args()
    results = profile(args.pdf, args.xml)
    args.output.mkdir(parents=True, exist_ok=True)
    for name, data in results.items():
        (args.output / (name + ".json")).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results["summary"], ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
