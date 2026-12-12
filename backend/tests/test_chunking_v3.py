from app.scientific_chunking_v3 import build_chunks, VERSION
from app.chunk_quality_v3 import validate, estimate


def para(text, kind="body", assets=None, page=1):
    p = {
        "text": text,
        "kind": kind,
        "sources": [{"page": page, "block_id": f"p{page}:b{kind}", "bbox": [0, 0, 10, 10]}],
        "flags": [],
    }
    if assets is not None:
        p["assets"] = assets
    return p


def run(*paragraphs, heading="Results"):
    return build_chunks({"filename": "test.pdf", "sections": [{"heading": heading, "paragraphs": list(paragraphs)}]})


def test_single_version():
    r = run(para("Treatment reduced mortality in patients by 15%."))
    assert r["version"] == VERSION
    assert not validate(r)


def test_coverage_invariant():
    r = run(para("BMPR2 was significantly reduced. " * 310))
    assert not validate(r)
    assert len(r["parents"]) > 1
    assert all(len(p["text"].split()) <= 1000 for p in r["parents"])


def test_sentence_boundary_preserved():
    # Each child must end on a sentence-terminating character.
    r = run(para("Treatment reduced mortality in patients by 15% compared with controls. " * 80))
    children = [c for c in r["chunks"] if c["kind"] == "child"]
    for c in children[:-1]:
        assert c["text"].rstrip().endswith((".", "!", "?"))


def test_claim_measurements_extracted():
    r = run(para("Treatment reduced mortality by 15% (p < 0.05) across 240 patients."))
    assert any("%" in m for c in r["chunks"] for m in c.get("measurements", []))
    assert any("p < 0.05" in m.lower() or "p<0.05" in m.lower().replace(" ", "") for c in r["chunks"] for m in c.get("measurements", []))


def test_micro_catches_boundary_claim():
    r = run(para("Treatment reduced mortality in patients by 15% compared with controls. " * 60))
    assert not validate(r)
    for parent in r["parents"]:
        children = [c for c in r["chunks"] if c["parent_id"] == parent["id"] and c["kind"] == "child"]
        if len(children) > 1:
            boundary = children[1]["start"]
            assert any(
                c["parent_id"] == parent["id"] and c["kind"] == "micro"
                and c["start"] < boundary < c["end"]
                for c in r["chunks"]
            )


def test_deferred_uncertain_fragment():
    r = run(para("n = 3", "review"))
    assert not r["chunks"] and len(r["deferred"]) == 1


def test_references_section_deferred():
    r = run(para("Reference text."), heading="References")
    assert not r["chunks"] and r["deferred"]


def test_caption_atomic():
    r = run(para("Fig 1. BMPR2 expression.", "caption"))
    assert r["chunks"][0]["kind"] == "caption"
    assert not validate(r)


def test_figure_requires_asset():
    asset = {
        "asset_id": "p1:img:abc",
        "kind": "image",
        "page": 1,
        "bbox": [0, 0, 100, 100],
        "sha256": "abc" * 20,
        "mime": "image/png",
        "bytes_len": 2048,
    }
    r = run(para("Fig 1. BMPR2 expression.", "figure", assets=[asset]))
    figure_chunks = [c for c in r["chunks"] if c["kind"] == "figure"]
    assert figure_chunks
    assert figure_chunks[0]["assets"] and figure_chunks[0]["assets"][0]["asset_id"] == asset["asset_id"]
    assert not validate(r)


def test_table_row_carries_schema():
    headers = ["Group", "Outcome", "p-value"]
    cells = ["Treatment", "Reduced mortality", "0.03"]
    asset = {
        "asset_id": "p2:table0:row1",
        "kind": "table_row",
        "page": 2,
        "bbox": [0, 0, 300, 20],
        "table_id": "p2:table0",
        "row_index": 1,
        "headers": headers,
        "cells": cells,
        "row": dict(zip(headers, cells)),
    }
    row = para("; ".join(f"{h}: {c}" for h, c in zip(headers, cells)), "table", assets=[asset], page=2)
    row["table_schema"] = {"table_id": "p2:table0", "headers": headers, "cells": cells, "row_index": 1, "page": 2}
    r = run(row, heading="Table evidence (page 2, region 1)")
    table_chunks = [c for c in r["chunks"] if c["kind"] == "table"]
    assert table_chunks and table_chunks[0]["table_schema"]["headers"] == headers
    assert not validate(r)


def test_bridge_short_prose_merges_run():
    r = run(para("Endothelial cells were cultured."), para("A", "review"), para("The cells were treated with BMP4."))
    assert len(r["parents"]) == 1
    assert len(r["deferred"]) == 1
    assert "deferred_gap_review" in r["parents"][0]["flags"]
    assert not validate(r)


def test_numeric_gap_not_bridged():
    r = run(para("Endothelial cells were cultured."), para("n = 3", "review"), para("The cells were treated with BMP4."))
    assert len(r["parents"]) == 2
    assert not validate(r)


def test_caption_boundary_preserved():
    r = run(para("Endothelial cells were cultured."), para("Fig 1. Cells.", "caption"), para("The cells were treated with BMP4."))
    assert len(r["parents"]) == 3
    assert not validate(r)


def test_storage_estimate_excludes_image_bytes():
    asset = {
        "asset_id": "p1:img:abc",
        "kind": "image",
        "page": 1,
        "bbox": [0, 0, 100, 100],
        "sha256": "abc" * 20,
        "mime": "image/png",
        "bytes_len": 99999,
        "data": b"x" * 99999,
    }
    r = run(para("Fig 1. BMPR2 expression.", "figure", assets=[asset]))
    est = estimate(r)
    assert est["image_bytes_out_of_band"] == 99999
    assert est["chunk_bytes_with_vectors"] < 10_000
