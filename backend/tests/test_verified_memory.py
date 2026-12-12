from types import SimpleNamespace
from app.verified_memory import resolve, digest

class Collection:
    def __init__(self, record):
        self.record = record
    def find_one(self, query):
        if self.record and all(self.record.get(k)==v for k,v in query.items()):
            return self.record
        return None

def fixture():
    text = "BMPR2 silencing significantly activated AKT."
    pub = {"_id":"doc","knowledge_base_id":"kb","status":"ready","chunking_version":"research-v1",
           "file_hash":"hash","filename":"paper.pdf"}
    section = {"_id":"section","document_id":"doc","knowledge_base_id":"kb","text":text,"page_start":2}
    entry = {"knowledge_base_id":"kb","document_id":"doc","source_id":"section",
             "file_hash":"hash","source_hash":digest(text),"quote":text}
    return SimpleNamespace(publications=Collection(pub),sections=Collection(section)),entry

def test_valid_memory_resolves_original():
    db, entry = fixture()
    assert resolve(db,entry,"kb")["page"] == 2

def test_wrong_knowledge_base():
    db, entry = fixture()
    assert resolve(db,entry,"other") is None

def test_document_filter():
    db, entry = fixture()
    assert resolve(db,entry,"kb",[]) is None

def test_changed_source():
    db, entry = fixture()
    db.sections.record["text"] += " Changed."
    assert resolve(db,entry,"kb") is None

def test_removed_publication():
    db, entry = fixture()
    db.publications.record = None
    assert resolve(db,entry,"kb") is None

def test_fabricated_quote():
    db, entry = fixture()
    entry["quote"] = "A fabricated scientific quotation."
    assert resolve(db,entry,"kb") is None
