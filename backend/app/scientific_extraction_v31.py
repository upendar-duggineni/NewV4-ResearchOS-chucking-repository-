"""Conservative scientific refinement with embedded image capture; audit-retained."""
import hashlib
import re
import unicodedata
import fitz
from app.scientific_extraction_v3 import extract_pdf as extract_layout, order_blocks

VERSION = "extraction-v3.1-production"
HEADING = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+)?"
    r"(?:abstract|introduction|background|methods|materials and methods|results|"
    r"discussion|conclusions?|references|limitations|data availability|acknowledg(?:e)?ments)\s*$",
    re.I,
)
META = re.compile(
    r"^(?:received:|accepted:|revised:|published:|citation:|copyright:|"
    r"academic editor:|check for updates$|e-mail:|a list of authors and their affiliations|"
    r"article\s+https://doi\.org/)",
    re.I,
)


def normalize(text):
    # NFC preserves superscripts and mathematical distinctions.
    text = unicodedata.normalize("NFC", text)
    for a, b in zip("ﬁﬂﬀﬃﬄ", ("fi", "fl", "ff", "ffi", "ffl")):
        text = text.replace(a, b)
    return " ".join(text.split())


def _extract_images(pdf, page, page_index):
    """Return embedded image assets with bytes, bbox, and content hash."""
    assets = []
    for xref_tuple in page.get_images(full=True):
        xref = xref_tuple[0]
        try:
            info = pdf.extract_image(xref)
        except Exception:
            continue
        data = info.get("image")
        if not data or len(data) < 1024:
            continue
        try:
            rects = page.get_image_rects(xref)
        except Exception:
            rects = []
        if not rects:
            continue
        rect = rects[0]
        digest = hashlib.sha256(data).hexdigest()
        asset_id = f"p{page_index + 1}:img:{digest[:12]}"
        assets.append({
            "asset_id": asset_id,
            "kind": "image",
            "page": page_index + 1,
            "bbox": [rect.x0, rect.y0, rect.x1, rect.y1],
            "sha256": digest,
            "mime": "image/" + info.get("ext", "png"),
            "width": info.get("width"),
            "height": info.get("height"),
            "bytes_len": len(data),
            "data": data,
        })
    return assets


def refine(document):
    document["version"] = VERSION
    for page in document["pages"]:
        blocks = []
        h = page["height"]
        for block in page["blocks"]:
            raw = block["text"]
            clean = normalize(raw)
            kind = block["type"]
            y0, y1 = block["bbox"][1], block["bbox"][3]
            if META.match(clean) and len(clean.split()) < 60:
                kind = "metadata"
            elif re.fullmatch(r"1234567890\(\):,;", clean):
                kind = "artifact"
            elif y0 > .94 * h and (re.search(r"\b\d+$", clean) or re.fullmatch(r"\d+", clean)):
                kind = "margin_candidate"
            elif HEADING.fullmatch(clean):
                kind = "heading"
            elif kind == "body" and HEADING.fullmatch(normalize(raw.splitlines()[0])):
                kind = "heading_body"
            elif kind == "body" and len(clean.split()) <= 3:
                kind = "short_fragment_review"
            blocks.append(dict(block, raw_text=raw, clean_text=clean, type=kind))
        excluded = {"metadata", "artifact", "margin_candidate"}
        active = [b for b in blocks if b["type"] not in excluded]
        ordered, layout = order_blocks(active, page["width"])
        page["blocks"] = blocks
        page["reading_order"] = [b["block_id"] for b in ordered]
        page["layout"] = layout
        page["text"] = "\n\n".join(b["clean_text"] for b in ordered)
        page["excluded_block_ids"] = [b["block_id"] for b in blocks if b["type"] in excluded]
        if any(b["type"] in {"short_fragment_review", "heading_body", "margin_candidate"} for b in blocks):
            page["flags"].append("scientific_region_review")
        if not active:
            page["flags"].append("no_scientific_text_review")
    return document


def extract_pdf(path):
    document = refine(extract_layout(path))
    with fitz.open(path) as pdf:
        for i, page in enumerate(pdf):
            assets = _extract_images(pdf, page, i)
            document["pages"][i]["images"] = assets
            if assets:
                document["pages"][i]["flags"].append("embedded_images")
    return document
