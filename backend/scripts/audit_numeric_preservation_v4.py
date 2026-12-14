"""Audit R3 embedding inputs without modifying scientific text or vectors."""
import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

CITATION = re.compile(r"\[\s*(?:\[\s*\d+\s*\](?:\s*,\s*)?)+\s*\]")
NUMBER = re.compile(r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")
PATTERNS = {
    "measurement": re.compile(r"(?<!\w)[+-]?\d+(?:\.\d+)?\s*(?:%|mmHg|mg(?:/kg|/mL)?|[μµu]g(?:/mL)?|ng(?:/mL)?|[μµu]M|nM|mM|nm|mm|h(?:ours?)?|days?|weeks?|months?|years?|fold)(?!\w)", re.I),
    "statistical": re.compile(r"\b(?:[pPnN]|HR|OR|RR|CI)\s*[=<>≤≥:]\s*\d+(?:\.\d+)?"),
    "range": re.compile(r"\d+(?:\.\d+)?\s*(?:–|−|-|\bto\b)\s*\d+(?:\.\d+)?"),
    "identifier_candidate": re.compile(r"(?<!\w)[A-Za-zΑ-Ωα-ω][A-Za-zΑ-Ωα-ω0-9_-]*\d[A-Za-zΑ-Ωα-ω0-9_-]*(?!\w)"),
    "object_reference": re.compile(r"\b(?:Fig(?:ure)?\.?|Table)\s*S?\d+[A-Za-z]?", re.I),
}
def sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pilot",type=Path,required=True)
    a=p.parse_args()
    source=a.pilot/"unified_final_v4_r3"/"chunks.json"
    rows=json.loads(source.read_text(encoding="utf-8-sig"))
    if len({r["id"] for r in rows})!=len(rows):
        raise ValueError("Duplicate chunk IDs")
    results=[]
    counts=Counter()
    for r in rows:
        original=r["text"]
        enriched=r["embedding_text_candidate"]
        if sha(enriched)!=r["input_sha256"]:
            raise ValueError("Embedding hash mismatch: "+r["id"])
        if sha(original)!=r["source_record"]["text_sha256"]:
            raise ValueError("Source hash mismatch: "+r["id"])
        # Only nested citation syntax is provisionally excluded. Flat brackets
        # remain reviewable because they can also denote scientific values.
        clean=CITATION.sub("",original)
        # Compare body rather than metadata or inlined figure snippets.
        body=enriched.split("\n\n")[-1] if "\n\n" not in original else None
        # R3 prose may contain multiple paragraphs; remove only known prefix.
        parts=enriched.split("\n\n")
        if parts[0].startswith("title:"):
            parts=parts[1:]
        if parts and parts[0].startswith(("referenced_figure:","referenced_table:")):
            parts=parts[1:]
        body="\n\n".join(parts)
        before=Counter(NUMBER.findall(clean))
        after=Counter(NUMBER.findall(body))
        missing=dict(before-after)
        added=dict(after-before)
        signals={k:sorted(set(m.group() for m in pat.finditer(clean))) for k,pat in PATTERNS.items()}
        absent={k:[v for v in vals if v not in body] for k,vals in signals.items()}
        absent={k:v for k,v in absent.items() if v}
        flags=[]
        if missing: flags.append("numeric_occurrence_missing")
        if absent: flags.append("notation_or_expression_changed")
        if added: flags.append("additional_numeric_context")
        for k,vals in signals.items():
            if vals: counts[k]+=1
        results.append(dict(id=r["id"],kind=r["kind"],signals=signals,
                            missing_numeric_occurrences=missing,additional_numeric_occurrences=added,
                            expressions_not_found_verbatim=absent,flags=flags,
                            source_paths=r["source_record"].get("source_paths",[]),
                            table_path=r["source_record"].get("table_path"),
                            review_status="pending" if flags else "lexical_checks_passed"))
    review=[r for r in results if r["flags"]]
    summary=dict(chunks=len(rows),source_hashes_valid=len(rows),embedding_hashes_valid=len(rows),
                 chunks_by_signal=dict(counts),chunks_with_missing_numbers=sum(bool(r["missing_numeric_occurrences"]) for r in results),
                 chunks_with_changed_expressions=sum(bool(r["expressions_not_found_verbatim"]) for r in results),
                 chunks_with_added_numbers=sum(bool(r["additional_numeric_occurrences"]) for r in results),
                 review_chunks=len(review),semantic_validation="pending",production_approved=0,
                 api_calls=0,database_writes=0,status="numeric_lexical_audit_complete")
    out=a.pilot/"numeric_preservation_audit_v4"
    out.mkdir(exist_ok=True)
    for name,data in (("summary",summary),("all_chunks",results),("review",review)):
        (out/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__=="__main__":
    main()
