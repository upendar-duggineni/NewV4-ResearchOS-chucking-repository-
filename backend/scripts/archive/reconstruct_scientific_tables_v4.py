"""Reconstruct JATS HTML-style tables with physical-cell provenance."""
import argparse
import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

def tag(e):
    return e.tag.rsplit("}", 1)[-1]

def text(e):
    return "".join(e.itertext()).strip()

def reconstruct(table, paths):
    rows=[]
    for child in table:
        if tag(child)=="tr":
            rows.append(("direct",child))
        elif tag(child) in ("thead","tbody","tfoot"):
            rows.extend((tag(child),r) for r in child if tag(r)=="tr")
    grid={}
    cells=[]
    issues=[]
    for i,(group,row) in enumerate(rows):
        col=0
        for cell in row:
            if tag(cell) not in ("td","th"):
                issues.append("Unsupported row child: "+paths[cell])
                continue
            while (i,col) in grid:
                col+=1
            try:
                rs=int(cell.get("rowspan","1"))
                cs=int(cell.get("colspan","1"))
                if not (1<=rs<=len(rows)-i and 1<=cs<=256):
                    raise ValueError()
            except ValueError:
                issues.append("Invalid or unsupported span: "+paths[cell])
                continue
            coords=[(r,c) for r in range(i,i+rs) for c in range(col,col+cs)]
            if any(p in grid for p in coords):
                issues.append("Overlapping spans: "+paths[cell])
                continue
            cid=paths[cell]
            record={"cell_id":cid,"row":i,"column":col,"rowspan":rs,"colspan":cs,"tag":tag(cell),"row_group":group,"text":text(cell),"raw_xml":ET.tostring(cell,encoding="unicode"),"attributes":dict(cell.attrib),"xrefs":[dict(x.attrib) for x in cell.iter() if tag(x)=="xref"]}
            cells.append(record)
            for p in coords:
                grid[p]=cid
            col+=cs
    width=max((c+1 for r,c in grid),default=0)
    matrix=[[grid.get((r,c)) for c in range(width)] for r in range(len(rows))]
    physical=[paths[c] for _,r in rows for c in r if tag(c) in ("td","th")]
    if sorted(physical)!=sorted(c["cell_id"] for c in cells):
        issues.append("Physical cell accounting mismatch")
    if any(v is None for row in matrix for v in row):
        issues.append("Grid contains unoccupied positions; inspect ragged rows")
    if not rows or not cells:
        issues.append("Empty or unsupported table")
    for c in cells:
        if sum(v==c["cell_id"] for row in matrix for v in row)!=c["rowspan"]*c["colspan"]:
            issues.append("Span coverage mismatch: "+c["cell_id"])
    headers=[i for i,(g,r) in enumerate(rows) if g=="thead"]
    if not headers and rows and all(tag(c)=="th" for c in rows[0][1]) and len(rows[0][1]):
        headers=[0]
    if not headers:
        issues.append("Column header hierarchy requires review")
    return {"table_path":paths[table],"rows":len(rows),"columns":width,"row_groups":[g for g,r in rows],"header_row_candidates":headers,"physical_cell_count":len(physical),"cells":cells,"grid":matrix,"issues":issues}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--xml",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    raw=a.xml.read_bytes()
    root=ET.fromstring(raw)
    paths={}
    def walk(e,path):
        paths[e]=path
        counts={}
        for child in e:
            t=tag(child)
            counts[t]=counts.get(t,0)+1
            walk(child,path+"/"+t+"["+str(counts[t])+"]")
    walk(root,"/"+tag(root)+"[1]")
    parents={c:e for e in root.iter() for c in e}
    results=[]
    for table in root.iter():
        if tag(table)!="table":
            continue
        wrap=parents.get(table)
        while wrap is not None and tag(wrap)!="table-wrap":
            wrap=parents.get(wrap)
        result=reconstruct(table,paths)
        result["table_wrap_path"]=paths[wrap] if wrap is not None else None
        result["table_id"]=wrap.get("id") if wrap is not None else table.get("id")
        result["context"]=[{"path":paths[c],"tag":tag(c),"text":text(c),"raw_xml":ET.tostring(c,encoding="unicode")} for c in wrap if tag(c) in ("label","caption","table-wrap-foot")] if wrap is not None else []
        result["source_xml_sha256"]=hashlib.sha256(raw).hexdigest()
        results.append(result)
    represented={r["table_wrap_path"] for r in results}
    unsupported=[paths[e] for e in root.iter() if tag(e)=="table-wrap" and paths[e] not in represented]
    summary={"source_xml_sha256":hashlib.sha256(raw).hexdigest(),"tables":len(results),"unsupported_table_wrappers":unsupported,"physical_cells":sum(r["physical_cell_count"] for r in results),"reconstructed_cells":sum(len(r["cells"]) for r in results),"table_details":[{"id":r["table_id"],"rows":r["rows"],"columns":r["columns"],"physical_cells":r["physical_cell_count"],"merged_cells":sum(c["rowspan"]>1 or c["colspan"]>1 for c in r["cells"]),"header_row_candidates":r["header_row_candidates"],"issues":r["issues"]} for r in results],"status":"review_required" if unsupported or not results or any(r["issues"] for r in results) else "structural_checks_passed","limitations":["HTML-style JATS tables only","Header semantics and footnote associations not yet validated","Raw XML retained; scientific inline notation normalization pending","No chunk generation or storage writes"]}
    a.output.mkdir(parents=True,exist_ok=True)
    for name,data in (("reconstructed_tables",results),("summary",summary)):
        (a.output/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))

if __name__=="__main__":
    main()
