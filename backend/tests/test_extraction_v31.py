from app.scientific_extraction_v31 import normalize, refine

def test_normalization():
    assert normalize("ﬁnding  p < 10⁻⁸") == "finding p < 10⁻⁸"

def test_refinement():
    texts = ["Received: 17 August 2021", "Results\nBMPR2 expression decreased.", "PITX2"]
    blocks = [dict(block_id=str(i),bbox=[40,100+i*30,240,120+i*30],text=t,type="body") for i,t in enumerate(texts)]
    result = refine({"pages":[dict(height=800,width=600,blocks=blocks,flags=[])]})
    p = result["pages"][0]
    assert p["excluded_block_ids"] == ["0"]
    assert p["blocks"][0]["raw_text"] == texts[0]
    assert p["blocks"][1]["type"] == "heading_body"
    assert "PITX2" in p["text"]
    assert "Received:" not in p["text"]
