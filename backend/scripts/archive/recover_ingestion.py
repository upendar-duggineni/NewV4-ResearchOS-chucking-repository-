"""Run only with all API/ingestion processes stopped. No deletion of saved embeddings."""
import argparse
import os
from dotenv import dotenv_values
from pymongo import MongoClient
from app.s3_ingestion import process_document

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--resume",action="store_true",help="Confirm all other ingestion processes are stopped and resume jobs")
    args=p.parse_args()
    cfg={**dotenv_values(),**os.environ}
    kb=cfg.get("KNOWLEDGE_BASE_ID","research_kb")
    with MongoClient(cfg["MONGO_URI"]) as client:
        db=client[cfg.get("MONGO_DB") or "researchos"]
        scope={"knowledge_base_id":kb,"processing_status":{"$in":["pending","extracting","chunking","embedding"]}}
        jobs=list(db.document_uploads.find(scope,{"filename":1,"processing_status":1}))
        print("Recoverable jobs:",len(jobs))
        for j in jobs:
            print(j.get("filename"),j["processing_status"])
        if not args.resume:
            print("Read-only preview. Stop all ingestion processes before using --resume.")
            return
        for j in jobs:
            result=db.document_uploads.update_one({"_id":j["_id"],"knowledge_base_id":kb,"processing_status":j["processing_status"]},{"$set":{"processing_status":"pending","error":None}})
            if result.matched_count:
                process_document(j["_id"],kb)
                current=db.document_uploads.find_one({"_id":j["_id"]})
                print(j.get("filename"),current.get("processing_status"))
if __name__=="__main__":
    main()
