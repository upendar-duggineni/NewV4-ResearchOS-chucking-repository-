"""Attach source-backed abbreviation and evidence definitions without rewriting rows."""
import argparse
import json
import re
from pathlib import Path

def definitions(context):
    result=[]
    for item in context["context"]:
        if item["tag"]!="table-wrap-foot":
            continue
        text=item["text"]
        for m in re.finditer(r"(?<!\w)Level ([A-D]),\s*(.*?)(?=;\s*Level [A-D],|\.\s+[A-Z][A-Z0-9/]+,|$)",text):
            result.append({"kind":"evidence_level","key":m[1],"definition":m[2].strip(),"source_path":item["path"],"source_span":[m.start(),m.end()]})
        for m in re.finditer(r"(?:^|[.;]\s+)([A-Za-z][A-Za-z0-9/κ-]{1,24}),\s*([^;]+?)(?=;|$)",text):
            key=m[1]
            if not any(c.isupper() for c in key) or key=="Note":
                continue
            result.append({"kind":"abbreviation","key":key,"definition":m[2].strip().rstrip("."),"source_path":item["path"],"source_span":[m.start(1),m.end(2)]})
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    def load(name):
        return json.loads((a.input/(name+".json")).read_text(encoding="utf-8-sig"))
    rows=load("row_evidence_candidates")
    contexts=load("table_contexts")
    registry={c["context_id"]:definitions(c) for c in contexts}
    enriched=[]; issues=[]; review=[]
    for row in rows:
        if row["context_id"] not in registry:
            issues.append({"id":row["id"],"reason":"missing context"})
            continue
        defs=registry[row["context_id"]]
        levels=set()
        for f in row["fields"]:
            if any("evidence" in h.lower() for h in f["header_path"]):
                for m in re.finditer(r"\bLevels?\s+([A-D](?:\s*/\s*[A-D])*)\b",f["value"]):
                    levels.update(re.findall("[A-D]",m[1]))
        values="\n".join(f["value"] for f in row["fields"])
        matched=[d for d in defs if (d["kind"]=="evidence_level" and d["key"] in levels) or (d["kind"]=="abbreviation" and re.search(r"(?<!\w)"+re.escape(d["key"])+r"(?!\w)",values))]
        missing=levels-{d["key"] for d in matched if d["kind"]=="evidence_level"}
        if missing:
            review.append({"id":row["id"],"missing_level_definitions":sorted(missing)})
        enriched.append(dict(row,context_definitions=matched,explicit_evidence_levels=sorted(levels),context_status="pending_semantic_review",footnote_scope="shared_table_context_not_cell_verified"))
    if len(enriched)!=len(rows) or len({r["id"] for r in enriched})!=len(rows):
        issues.append({"reason":"row accounting mismatch"})
    summary={"input_rows":len(rows),"enriched_rows":len(enriched),"contexts":len(contexts),"definition_candidates":sum(map(len,registry.values())),"rows_with_definitions":sum(bool(r["context_definitions"]) for r in enriched),"rows_with_explicit_levels":sum(bool(r["explicit_evidence_levels"]) for r in enriched),"original_fields_preserved":all(all(e[k]==v for k,v in r.items()) for e,r in zip(enriched,rows)) and len(enriched)==len(rows),"review":review,"issues":issues,"status":"review_required" if issues or review else "structural_checks_passed","limitations":["Regex definition candidates require manual review","No inferred evidence levels","Original notation unchanged","Cell-specific footnotes unresolved","No final chunks or embeddings"]}
    a.output.mkdir(parents=True,exist_ok=True)
    for name,data in (("enriched_rows",enriched),("definition_registry",registry),("summary",summary)):
        (a.output/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))

if __name__=="__main__":
    main()
