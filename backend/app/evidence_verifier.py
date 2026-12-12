import re

def normalize(s):
    return re.sub(r"\s+", " ", s).strip()

def verify_quote(evidence, pages):
    quote = normalize(evidence.get("quote", ""))
    return bool(quote) and any(
        p["document_id"] == evidence.get("document_id")
        and p["locator"] == evidence.get("locator")
        and quote in normalize(p["text"]) for p in pages
    )
