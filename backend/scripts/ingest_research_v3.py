"""Explicit opt-in local V3 ingestion pilot; does not modify V2."""
import argparse
import hashlib
import math
import os
from pathlib import Path
from dotenv import load_dotenv
from pymongo import MongoClient
from bson.binary import Binary, BinaryVectorDtype
from google import genai
from google.genai import types
from app.scientific_extraction_v31 import extract_pdf
from app.scientific_structure_v3 import reconstruct, merge_tables
from app.scientific_preparation_v3 import prepare
from app.scientific_tables_v3 import extract_tables
from app.scientific_chunking_v3 import build_chunks, VERSION
from app.chunk_quality_v3 import validate, estimate
from app.ingestion_v3 import _strip_bytes

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--pdf",type=Path,required=True)
    p.add_argument("--write",action="store_true")
    a=p.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1]/".env")
    kb=os.getenv("KNOWLEDGE_BASE_ID","research_kb")
    digest=hashlib.sha256(a.pdf.read_bytes()).hexdigest()
    doc=hashlib.sha256((kb+":"+digest).encode()).hexdigest()
    extracted=extract_pdf(a.pdf)
    try:
        tables,_=extract_tables(a.pdf)
    except Exception:
        tables=[]
    result=build_chunks(prepare(merge_tables(reconstruct(extracted),tables)),doc)
    errors=validate(result)
    if errors or not result["chunks"]:
        raise ValueError(errors or "No extractable evidence")
    print({"document_id":doc,"parents":len(result["parents"]),"chunks":len(result["chunks"]),**estimate(result)})
    if not a.write:
        print("Dry run only; no API calls or database writes. Unverified supplemental tables excluded.")
        return
    model=os.getenv("GEMINI_EMBEDDING_MODEL","gemini-embedding-2")
    dims=768
    if int(os.getenv("EMBEDDING_DIMENSIONS","768"))!=dims:
        raise ValueError("V3 pilot requires 768 dimensions")
    meta=extracted.get("metadata") or {}
    title=meta.get("title") or a.pdf.stem
    scope={"document_id":doc,"knowledge_base_id":kb}
    with MongoClient(os.environ["MONGO_URI"],serverSelectionTimeoutMS=10000) as client:
        db=client[os.getenv("MONGO_DB","researchos_ingestion")]
        pub={"_id":doc,**scope,"filename":a.pdf.name,"title":title,"authors":meta.get("author"),"file_hash":digest,"pages":len(extracted["pages"]),"chunking_version":VERSION,"embedding_model":model,"embedding_dimensions":dims,"status":"processing","storage_provider":"local_pilot"}
        db.publications_v3.replace_one({"_id":doc},pub,upsert=True)
        ai=None
        try:
            ai=genai.Client(api_key=os.environ["GEMINI_API_KEY"])
            for parent in result["parents"]:
                db.sections_v3.replace_one({"_id":parent["id"]},dict(_strip_bytes(parent),**scope,_id=parent["id"]),upsert=True)
            for i,item in enumerate(result["deferred"]):
                key=f"{doc}:deferred:{i}"
                db.deferred_v3.replace_one({"_id":key},dict(_strip_bytes(item),**scope,_id=key),upsert=True)
            for i,c in enumerate(result["chunks"],1):
                clean_c=_strip_bytes(c)
                prompt=f"{title}\nSection: {clean_c['section']}\n{clean_c['text']}"
                fingerprint=hashlib.sha256(prompt.encode()).hexdigest()
                prev=db.chunks_v3.find_one({"_id":c["id"],"embedding_model":model,"embedding_dimensions":dims,"embedding_hash":fingerprint})
                vector=prev.get("embedding") if prev else None
                if not isinstance(vector,Binary):
                    vector=None
                else:
                    try:
                        decoded=vector.as_vector()
                        if decoded.dtype!=BinaryVectorDtype.FLOAT32 or len(decoded.data)!=dims or not all(math.isfinite(x) for x in decoded.data) or not any(decoded.data):
                            vector=None
                    except Exception:
                        vector=None
                if vector is None:
                    response=ai.models.embed_content(model=model,contents=prompt,config=types.EmbedContentConfig(output_dimensionality=dims))
                    values=list(response.embeddings[0].values)
                    if len(values)!=dims or not all(math.isfinite(x) for x in values) or not any(values):
                        raise ValueError("Invalid embedding")
                    vector=Binary.from_vector(values,BinaryVectorDtype.FLOAT32)
                db.chunks_v3.replace_one({"_id":c["id"]},dict(clean_c,**scope,_id=c["id"],embedding=vector,embedding_hash=fingerprint,embedding_model=model,embedding_dimensions=dims,status="ready"),upsert=True)
                if i%10==0 or i==len(result["chunks"]):
                    print(f"Embedded {i}/{len(result['chunks'])}",flush=True)
            db.publications_v3.update_one({"_id":doc},{"$set":{"status":"ready","chunk_count":len(result["chunks"])}})
        except Exception:
            db.publications_v3.update_one({"_id":doc},{"$set":{"status":"failed"}})
            raise
        finally:
            if ai is not None: ai.close()

if __name__=="__main__":
    main()
