"""Lossless paragraph grouping and atomic caption chunks; offline pilot."""
import argparse
import hashlib
import json
from pathlib import Path
from collections import Counter

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pilot",type=Path,required=True)
    a=p.parse_args()
    def read(path): return json.loads(path.read_text(encoding="utf-8-sig"))
    records=read(a.pilot/"scientific_fidelity"/"normalized_evidence.json")
    digest=read(a.pilot/"scientific_fidelity"/"summary.json")["xml_sha256"]
    align={r["xml_path"]:r for r in read(a.pilot/"pdf_alignment_r2"/"alignment_candidates.json")}
    visual={r["xml_path"]:r for r in read(a.pilot/"visual_evidence"/"manifest.json")}
    prose=[r for r in records if r["route"]=="scientific_prose_candidate"]
    objects=[r for r in records if r["route"]=="scientific_object_candidate" and r["type"]=="fig"]
    parents=[]; chunks=[]
    def make(rs,kind,parent=None):
        paths=[r["xml_path"] for r in rs]
        texts=[r["normalized_text"] for r in rs]
        if any(not t.strip() for t in texts): raise ValueError("Empty scientific evidence")
        text="\n\n".join(texts)
        key=hashlib.sha256(json.dumps([digest,kind,paths],ensure_ascii=False).encode()).hexdigest()
        return {"id":key,"version":"v4-pilot-1","type":kind,"parent_id":parent,"section_path":rs[0].get("section_path",[]),"text":text,"word_count":len(text.split()),"source_xml_sha256":digest,"source_paths":paths,"source_texts":texts,"page_candidates":sorted({p for path in paths for p in align[path]["candidate_pages"]}),"verified_page_provenance":False,"relationships":[x for r in rs for x in r.get("relationships",[])],"visual_assets":[x for path in paths for x in visual.get(path,{}).get("assets",[])],"text_sha256":hashlib.sha256(text.encode()).hexdigest(),"embed_candidate":kind!="parent"}
    def groups(rs,cap):
        current=[]; count=0
        for r in rs:
            n=len(r["normalized_text"].split())
            if current and (current[-1].get("section_path")!=r.get("section_path") or count+n>cap):
                yield current; current=[]; count=0
            current.append(r); count+=n
        if current: yield current
    for group in groups(prose,900):
        parent=make(group,"parent"); parents.append(parent)
        for child in groups(group,260):
            chunks.append(make(child,"scientific_prose",parent["id"]))
    for r in objects:
        chunks.append(make([r],"figure_caption" if r["type"]=="fig" else "scientific_object"))
    expected={r["xml_path"]:r["normalized_text"] for r in prose+objects}
    actual=Counter(path for c in chunks for path in c["source_paths"])
    issues=[]
    if set(actual)!=set(expected) or any(n!=1 for n in actual.values()): issues.append("source coverage mismatch")
    for c in chunks:
        if c["source_texts"]!=[expected[path] for path in c["source_paths"]] or c["text"]!="\n\n".join(c["source_texts"]): issues.append("text preservation mismatch")
    if len({c["id"] for c in chunks+parents})!=len(chunks+parents): issues.append("duplicate ids")
    summary={"scientific_records":len(expected),"covered_records":len(actual),"parents":len(parents),"embedding_candidates":len(chunks),"chunk_types":dict(Counter(c["type"] for c in chunks)),"prose_over_260_words":sum(c["type"]=="scientific_prose" and c["word_count"]>260 for c in chunks),"prose_under_40_words":sum(c["type"]=="scientific_prose" and c["word_count"]<40 for c in chunks),"duplicate_text_occurrences":len(chunks)-len({c["text_sha256"] for c in chunks}),"issues":issues,"status":"structural_checks_passed" if not issues else "review_required","limitations":["Whole paragraphs preserved even when over target size","No sentence splitting or micro chunks yet","Figure captions only; visual interpretation pending","Page candidates not verified","No embeddings or database writes"]}
    out=a.pilot/"scientific_chunks"; out.mkdir(parents=True,exist_ok=True)
    for name,data in (("parents",parents),("chunks",chunks),("summary",summary)):
        (out/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
