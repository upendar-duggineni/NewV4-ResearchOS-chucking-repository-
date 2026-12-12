"""Conservative preparation: retain uncertain evidence with explicit flags."""
import re
from copy import deepcopy

MEASUREMENT = re.compile(r"(?:\b[np]\s*[=<>≤≥]\s*\d|\d\s*(?:%|mg|μg|µg|ng|mM|nM|mmHg|h|days?)\b)",re.I)
NUMBERED = re.compile(r"^\d+(?:\.\d+)+\.?\s+[A-Z].{2,100}$")
NON_EVIDENCE = re.compile(r"^(?:\d+(?:\.\d+)*\.?\s+)?(?:references|bibliography|acknowledg(?:e)?ments|data availability)$",re.I)

def prepare(document):
    doc = deepcopy(document)
    recovered = 0
    for section in doc["sections"]:
        if NON_EVIDENCE.fullmatch(section["heading"]): continue
        paragraphs = section["paragraphs"]
        for i,p in enumerate(paragraphs):
            if p["kind"]!="review": continue
            # Only recover explicit measurements with adjacent same-page prose.
            pages = {s["page"] for s in p["sources"]}
            neighbors = paragraphs[max(0,i-1):i]+paragraphs[i+1:i+2]
            context = any(q["kind"]=="body" and len(q["text"].split())>=12 and pages.intersection(s["page"] for s in q["sources"]) for q in neighbors)
            if context and MEASUREMENT.search(p["text"]):
                p["kind"]="body"
                p.setdefault("flags",[]).append("recovered_fragment_review")
                recovered += 1
    doc["preparation"]={"recovered_fragments":recovered}
    return doc

def coverage(document,result):
    # Count normalized structured words, not original PDF or semantic recall.
    total = sum(len(p["text"].split()) for s in document["sections"] for p in s["paragraphs"])
    retained = sum(len(p["text"].split()) for p in result["parents"])
    deferred = {}
    for p in result["deferred"]:
        reason=p["reason"]
        row=deferred.setdefault(reason,{"records":0,"words":0})
        row["records"]+=1
        row["words"]+=len(p["text"].split())
    return {"structured_words":total,"parent_words":retained,"deferred_by_reason":deferred,"word_balance":total-retained-sum(r["words"] for r in deferred.values()),"structured_word_coverage":round(retained/total*100,2) if total else 0}
