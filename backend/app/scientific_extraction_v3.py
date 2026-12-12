"""Experimental coordinate-aware PDF extraction; no external services."""
import re
from pathlib import Path
import fitz

VERSION = "extraction-v3-preview"

def classify(text):
    if re.match(r"^(?:figure|fig\.|table)\s+\d+", text, re.I):
        return "caption"
    if re.match(r"^(?:\d+(?:\.\d+)*\.?\s+)?(?:abstract|introduction|methods|materials and methods|results|discussion|conclusions?|references)\s*$", text, re.I):
        return "heading"
    return "body"

def overlap(a, b):
    intersection = max(0, min(a[2], b[2])-max(a[0], b[0])) * max(0, min(a[3], b[3])-max(a[1], b[1]))
    area = min((a[2]-a[0])*(a[3]-a[1]), (b[2]-b[0])*(b[3]-b[1]))
    return intersection / area if area > 0 else 0

def order_blocks(blocks, width):
    """Conservative two-column heuristic with full-width anchors."""
    mid = width / 2
    left = [b for b in blocks if b["bbox"][2] <= mid + width*.025 and b["bbox"][0] < mid-width*.15]
    right = [b for b in blocks if b["bbox"][0] >= mid-width*.025 and b["bbox"][2] > mid+width*.15]
    if len(left)<2 or len(right)<2:
        return sorted(blocks, key=lambda b:(b["bbox"][1],b["bbox"][0])), "single_or_uncertain"
    anchors = sorted([b for b in blocks if b not in left and b not in right],key=lambda b:b["bbox"][1])
    remaining = left + right
    ordered = []
    for anchor in anchors:
        before = [b for b in remaining if b["bbox"][1] < anchor["bbox"][1]]
        ordered.extend(sorted(before,key=lambda b:(b in right,b["bbox"][1],b["bbox"][0])))
        remaining = [b for b in remaining if b not in before]
        ordered.append(anchor)
    ordered.extend(sorted(remaining,key=lambda b:(b in right,b["bbox"][1],b["bbox"][0])))
    return ordered, "two_column_candidate"

def extract_pdf(path):
    pages = []
    with fitz.open(Path(path)) as pdf:
        for i,page in enumerate(pdf):
            blocks = []
            duplicates = 0
            for raw in page.get_text("blocks",sort=False):
                if raw[6] != 0 or not raw[4].strip():
                    continue
                text = raw[4].strip()
                bbox = list(raw[:4])
                normalized = " ".join(text.split())
                if any(normalized == " ".join(b["text"].split()) and overlap(bbox,b["bbox"]) >= .8 for b in blocks):
                    duplicates += 1
                    continue
                blocks.append({"block_id":f"p{i+1}:b{raw[5]}","bbox":bbox,"text":text,"type":classify(text)})
            ordered, layout = order_blocks(blocks,page.rect.width)
            flags = []
            if not ordered: flags.append("no_text_ocr_review")
            if layout == "two_column_candidate": flags.append("reading_order_review")
            if duplicates: flags.append("overlapping_duplicate_removed")
            pages.append({"page":i+1,"width":page.rect.width,"height":page.rect.height,"layout":layout,"blocks":ordered,"text":"\n\n".join(b["text"] for b in ordered),"duplicates_removed":duplicates,"flags":flags})
        return {"version":VERSION,"filename":Path(path).name,"metadata":pdf.metadata,"pages":pages}
