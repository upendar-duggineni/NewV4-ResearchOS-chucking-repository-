"""Read-only release audit; no embedding calls or database writes."""
import argparse
import math
import re
import unicodedata
from collections import Counter
from dotenv import dotenv_values
import os
from pymongo import MongoClient
from bson.binary import BinaryVectorDtype

def norm(s):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC",s).lower()).strip()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--filename",required=True)
    args=parser.parse_args()
    cfg={**dotenv_values(),**os.environ}
    with MongoClient(cfg["MONGO_URI"]) as client:
        db=client[cfg["MONGO_DB"]]
        kb=cfg.get("KNOWLEDGE_BASE_ID","research_kb")
        pubs=list(db.publications_v3.find({"filename":args.filename,"knowledge_base_id":kb}))
        if len(pubs)!=1:
            raise SystemExit(f"Expected one publication, found {len(pubs)}")
        pub=pubs[0]
        scope={"document_id":pub["_id"],"knowledge_base_id":kb}
        parents={p["_id"]:p for p in db.sections_v3.find(scope)}
        chunks=list(db.chunks_v3.find(scope))
        upload=db.document_uploads.find_one({"_id":pub["_id"]}) or {}
        print("Publication:",pub["filename"],pub.get("chunking_version"),pub.get("status"))
        print("Upload:",upload.get("processing_status"),upload.get("embedded_chunks"),"/",upload.get("total_chunks"))
        print("Parents:",len(parents),"Chunks:",len(chunks),"Types:",dict(Counter(c["kind"] for c in chunks)))
        errors=[]
        if pub.get("status")!="ready" or pub.get("chunk_count")!=len(chunks) or not chunks:
            errors.append("Publication status/count mismatch")
        if upload and (upload.get("processing_status")!="ready" or upload.get("embedded_chunks")!=len(chunks)):
            errors.append("Upload status/count mismatch")
        for c in chunks:
            p=parents.get(c["parent_id"])
            if not p or p["text"][c["start"]:c["end"]]!=c["text"] or not c.get("sources"):
                errors.append(c["_id"]+": provenance/offset")
            if c.get("version")!=pub.get("chunking_version") or c.get("status")!="ready":
                errors.append(c["_id"]+": version/status")
            try:
                v=c["embedding"].as_vector()
                assert v.dtype==BinaryVectorDtype.FLOAT32 and len(v.data)==768 and all(math.isfinite(x) for x in v.data) and any(v.data)
            except Exception:
                errors.append(c["_id"]+": invalid vector")
        print("Structural errors:",len(errors),errors[:10])
        if "PMC9857213" in args.filename:
            print("Evidence anchor candidates (manual context review required):")
            for label,terms in [
                ("Screening",["22,124","genes"]),
                ("Clinical cohort",["359","72"]),
                ("Apoptosis",["caspase","apoptosis"]),
                ("Hypoxia",["72 h","hypoxia"]),
                ("Negative finding",["not significant","lung"]),
                ("Study limitation",["causal link","in vivo"]),
                ("Figure statistic",["0.01245"]),
                ("Gene correlations",["smad5","smad9","bmpr2"])]:
                hits=[c for c in chunks if all(t in norm(c["text"]) for t in terms)]
                print(label,":",len(hits),"candidates")
                if hits:
                    c=hits[0]
                    print(" pages:",sorted({s["page"] for s in c["sources"]}),"text:",c["text"])
        mib=1048576
        stats=db.command("dbStats")
        print("Database logical MiB:",round(stats.get("dataSize",0)/mib,2))
        print("Database allocated + regular indexes MiB:",round((stats.get("storageSize",0)+stats.get("indexSize",0))/mib,2))
        print("Logical headroom vs 400 MiB:",round(400-stats.get("dataSize",0)/mib,2))
        print("Collection storage:")
        for name in sorted(db.list_collection_names()):
            s=db.command("collStats",name)
            print(name,s.get("count"),"records",round(s.get("size",0)/mib,3),"logical MiB")
        try:
            print("Visible database sizes (bytes):",[(d["name"],d.get("sizeOnDisk")) for d in client.list_databases()])
        except Exception as e:
            print("Cluster-wide sizes unavailable:",type(e).__name__)
        print("Search index storage and Atlas quota must be checked separately in Atlas.")
        if errors: raise SystemExit(1)

if __name__=="__main__":
    main()
