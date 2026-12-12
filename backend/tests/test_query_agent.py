from app.query_agent import plan_queries, planned_retrieve

def test_original_and_bounded_queries():
    plan = plan_queries("BMPR2 loss", lambda *_: {"queries": ["bmpr2 LOSS", "AKT signaling", "extra"]})
    assert plan["queries"] == ["BMPR2 loss", "AKT signaling"]

def test_invalid_plan_falls_back():
    assert plan_queries("question", lambda *_: {"queries": "bad"})["queries"] == ["question"]

def test_provider_failure_falls_back():
    def fail(*_):
        raise RuntimeError("offline")
    assert plan_queries("question", fail)["fallback"] is True

def test_scoped_retrieval(monkeypatch):
    calls = []
    def fake(q, kb, limit, document_ids):
        calls.append((q, kb, document_ids))
        return [{"_id": q}, {"_id": "shared"}]
    monkeypatch.setattr("app.query_agent.retrieve", fake)
    records = planned_retrieve({"queries": ["a", "b"]}, "kb", document_ids=["doc"])
    assert calls == [("a", "kb", ["doc"]), ("b", "kb", ["doc"])]
    assert {r["_id"] for r in records} == {"a", "b", "shared"}
