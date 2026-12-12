from app.evidence_verifier import verify_quote
def test_quote():
    pages=[{"document_id":"a","locator":"1","text":"Blood pressure\n regulation"}]
    assert verify_quote({"document_id":"a","locator":"1","quote":"Blood pressure regulation"},pages)
    assert not verify_quote({"document_id":"a","locator":"2","quote":"Blood pressure regulation"},pages)
