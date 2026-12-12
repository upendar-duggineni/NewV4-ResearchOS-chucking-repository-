from contextlib import closing
from pathlib import Path
from typing import Literal
import logging
import os
import secrets
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi import FastAPI, HTTPException, Depends, UploadFile, File, Form, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field
from dotenv import dotenv_values
from pymongo import MongoClient
from .scientific_qa import ask
from .s3_ingestion import process_document, s3_client
from .document_upload import store_pdf, public_record, MAX_BYTES

BASE = Path(__file__).resolve().parents[1]
app = FastAPI(title="ResearchOS", version="0.4.0")
app.add_middleware(CORSMiddleware, allow_origins=[x.strip() for x in os.getenv("CORS_ORIGINS","http://localhost:5173,http://127.0.0.1:5173").split(",") if x.strip()], allow_methods=["GET","POST"], allow_headers=["*"])
log = logging.getLogger(__name__)

def load_config():
    return {**dotenv_values(BASE / ".env"), **os.environ}

basic = HTTPBasic(auto_error=False)

def require_team(credentials: HTTPBasicCredentials | None = Depends(basic)):
    cfg = load_config()
    password = cfg.get("TEAM_ACCESS_PASSWORD")
    if not password:
        if cfg.get("APP_ENV") == "production" or cfg.get("RENDER"):
            raise HTTPException(503,"Team access is not configured")
        return
    if credentials is None or not secrets.compare_digest(credentials.username.encode(),b"researchos") or not secrets.compare_digest(credentials.password.encode(),password.encode()):
        raise HTTPException(401,"Team authentication required",headers={"WWW-Authenticate":"Basic"})

def enqueue(db, record, kb, background_tasks):
    if load_config().get("INGESTION_MODE") == "worker":
        db.document_uploads.update_one({"_id":record["id"],"knowledge_base_id":kb,"processing_status":"failed"},{"$set":{"processing_status":"pending","error":None}})
    else:
        background_tasks.add_task(process_document,record["id"],kb)

def get_db():
    cfg = load_config()
    if not cfg.get("MONGO_URI"):
        raise HTTPException(503, "Database configuration missing")
    with MongoClient(cfg["MONGO_URI"], serverSelectionTimeoutMS=10000) as client:
        yield client[cfg.get("MONGO_DB") or "researchos"]

def ready_scope(kb):
    cfg = load_config()
    return {"knowledge_base_id":kb,"status":"ready","chunking_version":"research-v2",
            "embedding_model":cfg.get("GEMINI_EMBEDDING_MODEL") or "gemini-embedding-2",
            "embedding_dimensions":int(cfg.get("EMBEDDING_DIMENSIONS") or 768)}

@app.api_route("/health", methods=["GET","HEAD"])
def health():
    return {"status":"ok"}

@app.get("/knowledge-bases", dependencies=[Depends(require_team)])
def knowledge_bases(db=Depends(get_db)):
    return [{"id":k["_id"],"name":k.get("name",k["_id"]),
             "publication_count":db.publications_v2.count_documents(ready_scope(k["_id"]))}
            for k in db.knowledge_bases.find().sort("name",1)]

@app.get("/publications", dependencies=[Depends(require_team)])
def publications(knowledge_base_id: str, db=Depends(get_db)):
    return [{"id":p["_id"],"title":p.get("title") or p["filename"],
             "filename":p["filename"],"pages":p["pages"],"chunk_count":p.get("chunk_count",0)}
            for p in db.publications_v2.find(ready_scope(knowledge_base_id)).sort("filename",1)]

@app.get("/publications/{doc_id}/file", dependencies=[Depends(require_team)])
def original(doc_id: str, knowledge_base_id: str, db=Depends(get_db)):
    p = db.publications_v2.find_one(dict(ready_scope(knowledge_base_id),_id=doc_id))
    if not p:
        raise HTTPException(404,"Publication not found")
    if p.get("storage_provider") == "s3":
        try:
            with closing(s3_client(load_config())) as s3:
                url = s3.generate_presigned_url("get_object", Params={"Bucket":p["bucket"],"Key":p["storage_key"],"ResponseContentType":"application/pdf","ResponseContentDisposition":"inline"}, ExpiresIn=900)
            return RedirectResponse(url)
        except Exception:
            raise HTTPException(502,"PDF storage unavailable")
    if p.get("storage_provider") != "local":
        raise HTTPException(404,"Publication not found")
    path = BASE / "data" / p["_id"]
    if not path.is_file() or path.resolve().parent != (BASE / "data").resolve():
        raise HTTPException(404,"PDF not available locally")
    return FileResponse(path, media_type="application/pdf", filename=p["filename"], content_disposition_type="inline")

