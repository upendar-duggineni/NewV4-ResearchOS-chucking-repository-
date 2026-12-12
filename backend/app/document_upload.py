import hashlib
import os
from contextlib import closing
import logging
from datetime import datetime, timezone
from pathlib import Path
import boto3
import fitz
from dotenv import dotenv_values
from fastapi import HTTPException

MAX_BYTES = 25 * 1024 * 1024
log = logging.getLogger(__name__)

def store_pdf(db, kb, filename, data):
    if not db.knowledge_bases.find_one({"_id": kb}):
        raise HTTPException(404, "Knowledge base not found")
    filename = (filename or "").replace("\\", "/").split("/")[-1]
    if not filename.lower().endswith(".pdf") or not data.startswith(b"%PDF-"):
        raise HTTPException(422, "Only PDF documents are supported")
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "Maximum PDF size is 25 MB")
    try:
        with fitz.open(stream=data, filetype="pdf") as pdf:
            if pdf.needs_pass or not len(pdf):
                raise ValueError("Encrypted or empty PDF")
            pages = len(pdf)
    except Exception:
        raise HTTPException(422, "Invalid or password-protected PDF")
    cfg = {**dotenv_values(Path(__file__).resolve().parents[1] / ".env"), **os.environ}
    bucket = cfg.get("S3_BUCKET_NAME")
    if not bucket:
        raise HTTPException(503, "S3 bucket is not configured")
    digest = hashlib.sha256(data).hexdigest()
    doc_id = hashlib.sha256((kb + ":" + digest).encode()).hexdigest()
    existing = db.document_uploads.find_one({"_id": doc_id, "status": "stored"})
    if existing:
        return public_record(existing)
    key = "researchos/documents/" + doc_id + ".pdf"
    options = {"region_name": cfg.get("AWS_REGION") or "ap-south-1"}
    for env, arg in [("AWS_ACCESS_KEY_ID","aws_access_key_id"),("AWS_SECRET_ACCESS_KEY","aws_secret_access_key"),("AWS_SESSION_TOKEN","aws_session_token")]:
        if cfg.get(env):
            options[arg] = cfg[env]
    try:
        with closing(boto3.client("s3", **options)) as s3:
            s3.put_object(Bucket=bucket, Key=key, Body=data, ContentType="application/pdf", ServerSideEncryption="AES256")
        record = {"_id":doc_id, "knowledge_base_id":kb, "filename":filename,
                  "file_hash":digest, "size_bytes":len(data), "pages":pages,
                  "storage_provider":"s3", "bucket":bucket, "storage_key":key,
                  "status":"stored", "processing_status":"pending",
                  "uploaded_at":datetime.now(timezone.utc)}
        db.document_uploads.update_one({"_id":doc_id}, {"$setOnInsert":record}, upsert=True)
        return public_record(db.document_uploads.find_one({"_id":doc_id}))
    except Exception:
        log.exception("Document storage failed")
        raise HTTPException(502, "Document storage failed; check AWS and database configuration")

def public_record(record):
    return {"id":record["_id"], "filename":record["filename"], "pages":record["pages"],
            "size_bytes":record["size_bytes"], "status":record["status"],
            "processing_status":record["processing_status"],
            "embedded_chunks":record.get("embedded_chunks",0), "total_chunks":record.get("total_chunks",0), "error":record.get("error"),
            "uploaded_at":record["uploaded_at"].replace(tzinfo=timezone.utc).isoformat() if record["uploaded_at"].tzinfo is None else record["uploaded_at"].isoformat()}
