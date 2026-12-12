from app.scientific_structure_v3 import reconstruct

def block(page,i,text,kind="body",bbox=None):
    return {"block_id":f"p{page}:b{i}","text":text,"raw_text":text,"type":kind,"bbox":bbox or [30,100,550,130]}

def page(n,blocks):
    return {"page":n,"height":800,"width":600,"blocks":blocks,"reading_order":[b["block_id"] for b in blocks],"layout":"single_or_uncertain"}

def run(*pages):
    return reconstruct({"filename":"sample.pdf","pages":list(pages)})

def test_heading_and_source():
    d=run(page(1,[block(1,0,"Results\nBMPR2 was reduced.")]))
    assert d["sections"][0]["heading"]=="Results"
    p=d["sections"][0]["paragraphs"][0]
    assert p["text"]=="BMPR2 was reduced."
    assert p["sources"][0]["block_id"]=="p1:b0"

def test_repeated_header():
    d=run(*(page(n,[block(n,0,f"Journal {n}",bbox=[30,20,550,30]),block(n,1,"Scientific evidence.")]) for n in range(1,4)))
    assert len(d["excluded"])==3

def test_cross_page():
    d=run(page(1,[block(1,0,"The study found")]),page(2,[block(2,0,"that BMPR2 was reduced.")]))
    p=d["sections"][0]["paragraphs"][0]
    assert len(p["sources"])==2
    assert "cross_page_join_review" in p["flags"]

def test_caption_and_uncertain():
    d=run(page(1,[block(1,0,"Fig 3. Experimental results."),block(1,1,"β1","short_fragment_review")]))
    assert [p["kind"] for p in d["sections"][0]["paragraphs"]]==["caption","review"]
    assert len(d["review"])==1

def test_margin_candidate_retained():
    d=run(page(1,[block(1,0,"n = 12","margin_candidate")]))
    assert not d["excluded"]
    assert d["sections"][0]["paragraphs"][0]["text"]=="n = 12"
