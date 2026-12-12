"""Validate structural + asset invariants; estimates exclude indexes and deferred rows."""
from bson import BSON
from bson.binary import Binary, BinaryVectorDtype

ASSET_KINDS = {"figure", "table", "caption"}


def validate(result):
    parents = {p["id"]: p for p in result["parents"]}
    errors = []
    if len(parents) != len(result["parents"]):
        errors.append("duplicate parent IDs")
    seen = set()
    coverage = {pid: [] for pid in parents}
    for c in result["chunks"]:
        if c["id"] in seen:
            errors.append("duplicate chunk ID: " + c["id"])
        seen.add(c["id"])
        p = parents.get(c["parent_id"])
        if not p:
            errors.append("missing parent: " + c["id"])
            continue
        if (not 0 <= c["start"] < c["end"] <= len(p["text"])
                or p["text"][c["start"]:c["end"]] != c["text"]):
            errors.append("invalid offsets: " + c["id"])
        if not c["sources"] or any(
            s["block_id"] not in {ps["block_id"] for ps in p["sources"]}
            for s in c["sources"]
        ):
            errors.append("invalid sources: " + c["id"])
        if c["kind"] in ASSET_KINDS:
            parent_assets = {a["asset_id"] for a in p.get("assets", [])}
            chunk_assets = {a["asset_id"] for a in c.get("assets", [])}
            if c["kind"] in {"figure", "table"} and not chunk_assets:
                errors.append("asset chunk missing assets: " + c["id"])
            if not chunk_assets <= parent_assets:
                errors.append("asset not declared on parent: " + c["id"])
        if c["kind"] != "micro":
            coverage[p["id"]].append((c["start"], c["end"]))
    for pid, p in parents.items():
        covered = bytearray(len(p["text"]))
        for a, b in coverage[pid]:
            if 0 <= a < b <= len(covered):
                covered[a:b] = b"\x01" * (b - a)
        if any(not flag and not char.isspace() for flag, char in zip(covered, p["text"])):
            errors.append("uncovered parent text: " + pid)
    return errors


def _strip_bytes(record):
    """Asset image bytes are stored out-of-band; don't count them in the chunk budget."""
    out = dict(record)
    assets = out.get("assets")
    if assets:
        out["assets"] = [{k: v for k, v in a.items() if k != "data"} for a in assets]
    return out


def estimate(result):
    vector = Binary.from_vector([0.1] * 768, BinaryVectorDtype.FLOAT32)
    parent_bytes = sum(len(BSON.encode(_strip_bytes(p))) for p in result["parents"])
    chunk_bytes = sum(
        len(BSON.encode(dict(_strip_bytes(c), embedding=vector)))
        for c in result["chunks"]
    )
    deferred_bytes = sum(len(BSON.encode(_strip_bytes(p))) for p in result["deferred"])
    image_bytes = sum(
        a.get("bytes_len", 0)
        for p in result["parents"]
        for a in p.get("assets", [])
        if a.get("kind") == "image"
    )
    return {
        "parent_bytes": parent_bytes,
        "chunk_bytes_with_vectors": chunk_bytes,
        "deferred_bytes": deferred_bytes,
        "image_bytes_out_of_band": image_bytes,
    }
