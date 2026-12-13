import argparse,json,hashlib
from pathlib import Path
from collections import Counter,defaultdict
import xml.etree.ElementTree as ET
def load(p): return json.loads(p.read_text(encoding="utf-8-sig"))
def tag(e): return e.tag.rsplit("}",1)[-1]
def walk(e,p):
    yield p,e
    c=Counter()
    for x in e:
        k=tag(x); c[k]+=1
        yield from walk(x,f"{p}/{k}[{c[k]}]")
def clean(s): return " ".join(s.split())
def prose(e):
    parts=[e.text or ""]
    for x in e:
        if tag(x) not in {"fig","fig-group","table-wrap","table-wrap-group","table","supplementary-material"}: parts.append(prose(x))
        parts.append(x.tail or "")
    return "".join(parts)
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--data",type=Path,default=Path("data/v4_diagnostics"))
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args(); d=a.data; u=d/"unified_candidates_v4"
    rows=load(u/"chunks.json"); support=load(u/"supporting.json")
    groups=defaultdict(list); issues=[]; review=[]; counts=Counter()
    for r in rows: groups[r["document"]].append((r["kind"],r["source_record"],r["id"]))
    for r in support: groups[r["document"]].append(("supporting",r["record"],r["record"]["id"]))
    for doc,records in groups.items():
        xml=d/"xml_benchmark/raw_xml"/(doc+".xml")
        root=ET.parse(xml).getroot(); nodes=dict(walk(root,f"/{tag(root)}[1]"))
        digest=hashlib.sha256(xml.read_bytes()).hexdigest()
        base=load(d/"prose_corpus_benchmark_v4"/(doc+".evidence.json"))
        spans=defaultdict(list)
        for kind,r,cid in records:
            counts[kind]+=1
            if r.get("source_xml_sha256",digest)!=digest: issues.append([cid,"xml_hash"])
            if kind in ("scientific_prose","supporting"):
                spans[r["original_chunk_id"]].append(r)
            elif kind=="scientific_figure_caption":
                paths=r["source_paths"]
                if len(paths)!=1 or paths[0] not in nodes or tag(nodes[paths[0]])!="fig": issues.append([cid,"figure_path"]); continue
                e=nodes[paths[0]]
                expected=" ".join(v for k in ("label","caption") for x in e if tag(x)==k for v in [clean("".join(x.itertext()))] if v)
                if expected!=r["text"]: issues.append([cid,"caption_text"])
                else: counts["caption_matches"]+=1
            elif kind=="scientific_table_row":
                for f in r["fields"]:
                    for path,value in [(f["cell_id"],f["value"]),*zip(f["header_cell_ids"],f["header_path"])]:
                        if path not in nodes: issues.append([cid,"cell_path",path]); continue
                        raw=clean("".join(nodes[path].itertext()))
                        counts["table_field_checks"]+=1
                        if raw!=clean(value): review.append({"id":cid,"path":path,"reason":"table_rendering_difference","source":raw,"stored":value})
        if set(spans)!={r["id"] for r in base}: issues.append([doc,"prose_coverage"])
        for b in base:
            pieces=sorted(spans.get(b["id"],[]),key=lambda x:x["original_text_span"])
            pos=0
            for r in pieces:
                start,end=r["original_text_span"]
                if start!=pos or r["text"]!=b["text"][start:end] or r["source_paths"]!=b["source_paths"]: issues.append([r["id"],"span"])
                pos=end
            if pos!=len(b["text"]): issues.append([b["id"],"span_end"])
            paths=b["source_paths"]
            if any(x not in nodes for x in paths): issues.append([b["id"],"prose_path"]); continue
            expected=" ".join(clean(prose(nodes[x])) for x in paths)
            counts["prose_baseline_checks"]+=1
            if clean(b["text"])!=expected: review.append({"id":b["id"],"document":doc,"reason":"prose_rendering_difference","paths":paths,"source":expected,"stored":b["text"]})
    summary={"documents":len(groups),"counts":dict(counts),"issues":issues,"rendering_review_records":len(review),"embedding_approved":0,"status":"source_checks_with_review" if not issues else "structural_review_required","limitations":["Checks accepted source paths, not completeness of all raw evidence","Rendering differences require inspection; not necessarily loss","No mathematical or visual semantic certification","No embeddings"]}
    a.output.mkdir(parents=True,exist_ok=False)
    for n,o in [("summary",summary),("rendering_review",review)]: (a.output/(n+".json")).write_text(json.dumps(o,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
