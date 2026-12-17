"""Load publications whose chunks and embeddings were ALREADY built into MongoDB (no chunking, no embedding calls).

Each of the original 18 papers has a prebuilt folder  <prebuilt>/<PMID>/  with
    unified_mvp_final/chunks.json, unified_mvp_final/manifest.json, embeddings_mvp_final/vectors.npz
made with gemini-embedding-2 at 768 dimensions. This script validates those files and writes them to the three
collections the app searches (text_v4, tables_v4, images_v4) with their vector-search indexes. It uses the
MONGODB_URI in backend/.env (no password prompt). Safe to re-run: records are upserted by id.

  python scripts/pipeline/load_prebuilt_publications.py --pdf-dir knowledge_base --prebuilt <.../mvp_18/documents>          # dry run
  python scripts/pipeline/load_prebuilt_publications.py --pdf-dir knowledge_base --prebuilt <...> --yes                   # write

The PDFs only decide WHICH papers to load (their file names are PMIDs). The app never reads the PDFs.
"""
import argparse
import hashlib
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from bson.binary import Binary
from pymongo import ReplaceOne
from pymongo.operations import SearchIndexModel

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app import retrieval_v4 as rv  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
MODEL, DIM = "gemini-embedding-2", 768
COLLECTIONS = {"text_v4": "text_vector_index", "tables_v4": "tables_vector_index", "images_v4": "images_vector_index"}

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--prebuilt", required=True, help="folder holding one sub-folder per PMID (…/mvp_18/documents)")
ap.add_argument("--pdf-dir", default=str(ROOT / "knowledge_base"), help="PDFs named <PMID>.pdf choose the papers")
ap.add_argument("--pmids", nargs="*", help="explicit PMIDs instead of --pdf-dir")
ap.add_argument("--yes", action="store_true", help="really write to MongoDB (default: validate and show the plan only)")
args = ap.parse_args()


def read(path):
    if not path.is_file():
        raise SystemExit(f"Missing prerequisite: {path}")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def check(ok, message):
    if not ok:
        raise SystemExit(f"VALIDATION FAILED: {message}")


def destination(kind):
    if kind in ("scientific_prose", "scientific_equation", "cross_document_scientific"):
        return "text_v4"
    if kind == "figure_caption" or kind.startswith("scientific_visual_"):
        return "images_v4"
    if kind == "scientific_table_row":
        return "tables_v4"
    raise SystemExit(f"VALIDATION FAILED: unknown evidence kind {kind}")


def build_rows(pmid, folder, kb):
    chunks = read(folder / "unified_mvp_final/chunks.json")
    manifest = read(folder / "unified_mvp_final/manifest.json")
    vec_path = folder / "embeddings_mvp_final/vectors.npz"
    check(vec_path.is_file(), f"{pmid}: missing embeddings {vec_path}")
    with np.load(vec_path, allow_pickle=False) as z:
        ids = z["ids"].astype(str).tolist()
        vectors = z["vectors"].astype("<f4")
    cm, mm = {c["id"]: c for c in chunks}, {m["id"]: m for m in manifest}
    check(len(chunks) == len(manifest) == len(ids) == len(cm) == len(mm) == len(set(ids)) > 0, f"{pmid}: count or duplicate id mismatch")
    check(set(cm) == set(mm) == set(ids), f"{pmid}: id mismatch")
    check(vectors.shape == (len(ids), DIM) and np.isfinite(vectors).all() and (np.linalg.norm(vectors, axis=1) > 0).all(), f"{pmid}: invalid vectors")
    pubs = {c["document"] for c in chunks}
    check(len(pubs) == 1, f"{pmid}: expected one publication in the chunks")
    pub = next(iter(pubs))
    rows = []
    for cid, v in zip(ids, vectors):
        c, m = cm[cid], mm[cid]
        check(m["model"] == MODEL and m["dimensions"] == DIM and m["document"] == pub, f"{pmid}: embedding model/dimensions mismatch")
        check(sha(m["text"]) == m["input_sha256"] and c["embedding_text"] == m["text"], f"{pmid}: embedding input hash mismatch")
        rows.append(dict(_id=sha(f"{kb}:{cid}"), chunk_id=cid, knowledge_base_id=kb, publication_id=pub, kind=c["kind"],
                         text=c["text"], embedding_text=m["text"], embedding=Binary(bytes([0x27, 0]) + v.tobytes(), subtype=9),
                         embedding_model=MODEL, embedding_dimensions=DIM, embedding_input_sha256=m["input_sha256"],
                         source_record=c["source_record"], schema_version="v4-mvp-four-collections-1", production_approved=False,
                         searchable=True, source_file=f"{pmid}.pdf"))
    return pub, rows


