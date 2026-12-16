from pathlib import Path
from dotenv import dotenv_values
from pymongo import MongoClient
from pymongo.operations import SearchIndexModel
from app.verified_memory import INDEX

def main():
    cfg = dotenv_values(Path(__file__).resolve().parents[1]/".env")
    with MongoClient(cfg["MONGO_URI"]) as client:
        db = client[cfg.get("MONGO_DB") or "researchos"]
        if "verified_knowledge" not in db.list_collection_names():
            db.create_collection("verified_knowledge")
        coll = db.verified_knowledge
        existing = {i["name"]:i for i in coll.list_search_indexes()}
        if INDEX not in existing:
            print(coll.create_search_index(SearchIndexModel(name=INDEX,type="vectorSearch",
                definition={"fields":[{"type":"vector","path":"embedding","numDimensions":int(cfg.get("EMBEDDING_DIMENSIONS") or 768),"similarity":"cosine"},
                *[{"type":"filter","path":p} for p in ("knowledge_base_id","document_id","verification_version","embedding_model")]]})))
        else:
            print(INDEX,existing[INDEX].get("status"),"queryable",existing[INDEX].get("queryable"))
        print("Wait for READY and queryable before using memory.")

if __name__ == "__main__":
    main()
