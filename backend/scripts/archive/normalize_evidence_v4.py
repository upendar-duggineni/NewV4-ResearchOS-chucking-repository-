"""Offline markup-aware rendering; preserve source records and report unsupported notation."""
import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
import xml.etree.ElementTree as ET

OBJECTS={"fig","table-wrap","disp-formula","supplementary-material"}
BLOCKS={"p","title","label","caption","sec","list-item","tr","td","th"}
def tag(e): return e.tag.rsplit("}",1)[-1]
def clean(s): return re.sub(r"\s+"," ",s).strip()
def render(e, skip_objects=False):
    parts=[e.text or ""]
    for c in e:
        k=tag(c)
        if skip_objects and k in OBJECTS:
            value=" "
        else:
            value=render(c,skip_objects)
            if k=="sup": value="^{"+value+"}"
            elif k=="sub": value="_{"+value+"}"
            elif k=="xref" and c.get("ref-type")=="bibr": value=" ["+value.strip("[]")+"] "
            elif k in BLOCKS: value=" "+value+" "
        parts.extend((value,c.tail or ""))
    return "".join(parts)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("pilot","xml"):
        p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    base=a.pilot/"evidence_classification_final"
    records=json.loads((base/"classified_evidence.json").read_text(encoding="utf-8-sig"))
    previous=json.loads((base/"summary.json").read_text(encoding="utf-8-sig"))
    digest=hashlib.sha256(a.xml.read_bytes()).hexdigest()
    if digest!=previous["xml_sha256"]: raise ValueError("XML hash mismatch")
    root=ET.parse(a.xml).getroot()
    nodes={}
    def walk(e,path):
        nodes[path]=e
        counts=Counter()
        for c in e:
            k=tag(c); counts[k]+=1
            walk(c,f"{path}/{k}[{counts[k]}]")
    walk(root,f"/{tag(root)}[1]")
    issues=[]; output=[]; counts=Counter()
    for r in records:
        item=dict(r)
        if r["route"] in {"scientific_prose_candidate","scientific_object_candidate"}:
            path=r["xml_path"]
            e=nodes.get(path)
            if e is None:
                issues.append({"path":path,"reason":"missing_source"})
            else:
                skip=tag(e)=="p"
                def visible(n):
                    yield n
                    for c in n:
                        if not(skip and tag(c) in OBJECTS): yield from visible(c)
                tags=Counter(tag(n) for n in visible(e))
                counts.update(tags)
                normalized=clean(render(e,skip))
                # Independently reconstruct visible source character stream.
                def source(n):
                    s=n.text or ""
                    for c in n:
                        if not(skip and tag(c) in OBJECTS): s+=source(c)
                        s+=c.tail or ""
                    return s
                raw=source(e)
                # Rendering inserts formatting only; compare ordered nonspace
                # characters after removing inserted markers. Literal markers
                # in source are retained in the original and flagged if ambiguous.
                strip=lambda s: re.sub(r"\s+","",s)
                rendered_plain=re.sub(r"[\^_]\{([^{}]*)\}",r"\1",normalized)
                # Citation brackets may be added; compare bracket-insensitive stream.
                eq=lambda s: strip(s).replace("[","").replace("]","")
                if eq(raw)!=eq(rendered_plain):
                    issues.append({"path":path,"reason":"character_stream_mismatch"})
                if not normalized: issues.append({"path":path,"reason":"empty_rendering"})
                unsupported={k:tags[k] for k in ("math","tex-math","inline-formula","disp-formula","inline-graphic") if tags[k]}
                if unsupported: issues.append({"path":path,"reason":"specialized_markup_review","tags":unsupported})
                item["normalized_text"]=normalized
                item["normalization_source"]="xml_markup"
                item["notation_counts"]={k:tags[k] for k in ("sup","sub","xref")}
        output.append(item)
    preserved=all(all(new.get(k)==v for k,v in old.items()) for old,new in zip(records,output))
    summary={"input_records":len(records),"output_records":len(output),"original_fields_preserved":preserved,"normalized_records":sum("normalized_text" in r for r in output),"superscript_elements":counts["sup"],"subscript_elements":counts["sub"],"xref_elements":counts["xref"],"issues":len(issues),"issue_reasons":dict(Counter(i["reason"] for i in issues)),"xml_sha256":digest,"status":"review_required" if issues or not preserved else "markup_checks_passed","limitations":["Character-stream check ignores whitespace and square brackets; not semantic validation","No PDF alignment or visual interpretation","Display notation uses explicit ^{...} and _{...} markers"]}
    out=a.pilot/"evidence_normalization"
    out.mkdir(parents=True,exist_ok=True)
    for name,data in (("summary",summary),("normalized_evidence",output),("review",issues)):
        (out/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
