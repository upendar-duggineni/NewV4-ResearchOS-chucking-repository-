import json
from .llm import ask
from .evidence_verifier import verify_quote

def answer(question, pages):
    if not pages:
        return {"status":"insufficient_evidence","claims":[]}
    reform = ask("Preserve the original question's scope and uncertainty. Expand abbreviations and suggest scientific synonyms without answering. Return JSON with reformulated and synonyms. Question: "+json.dumps(question))
    query = json.dumps({"original":question,"alternatives":reform})
    def analyze(corpus):
        return ask("Answer the original question using only the supplied corpus. Alternatives are hints, not replacements. Report conflicting findings and preserve numerical values and qualifications. Return JSON {claims:[{text:string,evidence:[{document_id:string,locator:string,quote:string}]}]}. Quotes must be verbatim. Return empty claims if unsupported. Query: "+query+" Corpus: "+json.dumps(corpus))
    def validate(result, corpus):
        accepted=[]
        for claim in result.get("claims",[]):
            evidence=claim.get("evidence",[])
            if not evidence or not all(verify_quote(e,corpus) for e in evidence):
                continue
            verdict=ask("Does the quoted evidence fully support the claim, including scope, numbers and causal language? Return JSON {supported:boolean}. "+json.dumps(claim))
            if verdict.get("supported") is True:
                accepted.append(claim)
        return accepted
    try:
        claims=validate(analyze(pages),pages)
    except ValueError as exc:
        if "token budget" not in str(exc): raise
        claims=[]
    if not claims:
        candidates=[]
        for doc_id in sorted({p["document_id"] for p in pages}):
            subset=[p for p in pages if p["document_id"]==doc_id]
            candidates.extend(validate(analyze(subset),subset))
        if candidates:
            claims=validate(ask("Combine these supported claims to answer the original question. Preserve conflicts and exact evidence objects. Return JSON {claims:[{text:string,evidence:[{document_id:string,locator:string,quote:string}]}]}. "+query+" Candidates: "+json.dumps(candidates)),pages)
    return {"status":"supported" if claims else "insufficient_evidence","claims":claims,"query":reform}
