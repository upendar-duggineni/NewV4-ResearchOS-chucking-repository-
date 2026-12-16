"""Conservative corpus prose baseline: preserve paragraphs, group within sections."""
import argparse,json,hashlib
from pathlib import Path
from collections import Counter
def dump(p,o): p.write_text(json.dumps(o,ensure_ascii=False,indent=2),encoding="utf-8")
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    files=sorted(a.input.glob("*.evidence.json"))
    if not files: p.error("No evidence files")
    a.output.mkdir(parents=True,exist_ok=False)
    reports=[]; errors=[]
    for f in files:
        try:
            obj=json.loads(f.read_text(encoding="utf-8-sig"))
            # Fail closed on unfamiliar schemas rather than silently dropping evidence.
            if not isinstance(obj,dict): raise ValueError("Expected evidence document object")
            records=next((obj[k] for k in ("evidence","accepted","accepted_evidence","records") if isinstance(obj.get(k),list)),None)
            if records is None: raise ValueError("Unrecognized evidence schema: "+str(list(obj)))
            prose=[]
            for r in records:
                kind=r.get("kind",r.get("type",r.get("evidence_type")))
                if kind not in ("paragraph","p","prose"): continue
                text=r.get("text")
                path=r.get("xml_path",r.get("path",r.get("source_path")))
                section=r.get("section_path")
                if not isinstance(text,str) or not text.strip() or not isinstance(path,str) or section is None: raise ValueError("Missing prose provenance fields")
                prose.append({"path":path,"text":text,"section":section})
            if not prose: raise ValueError("No recognized prose records")
            chunks=[]; group=[]
            def flush():
                if not group: return
                text="\n\n".join(r["text"] for r in group)
                paths=[r["path"] for r in group]
                chunks.append({"id":hashlib.sha256(json.dumps([f.name,paths,text],ensure_ascii=False).encode()).hexdigest(),"source_paths":paths,"section_path":group[0]["section"],"text":text,"word_count":len(text.split()),"quality_status":"candidate_only"})
                group.clear()
            for r in prose:
                if group and (group[0]["section"]!=r["section"] or sum(len(x["text"].split()) for x in group)+len(r["text"].split())>260): flush()
                group.append(r)
            flush()
            expected=[r["path"] for r in prose]; actual=[x for c in chunks for x in c["source_paths"]]
            issues=[]
            if expected!=actual or len(set(expected))!=len(expected): issues.append("source_path_coverage")
            lookup={r["path"]:r["text"] for r in prose}
            if any(c["text"]!="\n\n".join(lookup[x] for x in c["source_paths"]) for c in chunks): issues.append("text_preservation")
            dump(a.output/f.name,chunks)
            reports.append({"document":f.name,"paragraphs":len(prose),"chunks":len(chunks),"oversize":sum(c["word_count"]>260 for c in chunks),"short":sum(c["word_count"]<40 for c in chunks),"exact_duplicate_occurrences":sum(n-1 for n in Counter(c["text"] for c in chunks).values()),"issues":issues})
        except Exception as exc: errors.append({"document":f.name,"error":str(exc)})
    summary={"input_documents":len(files),"processed_documents":len(reports),**{k:sum(r[k] for r in reports) for k in ("paragraphs","chunks","oversize","short","exact_duplicate_occurrences")},"documents_with_issues":sum(bool(r["issues"]) for r in reports),"errors":errors,"documents":reports,"status":"conservative_prose_baseline","limitations":["Whole paragraphs retained, no adaptive semantic splitting","Coverage relative to input records, not raw XML","No equation normalization or semantic validation"]}
    dump(a.output/"summary.json",summary); print(json.dumps({k:v for k,v in summary.items() if k!="documents"},indent=2))
if __name__=="__main__": main()
