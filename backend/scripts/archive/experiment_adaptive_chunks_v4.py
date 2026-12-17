"""Offline adaptive text boundary experiment; preserves baseline and source spans."""
import argparse, json, re, hashlib
from pathlib import Path
from collections import Counter

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

# Conservative candidate boundaries. These are not validated claim boundaries.
TRANSITION = re.compile(r"(?:We (?:also |further )?(?:found|observed|identified|estimated|assessed|examined|tested|investigated|evaluated)|In addition|Furthermore|However|Finally|By contrast|In contrast|For example|The genetic correlations?|The polygenic|Genetic correlations?|Using |To assess )\b", re.I)
ABBREVIATION = re.compile(r"(?:\b(?:Fig|Figs|Eq|Eqs|Ref|Refs|Dr|vs|al|et al|e\.g|i\.e|approx|No|Nos|Supplementary Fig))\.$", re.I)

def boundaries(text):
    for m in re.finditer(r"[.!?](?:\s*\[\d+(?:[,\s–-]+\d+)*\])?\s+(?=[A-Z])", text):
        end=m.end()
        if ABBREVIATION.search(text[:m.start()+1]):
            continue
        if TRANSITION.match(text[end:]):
            yield end

def partition(text, minimum, target, maximum):
    cuts=[0]+list(boundaries(text))+[len(text)]
    # Dynamic programming: only split at candidate transitions; prefer fewer
    # oversized spans, then target-sized spans. Never force a mid-sentence cut.
    best={0:(0,[])}
    for j in range(1,len(cuts)):
        options=[]
        for i in range(j):
            n=len(text[cuts[i]:cuts[j]].split())
            if n<minimum and (i!=0 or j!=len(cuts)-1):
                continue
            penalty=((n-target)/target)**2+4*(max(0,n-maximum)/target)**2+0.15
            cost, spans=best.get(i,(float("inf"),[]))
            options.append((cost+penalty,spans+[(cuts[i],cuts[j])]))
        if options:
            best[j]=min(options,key=lambda x:x[0])
    return best[len(cuts)-1][1]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pilot",type=Path,required=True)
    p.add_argument("--minimum",type=int,default=60)
    p.add_argument("--target",type=int,default=160)
    p.add_argument("--maximum",type=int,default=260)
    a=p.parse_args()
    if not 0<a.minimum<=a.target<=a.maximum:
        p.error("Require 0 < minimum <= target <= maximum")
    base=a.pilot/"scientific_chunks"
    parents=read(base/"parents.json")
    original=read(base/"chunks.json")
    records=read(a.pilot/"scientific_fidelity"/"normalized_evidence.json")
    evidence={r["xml_path"]:r["normalized_text"] for r in records if r["route"] in ("scientific_prose_candidate","scientific_object_candidate")}
    if len(evidence)!=sum(r["route"] in ("scientific_prose_candidate","scientific_object_candidate") for r in records):
        raise ValueError("Duplicate evidence paths")
    output=[]; changes=[]; issues=[]
    for c in original:
        if c["text"]!="\n\n".join(c["source_texts"]) or c["source_texts"]!=[evidence[path] for path in c["source_paths"]]:
            raise ValueError("Baseline text mismatch: "+c["id"])
        spans=partition(c["text"],a.minimum,a.target,a.maximum) if c["type"]=="scientific_prose" and c["word_count"]>a.target else [(0,len(c["text"]))]
        if len(spans)==1:
            output.append(c)
            continue
        offsets=[]; pos=0
        for path,t in zip(c["source_paths"],c["source_texts"]):
            offsets.append((path,pos,pos+len(t)))
            pos+=len(t)+2
        new=[]
        for start,end in spans:
            text=c["text"][start:end]
            refs=[{"xml_path":path,"start":max(start,lo)-lo,"end":min(end,hi)-lo} for path,lo,hi in offsets if max(start,lo)<min(end,hi)]
            paths=[r["xml_path"] for r in refs]
            row=dict(c,id=sha(json.dumps(["v4-adaptive-candidate-1",c["id"],start,end,sha(text)])),version="v4-adaptive-candidate-1",text=text,word_count=len(text.split()),text_sha256=sha(text),source_paths=paths,source_texts=[evidence[r["xml_path"]][r["start"]:r["end"]] for r in refs],source_spans=refs,baseline_chunk_id=c["id"],baseline_span=[start,end],relationship_scope="inherited_baseline_context_not_span_verified",page_candidate_scope="inherited_baseline_context",boundary_status="manual_review_required")
            output.append(row); new.append(row)
        if "".join(r["text"] for r in new)!=c["text"]:
            issues.append("baseline reconstruction failed: "+c["id"])
        changes.append({"baseline_id":c["id"],"section":c["section_path"],"original_words":c["word_count"],"original_text":c["text"],"candidate_chunks":new})
    # Independent interval accounting against original normalized evidence.
    coverage={path:[] for path in evidence}
    for c in output:
        refs=c.get("source_spans") or [{"xml_path":p,"start":0,"end":len(evidence[p])} for p in c["source_paths"]]
        for r,t in zip(refs,c["source_texts"]):
            path=r["xml_path"]; lo=r["start"]; hi=r["end"]
            if not 0<=lo<hi<=len(evidence[path]) or evidence[path][lo:hi]!=t:
                issues.append("invalid source span: "+path)
            coverage[path].append((lo,hi))
    for path,intervals in coverage.items():
        pos=0
        for lo,hi in sorted(intervals):
            if lo!=pos: issues.append("source gap or overlap: "+path)
            pos=hi
        if pos!=len(evidence[path]): issues.append("incomplete source: "+path)
    if len({c["id"] for c in output+parents})!=len(output+parents):
        issues.append("duplicate ids")
    def stats(rows):
        return {"chunks":len(rows),"types":dict(Counter(c["type"] for c in rows)),"prose_over_maximum":sum(c["type"]=="scientific_prose" and c["word_count"]>a.maximum for c in rows),"prose_under_minimum":sum(c["type"]=="scientific_prose" and c["word_count"]<a.minimum for c in rows),"exact_duplicate_texts":len(rows)-len({sha(c["text"].strip()) for c in rows})}
    summary={"baseline":stats(original),"adaptive":stats(output),"parents_unchanged":len(parents),"split_baseline_chunks":len(changes),"scientific_records":len(evidence),"source_span_issues":issues,"status":"structural_checks_passed" if not issues else "review_required","semantic_boundary_validation":"pending_manual_review","parameters":{"minimum":a.minimum,"target":a.target,"maximum":a.maximum},"limitations":["Heuristic transition boundaries, not semantic claim detection","Inherited relationships and page candidates are not span-local verified","Existing parent chunks and figure captions unchanged","No embedding, retrieval or database writes"]}
    out=a.pilot/"adaptive_chunks_experiment"
    out.mkdir(parents=True,exist_ok=True)
    for name,data in (("chunks",output),("parents",parents),("boundary_review",changes),("summary",summary)):
        (out/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
    if issues: raise SystemExit(1)

if __name__=="__main__":
    main()
