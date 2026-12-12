from app.scientific_extraction_v3 import order_blocks, classify, overlap, extract_pdf
import fitz

def block(x,y,text):
    return {"bbox":[x,y,x+200,y+20],"text":text}

def test_column_order():
    blocks=[block(320,100,"R1"),block(40,100,"L1"),block(320,140,"R2"),block(40,140,"L2")]
    ordered,layout=order_blocks(blocks,600)
    assert layout=="two_column_candidate"
    assert [b["text"] for b in ordered]==["L1","L2","R1","R2"]

def test_single_column():
    ordered,layout=order_blocks([block(40,140,"second"),block(40,100,"first")],600)
    assert [b["text"] for b in ordered]==["first","second"]
    assert layout=="single_or_uncertain"

def test_classification():
    assert classify("Figure 1. Experimental results")=="caption"
    assert classify("3. Results")=="heading"
    assert classify("BMPR2 expression decreased.")=="body"

def test_overlap():
    assert overlap([0,0,10,10],[0,0,10,10])==1
    assert overlap([0,0,10,10],[20,20,30,30])==0

def test_pdf_source_mapping(tmp_path):
    path=tmp_path/"sample.pdf"
    with fitz.open() as doc:
        p=doc.new_page()
        p.insert_text((50,70),"BMPR2 expression decreased.")
        doc.save(path)
    result=extract_pdf(path)
    page=result["pages"][0]
    assert page["page"]==1
    assert "BMPR2 expression decreased." in page["text"]
    assert len(page["blocks"][0]["bbox"])==4
