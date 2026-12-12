"""Offline header association and row evidence candidates; no embeddings."""
import argparse, json, hashlib
from pathlib import Path
from collections import Counter

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    tables=json.loads((a.input/"reconstructed_tables.json").read_text(encoding="utf-8-sig"))
    units=[]; contexts=[]; issues=[]; details=[]
    for t in tables:
        path=t["table_path"]
        if t["issues"]:
            issues.append({"table":path,"reason":"upstream structural issues"})
            continue
        cells={c["cell_id"]:c for c in t["cells"]}
        headers=t["header_row_candidates"]
        if not headers or headers!=list(range(len(headers))):
            issues.append({"table":path,"reason":"unsupported header layout"})
            continue
        context_id=hashlib.sha256((t["source_xml_sha256"]+path).encode()).hexdigest()
        contexts.append({"context_id":context_id,"table_path":path,"table_id":t["table_id"],"source_xml_sha256":t["source_xml_sha256"],"context":t["context"],"header_cells":[c for c in t["cells"] if c["row"] in headers],"footnote_scope":"table_level_unresolved"})
        seen=set(); inherited=0; count=0
        for r,row in enumerate(t["grid"]):
            if r in headers:
                continue
            fields=[]
            for col,cid in enumerate(row):
                hids=list(dict.fromkeys(t["grid"][h][col] for h in headers))
                c=cells[cid]
                if c["row"] in headers:
                    issues.append({"table":path,"reason":"header span extends into data","row":r,"column":col})
                labels=[cells[h]["text"] for h in hids]
                if not all(labels):
                    issues.append({"table":path,"reason":"empty header","column":col})
                fields.append({"column":col,"header_path":labels,"header_cell_ids":hids,"value":c["text"],"cell_id":cid,"origin_row":c["row"],"origin_column":c["column"],"inherited_span":c["row"]!=r or c["column"]!=col,"xrefs":c["xrefs"]})
                inherited+=int(fields[-1]["inherited_span"])
                seen.add(cid)
            label=" | ".join(c["text"] for c in t["context"] if c["tag"] in ("label","caption"))
            body="\n".join(" > ".join(f["header_path"])+": "+f["value"] for f in fields)
            text=label+"\n"+body
            uid=hashlib.sha256(json.dumps([context_id,r,fields],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
            units.append({"id":uid,"type":"table_row_candidate","table_id":t["table_id"],"table_path":path,"row":r,"context_id":context_id,"source_xml_sha256":t["source_xml_sha256"],"fields":fields,"text":text,"word_count":len(text.split()),"embed_candidate":False,"semantic_status":"pending_review"})
            count+=1
        expected={c["cell_id"] for c in t["cells"] if c["row"] not in headers}
        if seen!=expected:
            issues.append({"table":path,"reason":"data cell coverage mismatch","missing":sorted(expected-seen),"extra":sorted(seen-expected)})
        details.append({"table_id":t["table_id"],"row_candidates":count,"unique_data_cells":len(seen),"expected_data_cells":len(expected),"inherited_grid_positions":inherited,"header_rows":headers})
    if len({u["id"] for u in units})!=len(units):
        issues.append({"reason":"duplicate row ids"})
    summary={"tables_input":len(tables),"tables_associated":len(contexts),"row_candidates":len(units),"field_associations":sum(len(u["fields"]) for u in units),"table_details":details,"issues":issues,"status":"structural_checks_passed" if not issues and contexts else "review_required","limitations":["Header association by logical column, semantic validation pending","Table footnotes retained once as shared context; cell-specific association and abbreviation resolution pending","No evidence-level inference or normalization","Row candidates are not final chunks"]}
    a.output.mkdir(parents=True,exist_ok=True)
    for name,data in (("row_evidence_candidates",units),("table_contexts",contexts),("summary",summary)):
        (a.output/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))

if __name__=="__main__":
    main()
