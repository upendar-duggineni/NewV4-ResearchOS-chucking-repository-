import argparse
import hashlib
import json
from pathlib import Path
from collections import Counter
import re

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--catalog", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    rows = json.loads(a.catalog.read_text(encoding="utf-8-sig"))
    if not isinstance(rows, list):
        raise ValueError("Expected unified catalog list")
    issues, review = [], []
    ids, sources, kinds = Counter(), Counter(), Counter()
    for r in rows:
        cid = r["id"]
        ids[cid] += 1
        kind = r["kind"]
        kinds[kind] += 1
        t = r["text"]
        s = r.get("source_record", {})
        sources[(r.get("document"), kind, r.get("source_record_id"))] += 1
        errors = []
        if not t.strip():
            errors.append("empty_text")
        if hashlib.sha256(t.encode("utf-8")).hexdigest() != r.get("text_sha256"):
            errors.append("text_hash_mismatch")
        if not r.get("document") or not r.get("source_record_id") or not s:
            errors.append("missing_source_record")
        if s.get("id") != r.get("source_record_id"):
            errors.append("source_id_mismatch")
        if r.get("embed_candidate") is not False:
            errors.append("unexpected_embedding_eligibility")
        e = r.get("embedding_text_candidate", "")
        if not isinstance(e, str) or not e.strip():
            errors.append("empty_embedding_candidate")
        if kind == "scientific_prose" and s.get("text") != t:
            errors.append("prose_source_text_mismatch")
        if kind == "scientific_prose" and not s.get("source_paths"):
            errors.append("missing_prose_paths")
        flags = []
        if kind == "scientific_prose" and not 40 <= len(t.split()) <= s.get("preferred_max_words",260):
            flags.append("prose_size_review")
        if re.search(r"\d", t):
            flags.append("numeric_semantics_review")
        if re.search(r"\b(?:not|without|limited|may|might|preclinical|in vitro|in vivo)\b", t):
            flags.append("qualifier_review")
        if kind != "scientific_prose":
            flags.append("object_context_review")
        if errors:
            issues.append({"id":cid,"errors":errors})
        review.append({"id":cid,"kind":kind,"flags":flags,"semantic_status":"not_validated","embed_candidate":False})
    for cid,n in ids.items():
        if n>1:
            issues.append({"id":cid,"errors":["duplicate_id"]})
    for key,n in sources.items():
        if n>1:
            issues.append({"source":key,"errors":["repeated_source_record"]})
    a.output.mkdir(parents=True,exist_ok=False)
    summary = {"records":len(rows),"documents":len({r.get("document") for r in rows}),"kinds":dict(kinds),"issues":issues,"review_flags":dict(Counter(f for r in review for f in r["flags"])),"semantic_review_pending":len(review),"embedding_approved":0,"status":"catalog_checks_passed" if not issues else "review_required","limitations":["Catalog consistency only; raw XML/PDF preservation and semantic correctness not independently verified","No automatic deletion or embedding approval"]}
    for name,obj in [("summary",summary),("review",review)]:
        (a.output/(name+".json")).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,indent=2))
if __name__ == "__main__":
    main()
