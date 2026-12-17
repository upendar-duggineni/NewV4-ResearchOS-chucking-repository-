import argparse,json,hashlib,sqlite3,time,os,math
from pathlib import Path
import requests
import getpass
import numpy as np
from dotenv import dotenv_values

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--manifest",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    rows=json.loads(a.manifest.read_text(encoding="utf-8-sig"))
    if not rows or len({r["id"] for r in rows})!=len(rows): raise ValueError("Invalid manifest")
    model="gemini-embedding-2"; dim=768
    for r in rows:
        if r["model"]!=model or r["dimensions"]!=dim or hashlib.sha256(r["text"].encode()).hexdigest()!=r["input_sha256"]: raise ValueError("Manifest mismatch")
    a.output.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(a.output/"embedding_cache.sqlite3")
    db.execute("CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vector BLOB NOT NULL)")
    db.commit()
    key=getpass.getpass("Paste complete Gemini API key: ").strip()
    print("Key length:",len(key))
    if len(key)<20 or any(c.isspace() for c in key) or not key.isascii(): raise ValueError("Incomplete or malformed credential")
    session=requests.Session()
    url="https://generativelanguage.googleapis.com/v1beta/models/"+model+":embedContent"
    headers={"x-goog-api-key":key}
    def check(resp):
        print("HTTP",resp.status_code,"Content-Type:",resp.headers.get("Content-Type"))
        if resp.status_code!=200: raise RuntimeError(resp.text[:2000].replace(key,"[REDACTED]"))
    discovery=session.get("https://generativelanguage.googleapis.com/v1beta/models/"+model,headers=headers,timeout=30)
    check(discovery)
    probe=session.post(url,headers=headers,json={"model":"models/"+model,"content":{"parts":[{"text":"Cardiovascular disease"}]},"outputDimensionality":dim},timeout=60)
    check(probe)
    if len(probe.json()["embedding"]["values"])!=dim: raise ValueError("Probe dimension mismatch")
    print("Preflight passed",flush=True)
    start=time.perf_counter(); new=0; reused=0; calls=0; vectors=[]; ids=[]
    def valid(v):
        return v.shape==(dim,) and np.isfinite(v).all() and np.linalg.norm(v.astype(np.float64))>0
    try:
        for i,r in enumerate(rows,1):
            # Explicit retrieval document representation; cache keyed by exact request.
            prompt="task: search result | title: "+r["document"]+" | text: "+r["text"]
            payload={"model":"models/"+model,"content":{"parts":[{"text":prompt}]},"outputDimensionality":dim}
            cachekey=hashlib.sha256(json.dumps([url,payload],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
            hit=db.execute("SELECT vector FROM vectors WHERE key=?",(cachekey,)).fetchone()
            if hit:
                v=np.frombuffer(hit[0],dtype="<f4").copy()
                if not valid(v): raise ValueError("Invalid cached vector")
                reused+=1
            else:
                if not key: raise RuntimeError("GEMINI_API_KEY missing in environment or backend .env")
                for attempt in range(6):
                    calls+=1
                    try:
                        resp=session.post(url,headers={"x-goog-api-key":key},json=payload,timeout=(10,90))
                    except (requests.Timeout,requests.ConnectionError):
                        if attempt==5: raise
                        time.sleep(min(60,2**attempt)); continue
                    if resp.status_code==200: break
                    if resp.status_code not in (429,500,502,503,504) or attempt==5:
                        raise RuntimeError("Embedding HTTP "+str(resp.status_code)+"; "+resp.text[:2000].replace(key,"[REDACTED]")+"; cached progress preserved")
                    delay=resp.headers.get("Retry-After","")
                    time.sleep(min(120,max(2**attempt,int(delay) if delay.isdigit() else 0)))
                v=np.asarray(resp.json()["embedding"]["values"],dtype="<f4")
                if not valid(v): raise ValueError("Invalid provider vector")
                db.execute("INSERT INTO vectors VALUES (?,?)",(cachekey,v.tobytes())); db.commit()
                new+=1
            vectors.append(v); ids.append(r["id"])
            if i%25==0 or i==len(rows): print(f"{i}/{len(rows)} new={new} reused={reused}",flush=True)
        matrix=np.stack(vectors)
        with (a.output/"vectors.tmp").open("wb") as f: np.savez_compressed(f,vectors=matrix,ids=np.asarray(ids))
        (a.output/"vectors.tmp").replace(a.output/"vectors.npz")
        summary={"records":len(rows),"model":model,"dimensions":dim,"new_embeddings":new,"reused_embeddings":reused,"api_attempts":calls,"preflight_http_requests":2,"raw_vector_bytes":matrix.nbytes,"seconds":time.perf_counter()-start,"manifest_sha256":hashlib.sha256(a.manifest.read_bytes()).hexdigest(),"prompt_version":"search-result-document-id-v1","status":"experimental_vectors_ready","production_approved":0}
        (a.output/"summary.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
        print(json.dumps(summary,indent=2))
    finally:
        db.close(); session.close()
if __name__=="__main__": main()
