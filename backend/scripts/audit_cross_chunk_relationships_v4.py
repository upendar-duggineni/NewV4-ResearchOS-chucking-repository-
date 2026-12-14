"""Offline V4 semantic neighbour audit; no API or database writes."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--vectors", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--top-k", type=int, default=10)
    a = p.parse_args()
    rows = json.loads(a.manifest.read_text(encoding="utf-8-sig"))
    summary = json.loads((a.vectors.parent / "summary.json").read_text())
    if summary["manifest_sha256"] != hashlib.sha256(a.manifest.read_bytes()).hexdigest():
        raise ValueError("Manifest provenance mismatch")
    by_id = {r["id"]: r for r in rows}
    if len(by_id) != len(rows) or a.top_k < 1:
        raise ValueError("Invalid manifest or top-k")
    for r in rows:
        if r["model"] != summary["model"] or r["dimensions"] != summary["dimensions"] or hashlib.sha256(r["text"].encode()).hexdigest() != r["input_sha256"]:
            raise ValueError("Input mismatch")
    with np.load(a.vectors, allow_pickle=False) as data:
        ids = data["ids"].tolist()
        v = data["vectors"].astype(np.float64)
    if len(ids) != len(rows) or set(ids) != set(by_id) or v.shape != (len(ids), summary["dimensions"]) or not np.isfinite(v).all():
        raise ValueError("Vector mismatch")
    norms = np.linalg.norm(v, axis=1)
    if np.any(norms == 0):
        raise ValueError("Zero vector")
    v /= norms[:, None]
    docs = np.array([by_id[i]["document"] for i in ids])
    edges = {}
    counts = {"within_document": 0, "cross_document": 0}
    for start in range(0, len(ids), 128):
        scores = v[start:start+128] @ v.T
        for offset, s in enumerate(scores):
            i = start + offset
            for scope, mask in (("within_document", docs == docs[i]), ("cross_document", docs != docs[i])):
                mask[i] = False
                candidates = np.flatnonzero(mask)
                order = candidates[np.argsort(-s[candidates], kind="stable")[:a.top_k]]
                for rank, j in enumerate(order, 1):
                    counts[scope] += 1
                    pair = tuple(sorted((ids[i], ids[j])))
                    if pair not in edges:
                        edges[pair] = {"source_chunk_id": pair[0], "target_chunk_id": pair[1], "scope": scope, "cosine_similarity": float(np.clip(s[j], -1, 1)), "relationship_type": "semantic_neighbour_candidate", "verification_status": "pending", "directions": []}
                    edges[pair]["directions"].append({"from": ids[i], "rank": rank})
    records = sorted(edges.values(), key=lambda r: (-r["cosine_similarity"], r["source_chunk_id"], r["target_chunk_id"]))
    for r in records:
        for side in ("source", "target"):
            item = by_id[r[side+"_chunk_id"]]
            r[side+"_document"] = item["document"]
            r[side+"_kind"] = item["kind"]
        r["exact_input_match"] = by_id[r["source_chunk_id"]]["input_sha256"] == by_id[r["target_chunk_id"]]["input_sha256"]
    review = []
    for scope in counts:
        subset = [r for r in records if r["scope"] == scope]
        # Include high, middle and low ranked candidates, not just easy matches.
        for band in np.array_split(np.arange(len(subset)), 3):
            if len(band):
                for k in np.linspace(0, len(band)-1, min(10,len(band)), dtype=int):
                    r = dict(subset[int(band[k])])
                    r["source_text"] = by_id[r["source_chunk_id"]]["text"]
                    r["target_text"] = by_id[r["target_chunk_id"]]["text"]
                    r["review_label"] = None
                    review.append(r)
    result = {"documents": len(set(docs)), "chunks": len(ids), "top_k_per_scope": a.top_k, "directed_candidates": counts, "unique_pairs": {scope: sum(r["scope"] == scope for r in records) for scope in counts}, "exact_input_matches_among_candidates": sum(r["exact_input_match"] for r in records), "review_pairs": len(review), "verified_scientific_relationships": 0, "api_calls": 0, "database_writes": 0, "status": "candidate_discovery_complete"}
    a.output.mkdir(parents=True, exist_ok=True)
    for name, value in (("relationships.json", records), ("review_sample.json", review), ("summary.json", result)):
        (a.output/name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))

if __name__ == "__main__":
    main()
