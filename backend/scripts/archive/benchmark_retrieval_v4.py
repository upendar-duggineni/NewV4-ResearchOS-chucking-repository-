"""Single-paper retrieval benchmark. No database writes."""
import argparse, json, os, re, math, hashlib, time
from pathlib import Path
from collections import Counter
import numpy as np

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pilot",type=Path,required=True)
    p.add_argument("--prepare-only",action="store_true")
    a=p.parse_args()
    def read(p): return json.loads(p.read_text(encoding="utf-8-sig"))
    out=a.pilot/"retrieval_benchmark"; out.mkdir(exist_ok=True)
    def save(name,obj): (out/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf-8")
    chunks=read(a.pilot/"scientific_chunks"/"chunks.json")
    texts=[" > ".join(c["section_path"])+"\n"+c["text"] for c in chunks]
    ids=[c["id"] for c in chunks]
    save("chunk_catalog.json",[{"id":c["id"],"type":c["type"],"section":c["section_path"],"text":c["text"],"source_paths":c["source_paths"]} for c in chunks])
    gold=out/"questions.json"
    if not gold.exists():
        qs=[]
        for path,questions in [
            ("/article[1]/body[1]/sec[2]/sec[2]/p[1]",["What was the genomic inflation factor for heart failure?","How much of disease liability was explained by common SNPs in ni-HFrEF?","How did heart failure odds differ between the highest and lowest polygenic score deciles?","What fraction of cases was identified at a five percent false positive rate?"]),
            ("/article[1]/body[1]/sec[3]/p[3]",["Which candidate gene was linked to alcohol metabolism?","What noncardiac tissues were implicated in HFpEF?","Did the authors find evidence for a causal effect of CAD on nonischemic heart failure?"]),
            ("/article[1]/body[1]/sec[4]/sec[1]/p[1]",["How was informed consent obtained?","Were participating studies approved by local ethics committees?"])]:
            relevant=[c["id"] for c in chunks if path in c["source_paths"]]
            if not relevant: raise ValueError("Expected evidence missing: "+path)
            for q in questions: qs.append({"question":q,"relevant_ids":relevant})
        save("questions.json",qs)
    if a.prepare_only:
        print(json.dumps({"chunks":len(chunks),"questions":len(read(gold)),"output":str(out)},indent=2)); return
    from dotenv import load_dotenv
    load_dotenv()
    from google import genai
    from google.genai import types
    key=os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not key: raise RuntimeError("Set GEMINI_API_KEY or GOOGLE_API_KEY locally")
    client=genai.Client(api_key=key)
    model="gemini-embedding-2"
    def embed(text):
        r=client.models.embed_content(model=model,contents=text,config=types.EmbedContentConfig(output_dimensionality=768))
        v=np.asarray(r.embeddings[0].values,dtype=np.float32)
        if v.shape!=(768,) or not np.isfinite(v).all() or np.linalg.norm(v)==0: raise ValueError("Invalid vector")
        return v/np.linalg.norm(v)
    fingerprint=hashlib.sha256(json.dumps([model,768,ids,texts],ensure_ascii=False).encode()).hexdigest()
    cache=out/"vectors.npz"
    vectors={}
    if cache.exists():
        with np.load(cache,allow_pickle=False) as f:
            if str(f["fingerprint"])==fingerprint:
                vectors={str(k):v for k,v in zip(f["ids"],f["vectors"])}
    start=time.perf_counter(); generated=0
    for cid,t in zip(ids,texts):
        if cid not in vectors:
            vectors[cid]=embed("task: search result | title: "+t)
            generated+=1
            tmp=out/"vectors.tmp.npz"
            np.savez_compressed(tmp,fingerprint=fingerprint,ids=list(vectors),vectors=np.stack(list(vectors.values())))
            tmp.replace(cache)
    embedding_seconds=time.perf_counter()-start
    matrix=np.stack([vectors[i] for i in ids])
    def tok(t): return re.findall(r"\w+",t.casefold())
    docs=[Counter(tok(t)) for t in texts]; lengths=[sum(d.values()) for d in docs]; avg=sum(lengths)/len(docs)
    df=Counter(w for d in docs for w in d)
    def bm(q):
        return [sum(math.log(1+(len(docs)-df[w]+.5)/(df[w]+.5))*d[w]*2.5/(d[w]+1.5*(.25+.75*l/avg)) for w in set(tok(q)) if d[w]) for d,l in zip(docs,lengths)]
    questions=read(gold); results=[]
    for q in questions:
        rel=set(q["relevant_ids"])
        if not rel or not rel<=set(ids): raise ValueError("Invalid relevance labels")
        start=time.perf_counter()
        v=embed("task: search query | query: "+q["question"])
        vs=matrix@v
        vector_ms=(time.perf_counter()-start)*1000
        start=time.perf_counter(); bs=bm(q["question"]); bm_ms=(time.perf_counter()-start)*1000
        vr=sorted(range(len(ids)),key=lambda i:-vs[i])
        br=sorted((i for i in range(len(ids)) if bs[i]>0),key=lambda i:-bs[i])
        start=time.perf_counter()
        scores=Counter()
        for ranking in (vr[:30],br[:30]):
            for rank,i in enumerate(ranking,1): scores[i]+=1/(60+rank)
        hr=sorted(scores,key=lambda i:-scores[i])
        hybrid_ms=vector_ms+bm_ms+(time.perf_counter()-start)*1000
        row={"question":q["question"],"relevant_ids":list(rel),"methods":{}}
        for name,r,ms in (("vector",vr,vector_ms),("bm25",br,bm_ms),("hybrid",hr,hybrid_ms)):
            ranked=[ids[i] for i in r]
            row["methods"][name]={"recall_at_1":len(rel.intersection(ranked[:1]))/len(rel),"recall_at_5":len(rel.intersection(ranked[:5]))/len(rel),"recall_at_10":len(rel.intersection(ranked[:10]))/len(rel),"rr":next((1/j for j,c in enumerate(ranked,1) if c in rel),0),"latency_ms":ms,"top10":[{"id":ids[i],"section":chunks[i]["section_path"],"text":chunks[i]["text"]} for i in r[:10]]}
        results.append(row)
    metrics={name:{k:sum(r["methods"][name][k] for r in results)/len(results) for k in ("recall_at_1","recall_at_5","recall_at_10","rr","latency_ms")} for name in ("vector","bm25","hybrid")}
    summary={"chunks":len(chunks),"vectors":len(vectors),"new_vectors":generated,"embedding_seconds":embedding_seconds,"model":model,"dimensions":768,"questions":len(results),"metrics":metrics,"limitations":["Seed labels cover only three known prose records; not corpus-wide ground truth","Query latency includes embedding API for vector and hybrid","No answer generation, abstention, visual or table evaluation","Cloud embedding API receives chunk text and queries"]}
    save("results.json",results); save("summary.json",summary); print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
