"""Structure-first review recovery; preserves original evidence and unresolved ambiguity."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from collections import Counter
import xml.etree.ElementTree as ET

def finalize(records, root):
    nodes = {}
    def walk(e, path):
        nodes[path] = e
        counts = Counter()
        for c in e:
            k = c.tag.rsplit("}", 1)[-1]
            counts[k] += 1
            walk(c, f"{path}/{k}[{counts[k]}]")
    walk(root, "/article[1]")
    output = []
    for r in records:
        item = dict(r)
        path = r["xml_path"]
        t = " ".join(r.get("text", "").split()).casefold()
        route = r["route"]
        reason = r.get("classification_reason", "initial_route_retained")
        if route == "review" and path in nodes:
            m = re.search(r"(/abstract\[\d+\])", path)
            if m and r["type"] == "p":
                abstract = nodes[path[:m.end()]]
                kind = abstract.get("abstract-type", "").casefold()
                if t.startswith("subject terms:"):
                    route, reason = "publication_metadata", "subject_terms"
                elif kind in {"web-summary", "toc", "teaser"}:
                    route, reason = "publication_summary", "secondary_abstract_type"
                elif not kind and m.group() == "/abstract[1]" and t:
                    route, reason = "scientific_prose_candidate", "primary_abstract"
            elif r["type"] == "fn" and "/author-notes[" in path:
                route, reason = "publication_metadata", "author_note"
            elif r["type"] == "fn" and t.startswith(("publisher’s note", "publisher's note", "these authors contributed equally:", "lists of authors and their affiliations appear", "full lists of members appear")):
                route, reason = "publication_metadata", "recognized_administrative_note"
            elif "/front[1]/notes[" in path and re.fullmatch(r"received .+; accepted .+; issue date .+\.", t):
                route, reason = "publication_metadata", "publication_history"
            elif r["type"] == "p" and "Extended data" in r.get("section_path", []) and re.fullmatch(r"is available for this paper at 10\.\S+\.", t):
                route, reason = "resource_registry", "extended_data_notice"
        if route == "review" and path in nodes:
            sections = {" ".join(x.casefold().split()).rstrip(".:") for x in r.get("section_path", [])}
            admin = {"ethics approval and consent to participate", "consent for publication", "funding", "credit authorship contribution statement", "declaration of competing interest", "conflict of interest", "acknowledgments", "acknowledgements", "author contributions"}
            resources = {"supplementary data", "supplementary information", "data availability", "code availability"}
            abstract_match = re.search(r"/abstract\[\d+\]", path)
            abstract_node = nodes.get(path[:abstract_match.end()]) if abstract_match else None
            abstract_kind = abstract_node.get("abstract-type", "").casefold() if abstract_node is not None else ""
            abstract_titles = [" ".join("".join(c.itertext()).casefold().split()) for c in abstract_node if c.tag.rsplit("}",1)[-1]=="title"] if abstract_node is not None else []
            if r["type"] == "p" and abstract_node is not None and (abstract_kind in {"highlights", "highlight", "key-points", "keypoints"} or any(x in {"highlights","key points","article highlights"} for x in abstract_titles)):
                route, reason = "publication_summary", "explicit_article_highlights"
            elif r["type"] == "p" and path.startswith("/article[1]/front[1]/notes[") and re.fullmatch(r"received [^;]+;(?: revised [^;]+;)? accepted [^;]+;(?: collection date| issue date) [^.]+\\.", t):
                route, reason = "publication_metadata", "publication_history"
            elif r["type"] == "fn" and "footnotes" in sections and re.match(r"appendix\\s+[a-z]\\s*\\.?\\s*supplementary data to this article can be found online at https://doi\\.org/", t):
                route, reason = "resource_registry", "appendix_supplementary_notice"
            elif sections & admin:
                route, reason = "publication_metadata", "administrative_section"
            elif sections & resources:
                route, reason = "resource_registry", "resource_section"
            elif r["type"] == "fn" and t.startswith(("appendix a. supplementary data", "appendix a supplementary data")):
                route, reason = "resource_registry", "supplementary_notice"
            elif r["type"] == "p" and path.startswith("/article[1]/body[1]/") and r.get("category") == "prose_candidate" and t and not sections & {"footnotes", "references", "abbreviations"}:
                route, reason = "scientific_prose_candidate", "body_structure_candidate"
        item.update(route=route, classification_reason=reason, quality_status="pending")
        output.append(item)
    return output

def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "xml", "output"):
        p.add_argument("--"+name, required=True, type=Path)
    a = p.parse_args()
    def read(name):
        return json.loads((a.input/name).read_text(encoding="utf-8-sig"))
    records = read("classified_evidence.json")
    links = read("unassigned_relationships.json")
    result = finalize(records, ET.parse(a.xml).getroot())
    changes = [{"xml_path": old["xml_path"], "before": old["route"], "after": new["route"], "reason": new["classification_reason"]} for old,new in zip(records,result) if old["route"] != new["route"]]
    preserved = len(records)==len(result) and all(all(new.get(k)==v for k,v in old.items() if k not in {"route","quality_status","classification_reason"}) for old,new in zip(records,result))
    review = [r for r in result if r["route"]=="review"]
    summary = {"input_records":len(records),"output_records":len(result),"source_fields_preserved":preserved,"routes":dict(Counter(r["route"] for r in result)),"changed_routes":len(changes),"review_remaining":len(review),"relationship_occurrences":sum(len(r.get("relationships",[])) for r in result)+len(links),"xml_sha256":hashlib.sha256(a.xml.read_bytes()).hexdigest(),"quality_status":"pending_independent_audit"}
    a.output.mkdir(parents=True,exist_ok=True)
    for name,value in (("summary",summary),("classified_evidence",result),("changes",changes),("review",review),("unassigned_relationships",links),("duplicate_resources",read("duplicate_resources.json"))):
        (a.output/(name+".json")).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))

if __name__=="__main__":
    main()
