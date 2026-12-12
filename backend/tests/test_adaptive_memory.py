from app.verified_memory import cosine
from app.scientific_qa import answer_sources

def test_identical_vectors():
    assert cosine([1,0],[1,0]) == 1

def test_unrelated_vectors():
    assert cosine([1,0],[0,1]) == 0

def test_invalid_vectors():
    assert cosine([1],[]) == 0
    assert cosine([0],[0]) == 0

def test_empty_sources_abstain_without_model():
    def call(*args):
        raise AssertionError("Model should not be called")
    result = answer_sources("question",[],call,"",lambda *a,**k: None,
                            lambda reason: {"status":"insufficient_evidence","reason":reason})
    assert result["reason"] == "no_sources"
