"""Preflight logical/allocated storage guard; not a cluster quota guarantee."""
from bson import BSON
from bson.binary import Binary, BinaryVectorDtype

def check_budget(db,cfg,result,scope,pub):
    mib=1048576
    limit=float(cfg.get("KNOWLEDGE_STORAGE_BUDGET_MIB","400"))
    if not 0<limit<=400:
        raise ValueError("Knowledge storage budget must be between 0 and 400 MiB")
    stats=db.command("dbStats")
    used=max(stats.get("dataSize",0),stats.get("storageSize",0)+stats.get("indexSize",0))
    vector=Binary.from_vector([0.1]*768,BinaryVectorDtype.FLOAT32)
    size=len(BSON.encode(pub))
    for p in result["parents"]:
        size+=len(BSON.encode(dict(p,**scope,_id=p["id"])))
    for i,d in enumerate(result["deferred"]):
        size+=len(BSON.encode(dict(d,**scope,_id=f"{scope['document_id']}:deferred:{i}")))
    for c in result["chunks"]:
        size+=len(BSON.encode(dict(c,**scope,_id=c["id"],embedding=vector,embedding_hash="0"*64,embedding_model=pub["embedding_model"],embedding_dimensions=768,status="ready")))
    projected=used+2*size
    if projected>limit*mib:
        raise ValueError(f"Storage budget preflight rejected: projected {projected/mib:.2f} MiB exceeds {limit:.2f} MiB")
    return {"used_mib":used/mib,"estimated_increment_mib":2*size/mib,"projected_mib":projected/mib}
