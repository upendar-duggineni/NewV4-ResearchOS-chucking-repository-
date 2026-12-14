"""Experimental three-paper ingestion: exhaustive scoring, variable-degree candidate discovery.
Scientific verification is a separate gate; candidates are never approved relationships.
"""
import argparse, hashlib, json, getpass, re
from pathlib import Path
from collections import Counter
from urllib.parse import quote_plus
import numpy as np
from pymongo import MongoClient, ReplaceOne
from bson.binary import Binary

KB="research_kb_v4"
MODEL="gemini-embedding-2"
HOST="researchos-v4-final.uqtailx.mongodb.net"
VERSION="v4-asrd-candidate-1"

def sha(s): return hashlib.sha256(s.encode()).hexdigest()
def load(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def vector(x):
    if isinstance(x,(bytes,Binary)):
        if getattr(x,"subtype",None)!=9 or bytes(x)[:2]!=bytes([0x27,0]): raise ValueError("Unexpected BSON vector")
        x=np.frombuffer(bytes(x)[2:],dtype="<f4")
    x=np.asarray(x,dtype="<f4")
    if x.shape!=(768,) or not np.isfinite(x).all() or np.linalg.norm(x)==0: raise ValueError("Invalid vector")
    return x
def terms(t):
    # Lexical signals, not validated biomedical entity recognition.
    return set(re.findall(r"\b(?:[A-Z][A-Z0-9-]{2,}|[A-Za-z]+[0-9][A-Za-z0-9-]*)\b",t))
def discover(new,old,threshold):
    if not old: return []
    matrix=np.stack([vector(r["embedding"]) for r in old])
    matrix=matrix/np.linalg.norm(matrix,axis=1,keepdims=True)
    lex=[terms(r["text"]) for r in old]
    out=[]
    for a in new:
        v=vector(a["embedding"]); scores=matrix@(v/np.linalg.norm(v))
        at=terms(a["text"])
        for i,b in enumerate(old):
            if a["publication_id"]==b["publication_id"]: continue
            shared=sorted(at & lex[i])
            if scores[i]<threshold and not shared: continue
            x,y=sorted([a,b],key=lambda r:r["_id"])
            rid=sha(json.dumps([KB,x["_id"],y["_id"],VERSION]))
            out.append({"_id":rid,"knowledge_base_id":KB,"source_chunk_id":x["chunk_id"],"target_chunk_id":y["chunk_id"],"source_record_id":x["_id"],"target_record_id":y["_id"],"source_publication_id":x["publication_id"],"target_publication_id":y["publication_id"],"source_input_sha256":x["embedding_input_sha256"],"target_input_sha256":y["embedding_input_sha256"],"similarity_score":float(scores[i]),"shared_lexical_signals":shared,"relationship_scope":"cross_document","relationship_type":"unclassified","verification_status":"pending_scientific_review","production_approved":False,"relationship_version":VERSION})
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--prepared",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--threshold",type=float,required=True,help="Experimental raw cosine threshold, not Atlas normalized score")
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    if not -1<=a.threshold<=1: raise ValueError("Invalid threshold")
    rows=load(a.prepared/"chunks.json")
    with np.load(a.prepared/"vectors.npz",allow_pickle=False) as z:
        ids=z["ids"].tolist(); vs=z["vectors"]
    if ids!=[r["chunk_id"] for r in rows] or len(set(ids))!=len(ids) or vs.shape!=(len(rows),768): raise ValueError("Manifest/vector mismatch")
    groups={}
    for r,v in zip(rows,vs):
        if r["publication_id"] not in {"PMC11985341","PMC8509789"}: raise ValueError("Unexpected publication")
        if sha(r["embedding_text"])!=r["embedding_input_sha256"]: raise ValueError("Hash mismatch")
        r=dict(r); r.update(_id=sha(KB+":"+r["chunk_id"]),knowledge_base_id=KB,embedding=Binary(bytes([0x27,0])+vector(v).tobytes(),subtype=9),embedding_model=MODEL,embedding_dimensions=768,schema_version="v4-experimental-1",production_approved=False)
        groups.setdefault(r["publication_id"],[]).append(r)
    if len(groups)!=2: raise ValueError("Expected two additional papers")
    password=getpass.getpass("MongoDB password: ")
    client=MongoClient("mongodb+srv://researchos_v4_user:"+quote_plus(password)+"@"+HOST+"/?retryWrites=true&w=majority",serverSelectionTimeoutMS=15000)
    db=client.researchos; client.admin.command("ping")
    scope={"knowledge_base_id":KB}
    old=list(db.chunks_v4.find(scope))
    if sum(r["publication_id"]=="PMC13332116" for r in old)!=170: raise ValueError("Expected 170 baseline chunks")
    if any(r["publication_id"] not in {"PMC13332116",*groups} for r in old): raise ValueError("Unexpected publication in pilot scope")
    for r in old:
        if r["embedding_model"]!=MODEL or r["embedding_dimensions"]!=768: raise ValueError("Existing vector model mismatch")
        vector(r["embedding"])
    a.output.mkdir(parents=True,exist_ok=True)
    if a.apply:
        if input("Type INGEST to insert experimental chunks and relationship candidates: ")!="INGEST": raise SystemExit("Cancelled")
        db.relationships_v4.create_index([("knowledge_base_id",1),("source_record_id",1)])
        db.relationships_v4.create_index([("knowledge_base_id",1),("target_record_id",1)])
    counts={}
    for pub,new in sorted(groups.items()):
        existing=[r for r in old if r["publication_id"]==pub]
        if existing:
            if {r["_id"]:r["embedding_input_sha256"] for r in existing}!={r["_id"]:r["embedding_input_sha256"] for r in new}: raise ValueError("Existing publication differs; replacement not permitted")
        previous=[r for r in old if r["publication_id"]!=pub]
        pairs=discover(new,previous,a.threshold)
        if a.apply:
            with client.start_session() as session:
                def commit(s):
                    if not existing:
                        db.chunks_v4.insert_many(new,session=s)
                    if pairs:
                        db.relationships_v4.bulk_write([ReplaceOne({"_id":r["_id"],"verification_status":"pending_scientific_review"},r,upsert=True) for r in pairs],session=s)
                session.with_transaction(commit)
        if not existing: old.extend(new)
        (a.output/(pub+"_candidates.json")).write_text(json.dumps(pairs,indent=2,ensure_ascii=False),encoding="utf-8")
        counts[pub]={"chunks":len(new),"candidate_pairs":len(pairs),"previous_chunks_compared":len(previous),"reused_existing_publication":bool(existing)}
    actual=dict(Counter(r["publication_id"] for r in db.chunks_v4.find(scope,{"publication_id":1})))
    expected=dict(Counter(r["publication_id"] for r in old))
    if a.apply and actual!=expected: raise ValueError("Readback count mismatch")
    summary={"publications":counts,"atlas_counts":actual,"planned_counts":expected,"database_writes":"committed" if a.apply else "none","production_approved":0,"verified_relationships":0,"embedding_api_calls":0,"threshold":a.threshold,"limitations":["Exhaustive vector scoring for small pilot only","Lexical signals are not validated entities","Threshold can miss meaningful relationships","Supporting publication records and visual enrichment not included","Run serially; concurrent ingestion not supported"]}
    (a.output/"summary.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
    client.close()
if __name__=="__main__": main()
