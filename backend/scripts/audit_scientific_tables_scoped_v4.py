"""Audit original JATS table grids against generated row chunks."""
import argparse,json,hashlib,xml.etree.ElementTree as ET
from pathlib import Path
from collections import Counter
from difflib import SequenceMatcher

def tag(e): return e.tag.split("}")[-1]
def txt(e): return "".join(e.itertext()).strip()
def sha(s): return hashlib.sha256(s.encode()).hexdigest()
def index(e,path,out):
    out[path]=e
    counts=Counter()
    for c in e:
        counts[tag(c)]+=1
        index(c,f"{path}/{tag(c)}[{counts[tag(c)]}]",out)

def audit(xml,pilot,table_path=None):
    root=ET.parse(xml).getroot()
    nodes={}; index(root,f"/{tag(root)}[1]",nodes)
    paths={id(e):p for p,e in nodes.items()}
    digest=hashlib.sha256(xml.read_bytes()).hexdigest()
    wrappers=[p for p,e in nodes.items() if tag(e)=="table-wrap"]
    tables={p:e for p,e in nodes.items() if tag(e)=="table"}
    if table_path is not None:
        tables={p:e for p,e in tables.items() if p==table_path}
        wrappers=[p for p in wrappers if table_path.startswith(p+'/')]
    issues=[]; review=[]; expected=set(); actual=set(); expected_rows=set()
    def fail(reason,**kw): issues.append(dict(reason=reason,**kw))
    for p in wrappers:
        if not any(t.startswith(p+"/") for t in tables):
            fail("unsupported_table_wrapper",path=p)
    if not tables:
        return dict(source_wrappers=len(wrappers),source_tables=0,chunks=0,source_data_cells=0,covered_data_cells=0,issues=issues,review=review,status="review_required" if issues else "no_tables")
    def load(name): return json.loads((pilot/"scientific_table_chunks"/(name+".json")).read_text(encoding="utf-8-sig"))
    chunks=load("chunks"); parents=load("parents")
    byrow={}
    for c in chunks:
        k=(c["table_path"],c["row"])
        if k in byrow: fail("duplicate_row",row=k)
        byrow[k]=c
        if c["source_xml_sha256"]!=digest: fail("source_hash",id=c["id"])
        if sha(c["text"])!=c["text_sha256"] or sha(c["embedding_text"])!=c["embedding_text_sha256"]: fail("text_hash",id=c["id"])
        if c["embedding_text"]!=c["text"] and not c["embedding_text"].startswith(c["text"]+"\n\n"): fail("embedding_original_prefix",id=c["id"])
        for d in c["context_definitions"]:
            e=nodes.get(d["source_path"])
            s,end=d["source_span"]
            if e is None or not (0<=s<end<=len(txt(e))) or d["definition"] not in txt(e)[s:end]: fail("definition_source",id=c["id"],key=d["key"])
    for p,t in tables.items():
        rows=[]
        for e in t:
            if tag(e)=="tr": rows.append((e,"direct"))
            elif tag(e) in ("thead","tbody","tfoot"):
                rows.extend((r,tag(e)) for r in e if tag(r)=="tr")
        if not rows:
            fail("unsupported_empty_grid",path=p); continue
        grid={}; headers=[i for i,(_,g) in enumerate(rows) if g=="thead"]
        if not headers and list(rows[0][0]) and all(tag(c)=="th" for c in rows[0][0]): headers=[0]
        if not headers: fail("no_header",path=p); continue
        for i,(r,g) in enumerate(rows):
            j=0
            for cell in r:
                if tag(cell) not in ("td","th"): continue
                while (i,j) in grid: j+=1
                cp=paths[id(cell)]
                try: rs=int(cell.get("rowspan","1")); cs=int(cell.get("colspan","1"))
                except ValueError: fail("invalid_span",path=cp); continue
                if rs<1 or cs<1 or i+rs>len(rows) or cs>256:
                    fail("unsupported_span",path=cp); continue
                for y in range(i,i+rs):
                    for x in range(j,j+cs):
                        if (y,x) in grid: fail("overlap",path=cp)
                        grid[y,x]=cp
                if i not in headers: expected.add(cp)
                if any(tag(n) in ("sub","sup","inline-formula","disp-formula") for n in cell.iter()):
                    review.append({"reason":"inline_notation_requires_review","path":cp})
                j+=cs
        width=max((j for i,j in grid),default=-1)+1
        for i in range(len(rows)):
            if i in headers: continue
            expected_rows.add((p,i))
            c=byrow.get((p,i))
            if c is None: fail("missing_row",path=p,row=i); continue
            fields=c["fields"]
            if len(fields)!=width: fail("field_count",id=c["id"])
            for j,f in enumerate(fields):
                cp=grid.get((i,j))
                hp=list(dict.fromkeys(grid.get((h,j)) for h in headers))
                if cp is None or None in hp:
                    fail("grid_gap",path=p,row=i,column=j); continue
                actual.add(f["cell_id"])
                if f["cell_id"]!=cp or f["value"]!=txt(nodes[cp]): fail("cell_identity_or_text",id=c["id"],column=j)
                if f["header_cell_ids"]!=hp or f["header_path"]!=[txt(nodes[h]) for h in hp]: fail("header_association",id=c["id"],column=j)
                refs=[dict(e.attrib) for e in nodes[cp].iter() if tag(e)=="xref"]
                if f["xrefs"]!=refs: fail("citation_attributes",id=c["id"],column=j)
            wrap=next((nodes[w] for w in sorted(wrappers,key=len,reverse=True) if p.startswith(w+"/")),None)
            label=" | ".join(txt(e) for e in wrap if tag(e) in ("label","caption")) if wrap is not None else ""
            body="\n".join(" > ".join(f["header_path"])+": "+f["value"] for f in fields)
            if c["text"]!=label+"\n"+body: fail("serialized_row_text",id=c["id"])
    if expected_rows!=set(byrow): fail("row_coverage")
    if expected!=actual: fail("cell_coverage",missing=sorted(expected-actual),extra=sorted(actual-expected))
    ids=Counter(c["id"] for c in chunks)
    if any(n!=1 for n in ids.values()): fail("duplicate_ids")
    if Counter(x for p in parents for x in p["child_ids"])!=ids: fail("parent_child_coverage")
    pm={p["id"]:p for p in parents}
    for c in chunks:
        p=pm.get(c["parent_id"])
        if not p or c["id"] not in p["child_ids"] or p["table_path"]!=c["table_path"]: fail("parent_membership",id=c["id"])
    duplicates=[]
    for i,c in enumerate(chunks):
        for d in chunks[i+1:]:
            a=" ".join(f["value"] for f in c["fields"]); b=" ".join(f["value"] for f in d["fields"])
            if min(len(a),len(b))>=.85*max(len(a),len(b)) and SequenceMatcher(None,a,b,autojunk=False).ratio()>=.9:
                duplicates.append([c["id"],d["id"]])
    return dict(source_wrappers=len(wrappers),source_tables=len(tables),chunks=len(chunks),source_data_cells=len(expected),covered_data_cells=len(expected&actual),issues=issues,review=review,near_duplicate_pairs=duplicates,status="review_required" if issues else "structural_checks_passed",limitations=["Exact flattened cell text comparison preserves digits but does not validate notation semantics","Definition substring checks only","Cell-specific footnote scope and scientific interpretation not verified"])

def main():
    p=argparse.ArgumentParser(); p.add_argument("--xml",type=Path,required=True); p.add_argument("--pilot",type=Path,required=True); a=p.parse_args()
    result=audit(a.xml,a.pilot)
    out=a.pilot/"scientific_table_audit"; out.mkdir(parents=True,exist_ok=True)
    (out/"summary.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=="__main__": main()
