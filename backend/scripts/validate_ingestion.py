import math
import hashlib
from pathlib import Path
from dotenv import dotenv_values
from pymongo import MongoClient

def main():
    base = Path(__file__).resolve().parents[1]
    cfg = dotenv_values(base / ".env")
    kb = cfg.get("KNOWLEDGE_BASE_ID") or "cardiovascular_kb_001"
    dims = int(cfg.get("EMBEDDING_DIMENSIONS") or 768)
    model = cfg.get("GEMINI_EMBEDDING_MODEL") or "gemini-embedding-2"
    db = MongoClient(cfg["MONGO_URI"], serverSelectionTimeoutMS=10000)[cfg.get("MONGO_DB") or "researchos"]
    expected = {hashlib.sha256((kb+":"+hashlib.sha256(p.read_bytes()).hexdigest()).encode()).hexdigest() for p in (base/"knowledge_base").glob("*.pdf")}
    pubs = list(db.publications.find({"knowledge_base_id":kb}))
    errors = []
    ready = {p["_id"] for p in pubs if p.get("status")=="ready"}
    if not expected or expected != ready:
        errors.append("Local PDF identities do not match ready publications")
    total = 0
    for p in pubs:
        did = p["_id"]
        pages = {x["locator"]:x["text"] for x in db.pages.find({"document_id":did,"knowledge_base_id":kb})}
        parents = {x["_id"]:x for x in db.sections.find({"document_id":did,"knowledge_base_id":kb})}
        count = 0
        for c in db.chunks.find({"document_id":did,"knowledge_base_id":kb}):
            count += 1
            v = c.get("embedding",[])
            parent = parents.get(c.get("parent_section_id"))
            raw = pages.get(str(c.get("page_start")),"")
            a,b = c.get("char_start",-1),c.get("char_end",-1)
            valid = (len(v)==dims and all(isinstance(x,(float,int)) and math.isfinite(x) for x in v) and any(v)
                and c.get("embedding_model")==model and c.get("status")=="ready"
                and c.get("embedding_dimensions")==dims and parent is not None
                and 0<=a<b<=len(raw) and raw[a:b]==c.get("text")
                and parent.get("page_start")==c.get("page_start")
                and parent.get("char_start", -1)<=a<b<=parent.get("char_end",-1)
                and c["text"] in parent["text"])
            if not valid: errors.append("Invalid chunk: "+c["_id"])
        total += count
        if not count or count != p.get("chunk_count") or len(pages)!=p.get("pages"):
            errors.append("Count mismatch: "+did)
        print(p["filename"],p.get("status"),"pages",len(pages),"chunks",count)
    if db.chunks.count_documents({"knowledge_base_id":kb}) != total:
        errors.append("Orphan chunks detected")
    print("Expected unique PDFs:",len(expected),"Ready:",len(ready),"Chunks:",total,"Errors:",len(errors))
    for e in errors[:30]: print(e)
    if errors: raise SystemExit(1)

if __name__=="__main__": main()
