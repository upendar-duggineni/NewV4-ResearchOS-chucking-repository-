import argparse,json,hashlib,struct
from pathlib import Path
from collections import Counter
from bson import BSON
from bson.binary import Binary
def load(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data",type=Path,default=Path("data/v4_diagnostics"))
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    manifest=load(a.data/"embedding_benchmark_v4/manifest.json")
    catalog=load(a.data/"unified_candidates_v4/chunks.json")
    byid={r["id"]:r for r in catalog}
    issues=[]; sizes=[]; counts=Counter()
    # Synthetic nonzero vector, never a production embedding.
    raw=struct.pack("<768f",*([0.125]*768))
    for m in manifest:
        try:
            r=byid[m["id"]]
            if m["text"]!=r["embedding_text_candidate"] or hashlib.sha256(m["text"].encode()).hexdigest()!=m["input_sha256"]: raise ValueError("Input mismatch")
            doc={"_id":m["id"],"publication_id":m["document"],"kind":m["kind"],"schema_version":"v4-experimental-1","text":r["text"],"embedding_text":m["text"],"embedding_input_sha256":m["input_sha256"],"embedding_model":m["model"],"embedding_dimensions":768,"embedding":Binary(bytes([0x27,0])+raw,subtype=9),"source_record":r["source_record"],"production_approved":False,"synthetic_vector":True}
            encoded=BSON.encode(doc); decoded=BSON(encoded).decode()
            if decoded!=doc: raise ValueError("BSON roundtrip mismatch")
            if len(encoded)>=16*1024*1024: raise ValueError("BSON size limit")
            if decoded["embedding"].subtype!=9 or bytes(decoded["embedding"])[2:]!=raw: raise ValueError("Vector roundtrip mismatch")
            sizes.append(len(encoded)); counts[m["kind"]]+=1
        except Exception as e: issues.append({"id":m["id"],"error":str(e)})
    if len(byid)!=len(catalog) or len({m["id"] for m in manifest})!=len(manifest) or set(byid)!={m["id"] for m in manifest}: issues.append({"error":"Catalog accounting mismatch"})
    summary={"records":len(manifest),"bson_roundtrips_passed":len(sizes),"counts":dict(counts),"total_bson_bytes":sum(sizes),"largest_document_bytes":max(sizes,default=0),"vector_payload_bytes_per_record":len(raw),"issues":issues,"database_writes":0,"api_calls":0,"status":"local_storage_contract_passed" if not issues else "review_required","limitations":["Synthetic vectors only","No Atlas vector index compatibility test","No knowledge base or tenant scoping yet","No S3 or database transaction test","BSON size excludes index and database overhead"]}
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(summary,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
    if issues: raise SystemExit(1)
if __name__=="__main__": main()
