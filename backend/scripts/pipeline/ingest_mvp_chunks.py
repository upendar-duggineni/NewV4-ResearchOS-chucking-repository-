
import json
import hashlib
import getpass
import argparse
from pathlib import Path
from collections import Counter
from urllib.parse import quote_plus

import numpy as np
from pymongo import MongoClient, ReplaceOne
from bson.binary import Binary

parser = argparse.ArgumentParser()
parser.add_argument("--pilot", required=True)
args = parser.parse_args()

pilot = Path(args.pilot)

DB = "researchos_mvp"
KB = "research_mvp_18"
MODEL = "gemini-embedding-2"
DIMENSIONS = 768

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

chunks = read(pilot / "unified_mvp_final/chunks.json")
manifest = read(pilot / "unified_mvp_final/manifest.json")

with np.load(
    pilot / "embeddings_mvp_final/vectors.npz",
    allow_pickle=False
) as data:
    ids = data["ids"].astype(str).tolist()
    vectors = data["vectors"].astype("<f4")

# Validate before connecting to MongoDB

assert len(chunks) == len(manifest) == len(ids)
assert len(chunks) > 0
assert vectors.shape == (len(ids), DIMENSIONS)
assert np.isfinite(vectors).all()
assert (np.linalg.norm(vectors, axis=1) > 0).all()

chunk_map = {c["id"]: c for c in chunks}
manifest_map = {m["id"]: m for m in manifest}
vector_map = dict(zip(ids, vectors))

assert len(chunk_map) == len(chunks)
assert len(manifest_map) == len(manifest)
assert len(vector_map) == len(ids)

assert set(chunk_map) == set(manifest_map) == set(vector_map)

assert len({
    m["input_sha256"] for m in manifest
}) == len(manifest)

publications = {c["document"] for c in chunks}
assert len(publications) == 1

publication = next(iter(publications))

documents = []

for cid, chunk in chunk_map.items():
    m = manifest_map[cid]

    assert m["model"] == MODEL
    assert m["dimensions"] == DIMENSIONS
    assert m["document"] == publication
    assert sha(m["text"]) == m["input_sha256"]
    assert chunk["embedding_text"] == m["text"]

    vector = vector_map[cid]

    documents.append({
        "_id": sha(f"{KB}:{cid}"),
        "chunk_id": cid,
        "knowledge_base_id": KB,
        "publication_id": publication,
        "kind": chunk["kind"],
        "text": chunk["text"],
        "embedding_text": m["text"],
        "embedding": Binary(
            bytes([0x27, 0]) + vector.tobytes(),
            subtype=9
        ),
        "embedding_model": MODEL,
        "embedding_dimensions": DIMENSIONS,
        "embedding_input_sha256": m["input_sha256"],
        "source_record": chunk["source_record"],
        "schema_version": "v4-mvp-1",
        "production_approved": False
    })

print("Local validation PASSED")
print("Publication:", publication)
print("Chunks:", len(documents))

password = quote_plus(
    getpass.getpass("MongoDB password: ")
)

uri = (
    "mongodb+srv://researchos_v4_user:"
    + password
    + "@researchos-v4-final.uqtailx.mongodb.net/"
    "?retryWrites=true&w=majority"
)

client = MongoClient(uri, serverSelectionTimeoutMS=15000)
client.admin.command("ping")

collection = client[DB]["chunks_v4"]

scope = {
    "knowledge_base_id": KB,
    "publication_id": publication
}

expected_ids = {d["_id"] for d in documents}

previous_ids = {
    d["_id"]
    for d in collection.find(scope, {"_id": 1})
}

print("MongoDB connection PASSED")
print("Existing chunks:", len(previous_ids))
print("New chunks:", len(expected_ids - previous_ids))
print("Existing IDs:", len(expected_ids & previous_ids))

if input("Type INGEST to continue: ") != "INGEST":
    raise SystemExit("Cancelled. No writes performed.")

with client.start_session() as session:
    with session.start_transaction():

        collection.bulk_write([
            ReplaceOne(
                {"_id": d["_id"], **scope},
                d,
                upsert=True
            )
            for d in documents
        ], session=session)

        stored = list(collection.find(
            {**scope, "_id": {"$in": list(expected_ids)}},
            session=session
        ))

        assert len(stored) == len(documents)

        expected = {d["_id"]: d for d in documents}

        for row in stored:
            original = expected[row["_id"]]

            assert row["embedding_dimensions"] == DIMENSIONS
            assert row["embedding_input_sha256"] == \
                original["embedding_input_sha256"]

            assert bytes(row["embedding"]) == \
                bytes(original["embedding"])

            assert row["embedding"].subtype == 9

summary = {
    "database": DB,
    "collection": "chunks_v4",
    "knowledge_base": KB,
    "publication": publication,
    "previous_chunks": len(previous_ids),
    "inserted": len(expected_ids - previous_ids),
    "updated": len(expected_ids & previous_ids),
    "stored_current_release": len(documents),
    "total_publication_chunks": collection.count_documents(scope),
    "older_chunks_retained": len(previous_ids - expected_ids),
    "chunk_types": dict(Counter(
        d["kind"] for d in documents
    )),
    "embedding_dimensions": DIMENSIONS,
    "readback_validation": "PASSED",
    "database_writes": "COMMITTED",
    "production_approved": 0
}

(pilot / "mongodb_ingestion_summary.json").write_text(
    json.dumps(summary, indent=2),
    encoding="utf-8"
)

print(json.dumps(summary, indent=2))

client.close()
