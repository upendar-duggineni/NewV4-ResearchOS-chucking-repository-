from app.scientific_qa import quote_matches, assemble

def test_quote_matches_whitespace():
    assert quote_matches("BMPR2 deficiency activates AKT.", "BMPR2 deficiency\n   activates AKT.")

def test_altered_claim_rejected():
    assert not quote_matches("BMPR2 deficiency inhibits AKT.", "BMPR2 deficiency activates AKT.")

def test_empty_quote_rejected():
    assert not quote_matches("", "BMPR2 deficiency activates AKT.")

def test_parent_deduplication():
    c = {"parent_section_id":"p","parent_text":"Evidence","document_id":"d",
         "publication_title":"Title","filename":"test.pdf","page_start":13}
    assert len(assemble([c,c])) == 1
