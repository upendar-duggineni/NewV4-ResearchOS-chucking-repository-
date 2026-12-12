from app.scientific_qa import verify_or_repair

QUOTE = "BMPR2 silencing significantly activated AKT."
SOURCE = {"text": QUOTE + " Other source context."}

def run(call, claim=QUOTE, quote=QUOTE):
    return verify_or_repair("What happens to AKT?", claim, quote, SOURCE,
                            call, "", lambda *a, **k: None)

def test_verifier_receives_only_quote():
    def call(instruction, data):
        assert set(data) == {"question", "claim", "quote"}
        return {"supported": True}
    assert run(call)["claim"] == QUOTE

def test_repair_and_reverify():
    calls = []
    def call(instruction, data):
        calls.append(data)
        if len(calls) == 1:
            return {"supported": False, "reason": "population absent"}
        if len(calls) == 2:
            return {"claim": QUOTE, "quote": QUOTE}
        return {"supported": True}
    assert run(call, claim=QUOTE + " In mice.")["claim"] == QUOTE
    assert len(calls) == 3
    assert "source" not in calls[-1]

def test_repair_is_bounded():
    calls = []
    def call(instruction, data):
        calls.append(data)
        if "source" in data:
            return {"claim": QUOTE, "quote": QUOTE}
        return {"supported": False}
    assert run(call) is None
    assert len(calls) == 3

def test_fabricated_quote_cannot_pass():
    def call(instruction, data):
        assert "source" in data
        return {"claim": QUOTE, "quote": "Fabricated quotation not present."}
    assert run(call, quote="Fabricated quotation not present.") is None
