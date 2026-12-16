"""Read-only pilot audit. Structural checks do not establish semantic accuracy."""
import argparse
import json
import hashlib
from pathlib import Path
from collections import Counter
import xml.etree.ElementTree as ET

def canonical(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    for n in ("pilot", "xml", "r3"):
        p.add_argument("--"+n, type=Path, required=True)
    a = p.parse_args()
    def read(path):
        return json.loads(path.read_text(encoding="utf-8-sig"))
    final = a.pilot/"evidence_classification_final"
    records = read(final/"classified_evidence.json")
    original = read(a.pilot/"evidence_reconstruction"/"evidence_candidates.json")
    links = read(final/"unassigned_relationships.json")
    expected_links = read(a.pilot/"relationship_validation"/"classified_relationships.json")
    root = ET.parse(a.xml).getroot()
    nodes = {}
    def walk(e,path):
        nodes[path]=e
        counts=Counter()
        for c in e:
            k=c.tag.rsplit("}",1)[-1]
            counts[k]+=1
            walk(c,f"{path}/{k}[{counts[k]}]")
    walk(root,"/article[1]")
    types={"p","fn","sec","abstract","fig","table-wrap","disp-formula","supplementary-material","ref"}
    expected={path for path,e in nodes.items() if e.tag.rsplit("}",1)[-1] in types}
    actual=Counter(r["xml_path"] for r in records)
    issues=[]
    def check(ok, label):
        if not ok: issues.append(label)
    check(set(actual)==expected,"source_inventory_mismatch")
    check(all(v==1 for v in actual.values()),"duplicate_record_paths")
    fields=lambda r: {k:v for k,v in r.items() if k not in {"route","quality_status","classification_reason"}}
    check(Counter(canonical(fields(r)) for r in original)==Counter(canonical(fields(r)) for r in records),"reconstructed_fields_changed")
    all_links=links+[l for r in records for l in r.get("relationships",[])]
    check(Counter(map(canonical,all_links))==Counter(map(canonical,expected_links)),"relationship_multiset_mismatch")
    check(all(l.get("category")=="metadata" for l in links),"nonmetadata_unassigned")
    digest=hashlib.sha256(a.xml.read_bytes()).hexdigest()
    check(digest==read(a.pilot/"summary.json")["xml_sha256"],"xml_hash_mismatch")
    check(digest==read(final/"summary.json")["xml_sha256"],"final_xml_hash_mismatch")
    r3=read(a.r3)
    check(digest==r3.get("source_sha256"),"r3_xml_hash_mismatch")
    by_path={r["xml_path"]:r for r in records}
    reconciliation=[]
    for r in r3["evidence"]:
        if r["type"] not in {"paragraph","figure","table"}: continue
        current=by_path.get(r["xml_path"])
        if current is None:
            issues.append("missing_r3_path:"+r["xml_path"])
        elif current["route"] not in {"scientific_prose_candidate","scientific_object_candidate"}:
            reconciliation.append({"xml_path":r["xml_path"],"route":current["route"],"text":current["text"]})
    review=[r["xml_path"] for r in records if r["route"]=="review"]
    check(not review,"unresolved_review")
    summary={"source_records":len(expected),"output_records":len(records),"relationship_occurrences":len(all_links),"routes":dict(Counter(r["route"] for r in records)),"r3_reclassified":len(reconciliation),"issues":issues,"status":"structural_checks_passed" if not issues else "review_required","semantic_classification":"manual_review_required","limitations":["No independent scientific text fidelity or PDF alignment check","R3 reclassification requires manual approval"]}
    out=a.pilot/"classification_audit"
    out.mkdir(parents=True,exist_ok=True)
    for name,data in (("summary",summary),("r3_reconciliation",reconciliation)):
        (out/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))

if __name__=="__main__":
    main()
