"""Single worker MVP. Never run alongside legacy background ingestion.
A durable lock deliberately fails closed after an unclean exit.
"""
import argparse
import logging
import os
import signal
from datetime import datetime, timezone
import time
import uuid
from dotenv import dotenv_values
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError
from app.s3_ingestion import process_document

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--recover-lock",action="store_true",help="Only after confirming the previous worker and all legacy ingestion processes are stopped")
    args=parser.parse_args()
    cfg={**dotenv_values(),**os.environ}
    if cfg.get("INGESTION_MODE")!="worker":
        raise SystemExit("Set INGESTION_MODE=worker in both API and worker")
    logging.basicConfig(level=logging.INFO)
    def shutdown(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, shutdown)
    owner=uuid.uuid4().hex
    kb=cfg.get("KNOWLEDGE_BASE_ID","research_kb")
    with MongoClient(cfg["MONGO_URI"]) as client:
        db=client[cfg.get("MONGO_DB") or "researchos"]
        locks=db.ingestion_locks
        if args.recover_lock:
            locks.delete_one({"_id":"single_ingestion_worker"})
        try:
            locks.insert_one({"_id":"single_ingestion_worker","owner":owner,"created_at":datetime.now(timezone.utc)})
        except DuplicateKeyError:
            raise SystemExit("Worker lock exists. Do not clear until previous worker is confirmed stopped.")
        try:
            scope={"knowledge_base_id":kb,"processing_status":{"$in":["extracting","chunking","embedding"]}}
            result=db.document_uploads.update_many(scope,{"$set":{"processing_status":"pending","error":None}})
            print("Recovered jobs:",result.modified_count,flush=True)
            print("Worker ready",flush=True)
            while True:
                job=db.document_uploads.find_one({"knowledge_base_id":kb,"processing_status":"pending"},sort=[("uploaded_at",1)])
                if job:
                    process_document(job["_id"],kb)
                else:
                    time.sleep(5)
        except KeyboardInterrupt:
            print("Worker stopped",flush=True)
        finally:
            locks.delete_one({"_id":"single_ingestion_worker","owner":owner})

if __name__=="__main__":
    main()