class Question(BaseModel):
    question: str = Field(min_length=1,max_length=4000)
    knowledge_base_id: str = Field(min_length=1,max_length=200)
    document_ids: list[str] | None = Field(default=None,max_length=200)
    mode: Literal["hybrid","memory","adaptive"] = "hybrid"

@app.post("/chat", dependencies=[Depends(require_team)])
def chat(body: Question, db=Depends(get_db)):
    question = body.question.strip()
    if not question:
        raise HTTPException(422,"Question cannot be blank")
    if not db.knowledge_bases.find_one({"_id":body.knowledge_base_id}):
        raise HTTPException(404,"Knowledge base not found")
    if body.document_ids is not None:
        ids = set(body.document_ids)
        if not ids:
            raise HTTPException(422,"Select at least one publication")
        if db.publications_v2.count_documents(dict(ready_scope(body.knowledge_base_id),_id={"$in":list(ids)})) != len(ids):
            raise HTTPException(422,"Invalid publication selection")
    try:
        return ask(question,body.knowledge_base_id,document_ids=body.document_ids,
                   use_memory=False,adaptive=False)
    except Exception:
        log.exception("Scientific QA failed")
        raise HTTPException(502,"Question answering failed; check backend configuration and provider availability")

@app.post("/documents/upload", dependencies=[Depends(require_team)])
def upload_document(background_tasks: BackgroundTasks, knowledge_base_id: str = Form(...), file: UploadFile = File(...), db=Depends(get_db)):
    try:
        data = file.file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "Maximum PDF size is 25 MB")
        record = store_pdf(db, knowledge_base_id, file.filename, data)
        if record['processing_status'] in ('pending','failed'):
            enqueue(db,record,knowledge_base_id,background_tasks)
        return record
    finally:
        file.file.close()

@app.get("/documents", dependencies=[Depends(require_team)])
def uploaded_documents(knowledge_base_id: str, db=Depends(get_db)):
    if not db.knowledge_bases.find_one({"_id":knowledge_base_id}):
        raise HTTPException(404,"Knowledge base not found")
    return [public_record(d) for d in db.document_uploads.find({"knowledge_base_id":knowledge_base_id}).sort("uploaded_at",-1)]

@app.post("/documents/{doc_id}/process", dependencies=[Depends(require_team)])
def retry_document(doc_id: str, knowledge_base_id: str, background_tasks: BackgroundTasks, db=Depends(get_db)):
    record = db.document_uploads.find_one({"_id":doc_id,"knowledge_base_id":knowledge_base_id})
    if not record:
        raise HTTPException(404,"Document not found")
    if record["processing_status"] in ("pending","failed"):
        enqueue(db,public_record(record),knowledge_base_id,background_tasks)
    return public_record(record)

@app.post("/ingestion/initialize", dependencies=[Depends(require_team)])
def initialize_ingestion(db=Depends(get_db)):
    cfg = load_config()
    kb = cfg.get("KNOWLEDGE_BASE_ID") or "research_kb"
    db.knowledge_bases.update_one({"_id":kb},{"$setOnInsert":{"name":"Research Library"}},upsert=True)
    return {"id":kb}

@app.get("/documents/{doc_id}/file", dependencies=[Depends(require_team)])
def uploaded_file(doc_id: str, knowledge_base_id: str, as_json: bool = False, db=Depends(get_db)):
    record = db.document_uploads.find_one({"_id":doc_id,"knowledge_base_id":knowledge_base_id,"status":"stored"})
    if not record:
        raise HTTPException(404,"Document not found")
    try:
        with closing(s3_client(load_config())) as s3:
            url = s3.generate_presigned_url("get_object", Params={"Bucket":record["bucket"],"Key":record["storage_key"],"ResponseContentType":"application/pdf","ResponseContentDisposition":"inline"}, ExpiresIn=900)
        if as_json:
            from fastapi.responses import JSONResponse
            return JSONResponse({"url":url},headers={"Cache-Control":"no-store"})
        return RedirectResponse(url, headers={"Cache-Control":"no-store"})
    except Exception:
        log.exception("Uploaded PDF link failed")
        raise HTTPException(502,"PDF storage unavailable")
