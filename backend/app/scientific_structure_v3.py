"""Scientific structure with auditable sources and caption-to-figure pairing."""
import re
from collections import Counter
from app.scientific_extraction_v31 import normalize, HEADING

VERSION = "scientific-structure-v3-production"
CAPTION = re.compile(r"^(?:fig(?:ure)?\.?|table)\s+\d+\s*[.:|]", re.I)


def margin_key(block, page):
    x0, y0, x1, y1 = block["bbox"]
    h = page["height"]
    if y1 <= .10 * h or y0 >= .90 * h:
        text = normalize(block.get("raw_text", block["text"]))
        if len(text.split()) <= 20:
            return re.sub(r"\d+", "#", text).casefold()
    return None


def _nearest_image(caption_bbox, images, claimed):
    """Return the free image on the page closest to a caption, if any."""
    if not images:
        return None
    cx = (caption_bbox[0] + caption_bbox[2]) / 2
    cy = (caption_bbox[1] + caption_bbox[3]) / 2

    def distance(asset):
        ax = (asset["bbox"][0] + asset["bbox"][2]) / 2
        ay = (asset["bbox"][1] + asset["bbox"][3]) / 2
        # Captions typically sit directly below their figure; penalize images
        # that are far above or sideways more weakly than purely Euclidean.
        return abs(ay - cy) + 0.25 * abs(ax - cx)

    free = [a for a in images if a["asset_id"] not in claimed]
    if not free:
        return None
    return min(free, key=distance)


def reconstruct(document):
    pages = document["pages"]
    counts = Counter(
        k for p in pages for k in {margin_key(b, p) for b in p["blocks"]} if k
    )
    repeated = {k for k, n in counts.items() if n >= max(3, (len(pages) + 1) // 2)}
    sections, excluded, review = [], [], []
    current = {"heading": "Unclassified", "paragraphs": []}
    sections.append(current)
    previous = None
    for page in pages:
        images = list(page.get("images", []))
        claimed = set()
        active = []
        for b in page["blocks"]:
            source = {
                "page": page["page"],
                "block_id": b["block_id"],
                "bbox": b["bbox"],
                "raw_text": b.get("raw_text", b["text"]),
            }
            if margin_key(b, page) in repeated or b["type"] in {"metadata", "artifact"}:
                excluded.append(dict(
                    source,
                    reason="repeated_margin" if margin_key(b, page) in repeated else b["type"],
                ))
            else:
                active.append(b)
        rank = {bid: i for i, bid in enumerate(page.get("reading_order", []))}
        active.sort(key=lambda b: rank.get(b["block_id"], len(rank)))
        if page.get("layout") == "single_or_uncertain":
            mid = page["width"] / 2
            left = [b for b in active
                    if b["bbox"][2] <= mid + page["width"] * .025
                    and len(b["text"].split()) >= 20]
            right = [b for b in active
                     if b["bbox"][0] >= mid - page["width"] * .025
                     and len(b["text"].split()) >= 10]
            if left and right:
                for l in left:
                    for r in right:
                        if (l["bbox"][1] < r["bbox"][3]
                                and r["bbox"][1] < l["bbox"][3]
                                and active.index(r) < active.index(l)):
                            active.remove(l)
                            active.insert(active.index(r), l)
        for b in active:
            raw = b.get("raw_text", b["text"])
            lines = raw.splitlines()
            if not lines:
                continue
            source = {
                "page": page["page"],
                "block_id": b["block_id"],
                "bbox": b["bbox"],
                "raw_text": raw,
            }
            first = normalize(lines[0])
            if HEADING.fullmatch(first):
                current = {"heading": first, "heading_source": source, "paragraphs": []}
                sections.append(current)
                previous = None
                raw = "\n".join(lines[1:])
                if not raw.strip():
                    continue
            text = normalize(raw)
            is_caption = bool(CAPTION.match(text)) or b["type"] == "caption"
            kind = "caption" if is_caption else "body"
            if b["type"] in {"short_fragment_review", "margin_candidate"}:
                kind = "review"
                review.append(source)
            text = normalize(re.sub(r"(?<=\w)-[ \t]*\n[ \t]*(?=\w)", "-", raw))
            continuation = (
                previous
                and previous["kind"] in {"body", "caption"}
                and kind == "body"
                and previous["sources"][-1]["page"] + 1 == page["page"]
                and not re.search(r"[.!?]$", previous["text"])
                and re.match(r"^[a-z(]", text)
            )
            if continuation:
                previous["text"] += " " + text
                previous["sources"].append(source)
                previous["flags"].append("cross_page_join_review")
                continue
            paragraph = {"kind": kind, "text": text, "sources": [source], "flags": []}
            if is_caption and text.lower().startswith(("fig", "figure")):
                asset = _nearest_image(b["bbox"], images, claimed)
                if asset is not None:
                    claimed.add(asset["asset_id"])
                    paragraph["kind"] = "figure"
                    paragraph["assets"] = [asset]
                    paragraph["flags"].append("figure_caption_linked")
            previous = paragraph
            current["paragraphs"].append(previous)
        orphans = [a for a in images if a["asset_id"] not in claimed]
        for asset in orphans:
            current["paragraphs"].append({
                "kind": "figure",
                "text": f"Figure on page {page['page']} without matched caption.",
                "sources": [{
                    "page": page["page"],
                    "block_id": asset["asset_id"],
                    "bbox": asset["bbox"],
                    "raw_text": "",
                }],
                "assets": [asset],
                "flags": ["figure_without_caption_review"],
            })
    return {
        "version": VERSION,
        "filename": document["filename"],
        "metadata": document.get("metadata", {}),
        "sections": [s for s in sections if s["paragraphs"] or "heading_source" in s],
        "excluded": excluded,
        "review": review,
    }


def merge_tables(document, table_sections):
    """Append table_sections from scientific_tables_v3 into the structured doc."""
    if not table_sections:
        return document
    document["sections"] = list(document["sections"]) + list(table_sections)
    return document
