"""Experimental shared KB memory; never use generated claims as source text."""
import hashlib
import math
from datetime import datetime, timezone
from google import genai
from google.genai import types
from pymongo import MongoClient

VERSION = "quote-only-v1"
INDEX = "researchos_memory_vector_index"

def norm(text):
    return " ".join(text.split())

def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()

def resolve(db, entry, kb, document_ids=None):
    doc = entry["document_id"]
    if entry.get("knowledge_base_id") != kb or (document_ids is not None and doc not in document_ids):
        return None
    pub = db.publications.find_one({"_id":doc,"knowledge_base_id":kb,"status":"ready",
        "chunking_version":"research-v1"})
    if not pub or pub.get("file_hash") != entry.get("file_hash"):
        return None
    section = db.sections.find_one({"_id":entry["source_id"],"document_id":doc,"knowledge_base_id":kb})
    if not section or digest(section["text"]) != entry.get("source_hash"):
        return None
    quote = norm(entry["quote"])
    if len(quote)<20 or quote not in norm(section["text"]):
        return None
    return {"id":section["_id"],"text":section["text"],"document_id":doc,
            "title":pub.get("title"),"filename":pub["filename"],"page":section["page_start"]}

def cosine(a,b):
    if len(a)!=len(b) or not a: return 0.0
    denominator = math.sqrt(sum(x*x for x in a)*sum(x*x for x in b))
    return sum(x*y for x,y in zip(a,b))/denominator if denominator else 0.0

class VerifiedMemory:
    def __init__(self, cfg):
        self.cfg = cfg
        self.model = cfg.get("GEMINI_EMBEDDING_MODEL") or "gemini-embedding-2"
        self.dims = int(cfg.get("EMBEDDING_DIMENSIONS") or 768)
        self.client = MongoClient(cfg["MONGO_URI"],serverSelectionTimeoutMS=10000)
        self.db = self.client[cfg.get("MONGO_DB") or "researchos"]
        self.ai = genai.Client(api_key=cfg["GEMINI_API_KEY"])

    def close(self):
        self.client.close()

    def embed(self, text):
        result = self.ai.models.embed_content(model=self.model,contents=text,
            config=types.EmbedContentConfig(output_dimensionality=self.dims))
        vector = list(result.embeddings[0].values)
        if len(vector)!=self.dims or not all(math.isfinite(x) for x in vector) or not any(vector):
            raise ValueError("Invalid memory embedding")
        return vector

    def search(self, question, kb, document_ids=None):
        scope = {"knowledge_base_id":kb,"verification_version":VERSION,"embedding_model":self.model}
        if document_ids is not None:
            scope["document_id"] = {"$in":document_ids}
        entries = self.db.verified_knowledge.aggregate([
            {"$vectorSearch":{"index":INDEX,"path":"embedding","queryVector":self.embed(question),
                "numCandidates":100,"limit":8,"filter":scope}},
            {"$match":dict(scope,embedding_dimensions=self.dims)},{"$project":{"embedding":0}}])
        sources = {}
        for entry in entries:
            source = resolve(self.db,entry,kb,document_ids)
            if source:
                sources.setdefault(source["id"],source)
        return list(sources.values())[:4]

    def store(self, claims, kb, document_ids=None, equivalent=None):
        count = 0
        for c in claims:
            doc = c["citation"]["document_id"]
            if document_ids is not None and doc not in document_ids:
                continue
            pub = self.db.publications.find_one({"_id":doc,"knowledge_base_id":kb,"status":"ready",
                "chunking_version":"research-v1"})
            section = self.db.sections.find_one({"_id":c["source_id"],"document_id":doc,"knowledge_base_id":kb})
            if not pub or not pub.get("file_hash") or not section:
                continue
            entry = {"knowledge_base_id":kb,"document_id":doc,"source_id":c["source_id"],
                "file_hash":pub["file_hash"],"source_hash":digest(section["text"]),
                "claim":c["claim"],"quote":c["quote"],"verification_version":VERSION,
                "embedding_model":self.model,"embedding_dimensions":self.dims}
            source = resolve(self.db,entry,kb,document_ids)
            if not source:
                continue
            key = digest(repr((kb,doc,c["source_id"],entry["source_hash"],norm(c["claim"]),norm(c["quote"]),VERSION,self.model,self.dims)))
            if self.db.verified_knowledge.find_one({"_id":key},{"_id":1}):
                continue
            vector = self.embed(c["claim"])
            if equivalent is not None:
                candidates = self.db.verified_knowledge.find({k:entry[k] for k in ("knowledge_base_id","document_id","source_id","source_hash","verification_version","embedding_model","embedding_dimensions")}).limit(30)
                duplicate = False
                for old in candidates:
                    if norm(old["quote"]) != norm(entry["quote"]): continue
                    if cosine(vector,old.get("embedding",[])) >= 0.95 and equivalent(entry["claim"],old["claim"],entry["quote"]):
                        duplicate = True
                        break
                if duplicate: continue
            entry.update(embedding=vector,citation={k:source[k] for k in ("document_id","title","filename","page")},
                         created_at=datetime.now(timezone.utc))
            result = self.db.verified_knowledge.update_one({"_id":key},{"$setOnInsert":entry},upsert=True)
            count += int(result.upserted_id is not None)
        return count
