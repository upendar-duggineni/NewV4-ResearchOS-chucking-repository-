"""Offline adaptive text boundary experiment; preserves baseline and source spans.

r4 changes versus r3:
    - Removed paper-specific topic-transition regex that only fired on one paper.
    - Broadened NEW_ANALYSIS contribution-verb vocabulary to cover CS/ML, physics,
      chemistry, and general scientific writing, not only biomedical phrasing.
    - Output folder renamed to `adaptive_chunks_final_r4`.
Logic, cost function, coverage accounting, and safety invariants are unchanged.
"""
import argparse, json, re, hashlib
from pathlib import Path
from collections import Counter

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

# Candidate rules are deliberately conservative, not semantic inference.
ORDINAL = re.compile(r"(?:First|Second|Third|Fourth|Fifth),\s", re.I)
NEW_ANALYSIS = re.compile(
    r"We (?:also |further |then |next |finally |subsequently )?"
    r"(?:derived|constructed|developed|designed|performed|conducted|assessed|"
    r"evaluated|investigated|estimated|examined|tested|analyzed|analysed|"
    r"demonstrated|proposed|introduced|presented|measured|synthesized|synthesised|"
    r"calculated|simulated|trained|benchmarked|implemented|modeled|modelled|"
    r"characterized|characterised|quantified|validated|reported|observed|"
    r"identified|discovered|compared|generated|built|show|showed|prove|proved|"
    r"applied|explored|reviewed)\b",
    re.I,
)
DEPENDENT = re.compile(
    r"(?:For example|For instance|This|These|Such|Those|It|In particular|"
    r"Notably|However|At a|Among|After adjusting|Finally|We also|Thus|Therefore|"
    r"Hence|Moreover|Furthermore|Additionally|Nevertheless|Consequently)\b",
    re.I,
)
ABBREVIATION = re.compile(r"\b(?:Fig|Figs|Eq|Eqs|Ref|Refs|Dr|vs|al|e\.g|i\.e|approx|No|Nos|s\.e|s\.d)\.$", re.I)

def boundary_scores(text):
    for m in re.finditer(r"[.!?]\s*(?=[A-Z])", text):
        end=m.end()
        if ABBREVIATION.search(text[:m.start()+1]):
            continue
        tail=text[end:]
        if DEPENDENT.match(tail):
            continue
        if ORDINAL.match(tail):
            # First normally follows an introductory sentence; retain that lead-in.
            if re.match(r"First,",tail,re.I):
                continue
            yield end, 5, "explicit_numbered_contribution"
        elif NEW_ANALYSIS.match(tail):
            yield end, 5, "new_analysis_candidate"

def partition(text, minimum, target, maximum):
    signals=list(boundary_scores(text))
    cuts=[0]+[s[0] for s in signals]+[len(text)]
    scores={s[0]:s[1] for s in signals}
    best={0:(0,[])}
    for j in range(1,len(cuts)):
        options=[]
        for i in range(j):
            if i not in best:
                continue
            n=len(text[cuts[i]:cuts[j]].split())
            if not n:
                continue
            # Explicit contribution boundaries can justify a short evidence unit.
            short_penalty=max(0,minimum-n)/minimum
            penalty=((n-target)/target)**2+4*(max(0,n-maximum)/target)**2+short_penalty+0.25
            reward=0.9 if cuts[j] in scores else 0
            cost,spans=best[i]
            options.append((cost+penalty-reward,spans+[(cuts[i],cuts[j])]))
        if options:
            best[j]=min(options,key=lambda x:x[0])
    return best[len(cuts)-1][1]

