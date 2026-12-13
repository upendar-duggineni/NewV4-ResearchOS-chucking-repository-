import argparse,json,hashlib
from dotenv import dotenv_values
from pathlib import Path
import numpy as np
from bson import BSON
from bson.binary import Binary
from pymongo import MongoClient,ReplaceOne

def load(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--paper",default="PMC13332116")
    p.add_argument("--data",type=Path,default=Path("data/v4_diagnostics"))
    p.add_argument("--write",action="store_true")
    a=p.parse_args()
    cfg=dotenv_values(Path(__file__).resolve().parents[1]/".env")
    dbname=cfg.get("MONGO_DB") or cfg.get("MONGODB_DATABASE")
    kb=cfg.get("KNOWLEDGE_BASE_ID")
    collection=cfg.get("MONGODB_CHUNKS_COLLECTION")
    if (dbname,kb,collection)!=("researchos","research_kb_v4","chunks_v4"): raise ValueError("Unexpected database configuration")
    manifest_path=a.data/"embedding_benchmark_v4/manifest.json"
    manifest=load(manifest_path)
    catalog={r["id"]:r for r in load(a.data/"unified_candidates_v4/chunks.json")}
    folder=a.data/"corpus_embeddings_v4"
    summary=load(folder/"summary.json")
    if hashlib.sha256(manifest_path.read_bytes()).hexdigest()!=summary["manifest_sha256"]: raise ValueError("Manifest digest mismatch")
    with np.load(folder/"vectors.npz",allow_pickle=False) as z:
        ids=z["ids"].astype(str).tolist()
        matrix=z["vectors"]
    if len(set(ids))!=len(ids) or set(ids)!={r["id"] for r in manifest} or matrix.shape!=(len(ids),768) or not np.isfinite(matrix).all() or np.any(np.linalg.norm(matrix,axis=1)==0): raise ValueError("Vector integrity failed")
    vectors=dict(zip(ids,matrix))
    docs=[]
    for m in manifest:
        if m["document"].split(".")[0]!=a.paper: continue
        r=catalog[m["id"]]
        if r["embedding_text_candidate"]!=m["text"] or hashlib.sha256(m["text"].encode()).hexdigest()!=m["input_sha256"]: raise ValueError("Input mismatch")
        docs.append({"_id":hashlib.sha256((kb+":"+m["id"]).encode()).hexdigest(),"chunk_id":m["id"],"knowledge_base_id":kb,"publication_id":m["document"],"kind":m["kind"],"text":r["text"],"embedding_text":m["text"],"embedding":Binary(bytes([0x27,0])+vectors[m["id"]].astype("<f4").tobytes(),subtype=9),"embedding_dimensions":768,"embedding_model":m["model"],"embedding_input_sha256":m["input_sha256"],"schema_version":"v4-experimental-1","source_record":r["source_record"],"production_approved":False})
    if not docs: raise ValueError("No matching paper; available: "+str(sorted({r["document"] for r in manifest})))
    result={"paper":a.paper,"records":len(docs),"kinds":{k:sum(d["kind"]==k for d in docs) for k in sorted({d["kind"] for d in docs})},"bson_bytes":sum(len(BSON.encode(d)) for d in docs),"database":dbname,"collection":collection,"knowledge_base_id":kb,"embedding_api_calls":0,"mode":"preview"}
    if a.write:
        uri=cfg.get("MONGODB_URI") or cfg.get("MONGO_URI") or cfg.get("MONGO_URL")
        if not uri or "@researchos-v4-final.uqtailx.mongodb.net/" not in uri: raise ValueError("Expected final cluster URI in .env")
        with MongoClient(uri,serverSelectionTimeoutMS=15000) as client:
            client.admin.command("ping")
            db=client[dbname]
            for name in ("publications_v4","sections_v4","chunks_v4","tables_v4","figures_v4","equations_v4","supplementary_v4","deferred_v4","excluded_v4","ingestion_jobs_v4"):
                if name not in db.list_collection_names(): db.create_collection(name)
            col=db[collection]
            col.create_index([("knowledge_base_id",1),("publication_id",1),("kind",1)],name="kb_publication_kind_v4")
            scope={"knowledge_base_id":"v4_demo_"+a.paper}
            before=col.count_documents(scope)
            res=col.bulk_write([ReplaceOne({"_id":d["_id"],**scope},d,upsert=True) for d in docs],ordered=True)
            stored={d["_id"]:d for d in col.find(scope)}
            if set(stored)!={d["_id"] for d in docs} or any(stored[d["_id"]]!=d for d in docs): raise ValueError("Stored records differ; inspect demo collection")
            result.update(mode="write_verified",before=before,after=len(stored),inserted=res.upserted_count,matched=res.matched_count,modified=res.modified_count)
    print(json.dumps(result,indent=2))
if __name__=="__main__": main()
