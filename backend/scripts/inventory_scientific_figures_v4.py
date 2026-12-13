"""F1: reconcile source XML figures with existing candidate page assets."""
import argparse
import hashlib
import json
from pathlib import Path
from collections import Counter
import xml.etree.ElementTree as ET

def tag(e):
    return e.tag.rsplit("}", 1)[-1]

def walk(e, path):
    yield path, e
    counts = Counter()
    for child in e:
        name = tag(child)
        counts[name] += 1
        yield from walk(child, f"{path}/{name}[{counts[name]}]")

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pilot", type=Path, required=True)
    p.add_argument("--xml", type=Path, required=True)
    p.add_argument("--pdf", type=Path, required=True)
    a = p.parse_args()
    root = ET.parse(a.xml).getroot()
    nodes = dict(walk(root, f"/{tag(root)}[1]"))
    base = a.pilot / "visual_evidence"
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8-sig"))
    evidence = json.loads((a.pilot / "scientific_fidelity" / "normalized_evidence.json").read_text(encoding="utf-8-sig"))
    xml_hash, pdf_hash = digest(a.xml), digest(a.pdf)
    issues, records = [], []
    by_path = {}
    for m in manifest:
        by_path.setdefault(m["xml_path"], []).append(m)
    source = {path: e for path, e in nodes.items() if tag(e) == "fig"}
    for path in sorted(set(by_path) - set(source)):
        issues.append({"path": path, "reason": "manifest_without_source_figure"})
    ids = Counter(e.get("id") for e in source.values() if e.get("id"))
    for path, e in source.items():
        matches = by_path.get(path, [])
        local = []
        if len(matches) != 1:
            local.append("missing_or_duplicate_manifest")
        m = matches[0] if len(matches) == 1 else {}
        fid = e.get("id")
        if fid and ids[fid] != 1:
            local.append("ambiguous_figure_id")
        if m and (m.get("source_id") != fid or m.get("pdf_sha256") != pdf_hash):
            local.append("manifest_identity_mismatch")
        ev = [r for r in evidence if r.get("xml_path") == path and r.get("type") == "fig"]
        if len(ev) != 1 or (m and m.get("caption_text") != ev[0].get("normalized_text")):
            local.append("normalized_evidence_mismatch")
        assets = m.get("assets", [])
        if not assets:
            local.append("missing_candidate_assets")
        for asset in assets:
            f = (base / asset["asset"]).resolve()
            if not f.is_relative_to(base.resolve()) or not f.is_file() or digest(f) != asset.get("sha256"):
                local.append("candidate_asset_integrity_failure")
        refs = []
        if fid:
            for xp, x in nodes.items():
                if tag(x) == "xref" and fid in x.get("rid", "").split():
                    refs.append({"xml_path": xp, "ref_type": x.get("ref-type"), "text": "".join(x.itertext())})
        records.append({"xml_path": path, "source_id": fid,
            "labels": ["".join(x.itertext()) for x in e if tag(x) == "label"],
            "captions": ["".join(x.itertext()) for x in e if tag(x) == "caption"],
            "graphic_references": [{"tag": tag(x), "attributes": dict(x.attrib)} for x in e.iter() if tag(x) in {"graphic", "inline-graphic", "media"}],
            "references": refs, "candidate_assets": assets,
            "source_xml_sha256": xml_hash, "source_pdf_sha256": pdf_hash,
            "issues": local, "verified_visual_identity": False,
            "embed_candidate": False})
        issues.extend({"path": path, "reason": reason} for reason in local)
    summary = {"source_figures": len(source), "inventory_records": len(records),
        "manifest_records": len(manifest), "figures_with_candidate_assets": sum(bool(r["candidate_assets"]) for r in records),
        "graphic_reference_occurrences": sum(len(r["graphic_references"]) for r in records),
        "figure_reference_occurrences": sum(len(r["references"]) for r in records),
        "verified_visual_identities": 0, "issues": issues,
        "status": "review_required" if issues else "inventory_checks_passed",
        "limitations": ["XML hash records current input, not independent proof of prior XML version", "Graphic alternatives are references, not distinct panels", "Candidate page hashes do not verify visual identity or crop boundaries"]}
    out = a.pilot / "figure_inventory_f1"
    out.mkdir(exist_ok=False)
    for name, value in (("figures", records), ("summary", summary)):
        (out / (name + ".json")).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))

if __name__ == "__main__":
    main()
