import argparse,getpass,json
from pymongo import MongoClient
COLLECTIONS=("publications_v4","sections_v4","chunks_v4","tables_v4","figures_v4","equations_v4","supplementary_v4","deferred_v4","excluded_v4","ingestion_jobs_v4")
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    uri=getpass.getpass("Final Atlas connection URI (hidden): ").strip()
    with MongoClient(uri,serverSelectionTimeoutMS=15000) as client:
        client.admin.command("ping")
        db=client["researchos"]
        existing=set(db.list_collection_names())
        missing=[c for c in COLLECTIONS if c not in existing]
        print(json.dumps({"database":db.name,"existing":sorted(existing),"to_create":missing},indent=2))
        if not a.apply: return
        if input("Confirm this is the final V4 cluster. Type CREATE: ")!="CREATE": return
        for c in missing: db.create_collection(c)
        db.chunks_v4.create_index([("knowledge_base_id",1),("publication_id",1),("kind",1)],name="kb_publication_kind_v4")
        print(json.dumps({"collections":{c:db[c].count_documents({}) for c in COLLECTIONS},"status":"namespace_initialized","vector_index_created":False,"records_uploaded":0},indent=2))
if __name__=="__main__": main()
