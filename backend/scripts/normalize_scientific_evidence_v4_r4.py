"""Offline markup-aware rendering; retain source records and flag unsupported notation."""
import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
import xml.etree.ElementTree as ET

OBJECTS = {"fig", "table-wrap", "disp-formula", "supplementary-material"}
SUP = dict(zip("0123456789+-=()", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾"))
SUB = dict(zip("0123456789+-=()", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎"))
SUP["−"] = "⁻"
SUB["−"] = "₋"
def tag(e):
    return e.tag.rsplit("}",1)[-1]
def clean(s):
    return " ".join(s.split())
def render(e, counts, warnings, prose=False):
    k = tag(e)
    if prose and k in OBJECTS:
        counts["separated_objects"] += 1
        return " "
    if k in {"math", "tex-math", "inline-formula", "disp-formula"}:
        warnings.append("formula_requires_validation")
    parts = [e.text or ""]
    for c in e:
        value = render(c, counts, warnings, prose)
        if tag(c) in {"p","title","label","caption","list-item"}:
            value = " " + value + " "
        parts.extend([value,c.tail or ""])
    value = "".join(parts)
    if k in {"sup","sub"}:
        counts[k] += 1
        mapping = SUP if k=="sup" else SUB
        s = clean(value)
        if s and all(c in mapping for c in s):
            return "".join(mapping[c] for c in s)
        return ("^(" if k=="sup" else "_(") + s + ")"
    if k=="xref" and e.get("ref-type")=="bibr":
        counts["citation_markers"] += 1
        return " [" + clean(value).strip("[]") + "] "
    return value

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("pilot","xml"):
        p.add_argument("--"+n,required=True,type=Path)
    a=p.parse_args()
    source=a.pilot/"evidence_final_r4"
    def read(path):
        return json.loads(path.read_text(encoding="utf-8-sig"))
    records=read(source/"classified_evidence.json")
    digest=hashlib.sha256(a.xml.read_bytes()).hexdigest()
    if digest!=read(source/"summary.json")["xml_sha256"]:
        raise ValueError("XML source hash mismatch")
    nodes={}
    def walk(e,path):
        nodes[path]=e
        counts=Counter()
        for c in e:
            k=tag(c); counts[k]+=1
            walk(c,f"{path}/{k}[{counts[k]}]")
    root=ET.parse(a.xml).getroot()
    walk(root,f"/{tag(root)}[1]")
    output=[]; review=[]; totals=Counter(); issues=[]
    for r in records:
        item=dict(r)
        if r["route"] == "scientific_prose_candidate" or (r["route"] == "scientific_object_candidate" and r["type"] == "fig"):
            e=nodes.get(r["xml_path"])
            if e is None:
                issues.append("missing_path:"+r["xml_path"])
            else:
                counts=Counter(); warnings=[]
                prose=r["route"]=="scientific_prose_candidate"
                original=clean("".join(e.itertext()))
                if tag(e)=="fig":
                    components=[c for c in e if tag(c) in {"label","caption"}]
                    normalized=clean(" ".join(render(c,counts,warnings) for c in components))
                    if not components: warnings.append("missing_figure_caption")
                else:
                    normalized=clean(render(e,counts,warnings,prose))
                if not normalized: warnings.append("empty_normalized_text")
                # Compare digits with superscript/subscript digits mapped back.
                # For prose containing separated objects, compare only the retained scope.
                reverse={ord(v):k for k,v in {**SUP}.items() if k.isdigit()}
                reverse.update({ord(v):k for k,v in SUB.items() if k.isdigit()})
                def digits(s): return re.findall(r"[0-9]",s.translate(reverse))
                def plain(n):
                    return (n.text or "")+"".join(("" if prose and tag(c) in OBJECTS else plain(c))+(c.tail or "") for c in n)
                baseline= " ".join(plain(c) for c in components) if tag(e)=="fig" else plain(e)
                if digits(baseline)!=digits(normalized): warnings.append("digit_sequence_mismatch")
                item.update(normalized_text=normalized,source_text=original,normalization_counts=dict(counts),normalization_warnings=sorted(set(warnings)))
                totals.update(counts)
                if warnings: review.append({"xml_path":r["xml_path"],"warnings":sorted(set(warnings))})
        output.append(item)
    preserved=all(all(new.get(k)==v for k,v in old.items()) for old,new in zip(records,output)) and len(records)==len(output)
    links=read(source/"unassigned_relationships.json")
    summary={"input_records":len(records),"output_records":len(output),"original_fields_preserved":preserved,"normalized_records":sum("normalized_text" in r for r in output),"normalization_counts":dict(totals),"review_records":len(review),"issues":issues,"relationship_occurrences":sum(len(r.get("relationships",[])) for r in output)+len(links),"xml_sha256":digest,"status":"markup_checks_passed" if preserved and not issues and not review else "review_required","limitations":["Digit sequence checks do not establish scientific semantic fidelity","PDF alignment and visual interpretation not performed"]}
    out=a.pilot/"scientific_fidelity"
    out.mkdir(parents=True,exist_ok=True)
    for name,data in (("summary",summary),("normalized_evidence",output),("review",review),("unassigned_relationships",links)):
        (out/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__":
    main()