pmids = args.pmids or sorted(p.stem for p in Path(args.pdf_dir).glob("*.pdf") if p.stem.isdigit())
check(pmids, f"no <PMID>.pdf files found in {args.pdf_dir}")
kb = rv.kb_id()
prebuilt = Path(args.prebuilt)
plan = {}
for pmid in pmids:
    pub, rows = build_rows(pmid, prebuilt / pmid, kb)
    groups = defaultdict(list)
    for r in rows:
        groups[destination(r["kind"])].append(r)
    plan[pmid] = (pub, groups)
    print(f"validated {pmid} ({pub}): " + ", ".join(f"{n} {len(g)}" for n, g in sorted(groups.items())) + f" | {len(rows)} chunks, 0 new embedding calls")

c = rv.cfg()
db = rv._db()
print(f"\ntarget: database '{db.name}', knowledge base '{kb}', papers {pmids}")
print("existing collections:", sorted(db.list_collection_names()) or "none (empty database)")
if not args.yes:
    print("\nDRY RUN: nothing written. Add --yes to load.")
    sys.exit(0)

for name, index in COLLECTIONS.items():
    if name not in db.list_collection_names():
        db.create_collection(name)
    col = db[name]
    col.create_index([("knowledge_base_id", 1), ("publication_id", 1)])
    if not list(col.list_search_indexes(name=index)):
        col.create_search_index(SearchIndexModel(name=index, type="vectorSearch", definition={"fields": [
            {"type": "vector", "path": "embedding", "numDimensions": DIM, "similarity": "cosine"},
            *[{"type": "filter", "path": f} for f in ("knowledge_base_id", "publication_id", "kind", "searchable")]]}))
        print("created search index", index)
if "relationships_v4" not in db.list_collection_names():
    db.create_collection("relationships_v4")
db.relationships_v4.create_index([("knowledge_base_id", 1), ("source_chunk_id", 1)])
db.relationships_v4.create_index([("knowledge_base_id", 1), ("target_chunk_id", 1)])

for pmid, (pub, groups) in plan.items():
    scope = dict(knowledge_base_id=kb, publication_id=pub)
    for name in COLLECTIONS:   # refuse a stale or mixed release instead of silently deleting
        expected = {r["_id"] for r in groups.get(name, [])}
        previous = {r["_id"] for r in db[name].find({**scope, "searchable": True}, {"_id": 1})}
        check(not previous - expected, f"stale searchable records in {name} for {pmid}; reconcile before retrying")
    for name, rows in groups.items():
        db[name].bulk_write([ReplaceOne({"_id": r["_id"], **scope}, r, upsert=True) for r in rows])
    for name, rows in groups.items():   # read back and compare the stored vectors
        stored = {r["_id"]: r for r in db[name].find({**scope, "searchable": True})}
        check(set(stored) == {r["_id"] for r in rows}, f"count/id mismatch in {name} for {pmid}")
        check(all(bytes(stored[r["_id"]]["embedding"]) == bytes(r["embedding"]) for r in rows), f"vector readback mismatch in {name} for {pmid}")
    print(f"loaded {pmid}: " + ", ".join(f"{n} {len(g)}" for n, g in sorted(groups.items())) + "  (read-back verified)")

print("\nwaiting for the search indexes to become queryable (usually under 2 minutes)...")
deadline = time.time() + 300
while time.time() < deadline:
    status = {n: [x.get("queryable") for x in db[n].list_search_indexes()] for n in COLLECTIONS}
    if all(s and all(s) for s in status.values()):
        break
    time.sleep(8)
print("search indexes:", {n: ("queryable" if s and all(s) else "NOT READY") for n, s in status.items()})
print("collection counts:", {n: db[n].count_documents({"knowledge_base_id": kb}) for n in list(COLLECTIONS) + ["relationships_v4"]})
print("done. Restart the backend so it reloads the keyword index.")