def self_test():
    a="Introductory context. First, "+("genetic evidence "*70)+". Second, "+("tissue evidence "*20)+". Third, "+("risk evidence "*55)+". For example, supporting evidence."
    spans=partition(a,40,160,260)
    assert "".join(a[x:y] for x,y in spans)==a
    assert not any(a[x:y].startswith("For example") for x,y in spans)
    assert any(a[x:y].startswith("Third,") for x,y in spans)
    b="The genetic architecture was assessed. "+("heritability evidence "*70)+". We derived a polygenic score. "+("score evaluation "*65)+"."
    spans=partition(b,40,160,260)
    assert len(spans)==2 and b[spans[1][0]:].startswith("We derived")
    c="Baseline sentence. "+("image feature "*60)+". We demonstrated accuracy gains. "+("accuracy result "*55)+"."
    spans=partition(c,40,160,260)
    assert any(c[x:y].startswith("We demonstrated") for x,y in spans), "Broadened verb vocabulary must catch demonstrated"
    assert not list(boundary_scores("See Fig. Second, this is an abbreviation test."))
    print("Synthetic boundary checks passed")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pilot",type=Path)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--minimum",type=int,default=40)
    p.add_argument("--target",type=int,default=160)
    p.add_argument("--maximum",type=int,default=260)
    a=p.parse_args()
    if a.self_test:
        self_test(); return
    if a.pilot is None: p.error("--pilot required unless --self-test")
    if not 0<a.minimum<=a.target<=a.maximum:
        p.error("Require 0 < minimum <= target <= maximum")
    base=a.pilot/"scientific_chunks"
    parents=read(base/"parents.json")
    original=read(base/"chunks.json")
    records=read(a.pilot/"scientific_fidelity"/"normalized_evidence.json")
    evidence={r["xml_path"]:r["normalized_text"] for r in records if (r["route"]=="scientific_prose_candidate" or (r["route"]=="scientific_object_candidate" and r["type"]=="fig"))}
    if len(evidence)!=sum((r["route"]=="scientific_prose_candidate" or (r["route"]=="scientific_object_candidate" and r["type"]=="fig")) for r in records):
        raise ValueError("Duplicate evidence paths")
    output=[]; changes=[]; issues=[]
    for c in original:
        if c["text"]!="\n\n".join(c["source_texts"]) or c["source_texts"]!=[evidence[path] for path in c["source_paths"]]:
            raise ValueError("Baseline text mismatch: "+c["id"])
        spans=partition(c["text"],a.minimum,a.target,a.maximum) if c["type"]=="scientific_prose" and c["word_count"]>a.maximum else [(0,len(c["text"]))]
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
            row=dict(c,id=sha(json.dumps(["v4-adaptive-candidate-4",c["id"],start,end,sha(text)])),version="v4-adaptive-candidate-4",text=text,word_count=len(text.split()),text_sha256=sha(text),source_paths=paths,source_texts=[evidence[r["xml_path"]][r["start"]:r["end"]] for r in refs],source_spans=refs,baseline_chunk_id=c["id"],baseline_span=[start,end],relationship_scope="inherited_baseline_context_not_span_verified",page_candidate_scope="inherited_baseline_context",boundary_status="manual_review_required")
            output.append(row); new.append(row)
        if "".join(r["text"] for r in new)!=c["text"]:
            issues.append("baseline reconstruction failed: "+c["id"])
        changes.append({"baseline_id":c["id"],"section":c["section_path"],"original_words":c["word_count"],"original_text":c["text"],"boundary_signals":[{"offset":o,"score":s,"reason":r} for o,s,r in boundary_scores(c["text"])],"candidate_chunks":new})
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
    summary={"baseline":stats(original),"adaptive":stats(output),"parents_unchanged":len(parents),"split_baseline_chunks":len(changes),"scientific_records":len(evidence),"source_span_issues":issues,"status":"structural_checks_passed" if not issues else "review_required","semantic_boundary_validation":"pending_manual_review","parameters":{"minimum":a.minimum,"target":a.target,"maximum":a.maximum},"limitations":["Heuristic scored transitions, not semantic claim detection","Normalization intentionally unchanged to preserve exact source offsets","Relationship and page localization deferred","Inherited relationships and page candidates are not span-local verified","Existing parent chunks and figure captions unchanged","No embedding, retrieval or database writes"]}
    out=a.pilot/"adaptive_chunks_final_r4"
    out.mkdir(parents=True,exist_ok=True)
    for name,data in (("chunks",output),("parents",parents),("boundary_review",changes),("summary",summary)):
        (out/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
    if issues: raise SystemExit(1)

if __name__=="__main__":
    main()
