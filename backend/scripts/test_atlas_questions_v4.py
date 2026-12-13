import getpass
from urllib.parse import quote_plus
import requests
import numpy as np
from pymongo import MongoClient
from pymongo.errors import PyMongoError

MODEL = "gemini-embedding-2"
INDEX = "scientific_vector_index"
SCOPE = {"knowledge_base_id": "research_kb_v4", "publication_id": "PMC13332116"}

def main():
    password = quote_plus(getpass.getpass("MongoDB database password: "))
    uri = ("mongodb+srv://researchos_v4_user:" + password +
           "@researchos-v4-final.uqtailx.mongodb.net/?retryWrites=true&w=majority")
    with MongoClient(uri, serverSelectionTimeoutMS=15000) as client:
        client.admin.command("ping")
        col = client["researchos"]["chunks_v4"]
        count = col.count_documents(SCOPE)
        print("Available pilot chunks:", count)
        if count != 143:
            raise RuntimeError("Expected exactly 143 pilot chunks")
        indexes = list(col.list_search_indexes(name=INDEX))
        if not indexes or not indexes[0].get("queryable", False):
            print("Vector index missing or not queryable. Create it in Atlas and wait until ready.")
            return
        key = getpass.getpass("Gemini API key: ").strip()
        if len(key) < 20 or any(c.isspace() for c in key):
            raise ValueError("Invalid key format")
        with requests.Session() as session:
            while True:
                q = input("\nAsk a question (exit to quit): ").strip()
                if q.lower() in {"exit", "quit"}:
                    break
                if not q:
                    continue
                try:
                    response = session.post(
                        "https://generativelanguage.googleapis.com/v1beta/models/" + MODEL + ":embedContent",
                        headers={"x-goog-api-key": key},
                        json={"model": "models/" + MODEL,
                              "content": {"parts": [{"text": "task: search query | query: " + q}]},
                              "outputDimensionality": 768},
                        timeout=60)
                    if response.status_code != 200:
                        print("Embedding HTTP", response.status_code)
                        continue
                    v = np.asarray(response.json()["embedding"]["values"], dtype=np.float32)
                    if v.shape != (768,) or not np.isfinite(v).all() or np.linalg.norm(v) == 0:
                        raise ValueError("Invalid query vector")
                    rows = list(col.aggregate([
                        {"$vectorSearch": {"index": INDEX, "path": "embedding",
                         "queryVector": v.tolist(), "numCandidates": 143,
                         "limit": 5, "filter": SCOPE}},
                        {"$project": {"_id": 0, "chunk_id": 1, "kind": 1, "text": 1,
                         "source_record": 1, "source_file": 1,
                         "score": {"$meta": "vectorSearchScore"}}}
                    ]))
                    if not rows:
                        print("No evidence returned")
                    for i, r in enumerate(rows, 1):
                        src = r.get("source_record", {})
                        print("\n" + "=" * 70)
                        print(f"Rank {i} | Score {r['score']:.4f} | {r['kind']}")
                        print("Chunk:", r["chunk_id"])
                        print("Source:", r.get("source_file"))
                        print("Section:", src.get("section_path"))
                        print("XML paths:", src.get("source_paths", src.get("xml_path")))
                        print("Page candidates (not verified):", src.get("page_candidates"))
                        print(r["text"])
                except (requests.RequestException, PyMongoError, ValueError, KeyError) as exc:
                    print("Query failed:", type(exc).__name__)
                    if isinstance(exc, PyMongoError):
                        print("MongoDB error:", str(exc).replace(key, "[REDACTED]"))
if __name__ == "__main__":
    main()
