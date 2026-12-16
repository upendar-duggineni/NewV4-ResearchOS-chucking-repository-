import argparse,json,hashlib
from pathlib import Path
from collections import Counter
def load(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def sha(s): return hashlib.sha256(s.encode("utf-8")).hexdigest()
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data",type=Path,default=Path("data/v4_diagnostics"))
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args(); d=a.data
    rows=load(d/"unified_candidates_v4/chunks.json")
    supporting=load(d/"unified_candidates_v4/supporting.json")
    review=load(d/"raw_source_audit_v4/rendering_review.json")
    target="2eba444043868359414f5fae573be54dbeed75b556f0115a6e49787118b6b1dd"
    path="/article[1]/body[1]/sec[5]/p[1]"
    if len(review)!=1 or review[0]["id"]!=target or review[0]["source"]!="" or review[0]["document"]!="PMC13562571":
        raise ValueError("Unexpected source review")
    manifest=[]; moved=[]
    matches=[r for r in supporting if r["document"]=="PMC13562571" and r["record"].get("original_chunk_id")==target]
    if len(matches)!=1 or matches[0]["record"].get("route")!="resource_candidate" or matches[0]["record"].get("source_paths")!=[path]: raise ValueError("Supporting resource verification failed")
    for r in rows:
        s=r["source_record"]
        if r["document"]=="PMC13562571" and r["kind"]=="scientific_prose" and s.get("original_chunk_id")==target:
            if s["source_paths"]!=[path] or r["text"]!=review[0]["stored"]: raise ValueError("Correction source mismatch")
            moved.append({"original_record":r,"route":"supplementary_resource","normalized_text":r["text"].replace("â€“","–"),"embed_candidate":False})
            continue
        t=r["embedding_text_candidate"]
        if not t.strip(): raise ValueError("Empty input")
        manifest.append({"id":r["id"],"document":r["document"],"kind":r["kind"],"text":t,"input_sha256":sha(t),"model":"gemini-embedding-2","dimensions":768,"experimental_only":True,"production_approved":False})
    counts=Counter(r["kind"] for r in manifest)
    if len(moved)!=0 or len(supporting)!=11 or counts!={"scientific_prose":871,"scientific_table_row":397,"scientific_figure_caption":104}: raise ValueError("Unexpected accounting")
    if len({r["id"] for r in manifest})!=len(manifest): raise ValueError("Duplicate ids")
    words=sum(len(r["text"].split()) for r in manifest)
    chars=sum(len(r["text"]) for r in manifest)
    summary={"documents":len({r["document"] for r in manifest}),"counts":dict(counts),"experimental_candidates":len(manifest),"supporting_records":len(supporting)+len(moved),"records_accounted":len(manifest)+len(supporting)+len(moved),"input_words":words,"input_characters":chars,"input_utf8_bytes":sum(len(r["text"].encode("utf-8")) for r in manifest),"raw_float32_vector_bytes":len(manifest)*768*4,"api_calls":0,"production_approved":0,"status":"offline_manifest_ready","limitations":["Input words and characters are not billed token counts","No provider calls or cache compatibility checks","Experimental eligibility only; semantic approval pending","Original catalog unchanged"]}
    a.output.mkdir(parents=True,exist_ok=False)
    for name,obj in [("manifest",manifest),("supporting",supporting+moved),("summary",summary)]:
        (a.output/(name+".json")).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
