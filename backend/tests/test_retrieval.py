from app.retrieval import fuse

def test_fusion_rewards_agreement():
    a,b,c = [{"_id":x} for x in "abc"]
    result = fuse([a,b],[c,b])
    assert result[0]["_id"]=="b"
    assert len(result)==3

def test_empty():
    assert fuse([],[])==[]

def test_duplicate_does_not_add_score():
    a={"_id":"a"}
    assert fuse([a,a])==fuse([a])
