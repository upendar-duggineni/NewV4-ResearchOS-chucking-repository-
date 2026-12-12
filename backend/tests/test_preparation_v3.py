from app.scientific_preparation_v3 import prepare, coverage
from app.scientific_chunking_v3 import build_chunks

def p(text,kind="body",page=1):
    return {"text":text,"kind":kind,"sources":[{"page":page,"block_id":f"p{page}:{kind}","bbox":[0,0,10,10]}],"flags":[]}

def doc(*paragraphs,heading="Results"):
    return {"filename":"test.pdf","sections":[{"heading":heading,"paragraphs":list(paragraphs)}]}

BODY="The investigators measured endothelial cell responses in the experimental group after treatment."

def test_recover_measurement():
    d=prepare(doc(p(BODY),p("n = 12","review")))
    assert d["preparation"]["recovered_fragments"]==1
    assert not build_chunks(d)["deferred"]

def test_isolated_fragment():
    d=prepare(doc(p("n = 12","review")))
    assert d["preparation"]["recovered_fragments"]==0

def test_other_page():
    d=prepare(doc(p(BODY),p("n = 12","review",2)))
    assert d["preparation"]["recovered_fragments"]==0

def test_word_balance():
    d=prepare(doc(p(BODY),p("A","review")))
    r=coverage(d,build_chunks(d))
    assert r["word_balance"]==0
    assert r["deferred_by_reason"]["uncertain_fragment"]["words"]==1
