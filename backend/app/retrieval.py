from pathlib import Path
from dotenv import dotenv_values
from google import genai
from google.genai import types
from pymongo import MongoClient

def fuse(*rankings):
    scores, records = {}, {}
    for ranking in rankings:
        seen = set()
        for rank, record in enumerate(ranking,1):
            key = record["_id"]
            if key in seen: continue
            seen.add(key)
            records[key] = record
            scores[key] = scores.get(key,0)+1/(60+rank)
    return [dict(records[k],rrf_score=scores[k]) for k in sorted(scores,key=lambda k:(-scores[k],k))]

def retrieve(question, knowledge_base_id, limit=8, document_ids=None):
    if not question.strip() or not knowledge_base_id or not 1<=limit<=30:
        raise ValueError("Invalid retrieval request")
    cfg = dotenv_values(Path(__file__).resolve().parents[1]/".env")
    model = cfg.get("GEMINI_EMBEDDING_MODEL") or "gemini-embedding-2"
    dims = int(cfg.get("EMBEDDING_DIMENSIONS") or 768)
    with MongoClient(cfg["MONGO_URI"],serverSelectionTimeoutMS=10000) as client:
        db = client[cfg.get("MONGO_DB") or "researchos"]
        scope = {"knowledge_base_id":knowledge_base_id,"status":"ready","embedding_model":model,"chunking_version":"research-v2"}
        pub_filter = dict(scope,embedding_dimensions=dims)
        if document_ids is not None:
            pub_filter["_id"] = {"$in":document_ids}
        pubs = {p["_id"]:p for p in db.publications_v2.find(pub_filter)}
        if not pubs: return []
        scope["document_id"] = {"$in":list(pubs)}
        ai = genai.Client(api_key=cfg["GEMINI_API_KEY"])
        response = ai.models.embed_content(model=model,contents=question,
            config=types.EmbedContentConfig(output_dimensionality=dims))
        vector = list(response.embeddings[0].values)
        if len(vector)!=dims: raise ValueError("Embedding dimension mismatch")
        k = max(30,limit*3)
        projection = {"embedding":0,"embedding_text":0}
        dense = list(db.chunks_v2.aggregate([
            {"$vectorSearch":{"index":"researchos_v2_vector_index","path":"embedding","queryVector":vector,
                "numCandidates":k*20,"limit":k,"filter":scope}},
            {"$match":scope},{"$project":projection}]))
        filters = [{"equals":{"path":p,"value":v}} for p,v in scope.items() if p!="document_id"]
        filters.append({"in":{"path":"document_id","value":list(pubs)}})
        lexical = list(db.chunks_v2.aggregate([
            {"$search":{"index":"researchos_v2_keyword_index","compound":{"filter":filters,
                "must":[{"text":{"query":question,"path":["text","embedding_text"]}}]}}},
            {"$match":scope},{"$limit":k},{"$project":projection}]))
        result = []
        seen_parents = set()
        for c in fuse(dense,lexical):
            if c['parent_section_id'] in seen_parents: continue
            seen_parents.add(c['parent_section_id'])
            if len(result) >= limit: break
            parent = db.sections_v2.find_one({"_id":c["parent_section_id"],"document_id":c["document_id"],"knowledge_base_id":knowledge_base_id})
            c["parent_text"] = parent["text"] if parent else c["text"]
            c["publication_title"] = pubs[c["document_id"]].get("title")
            c["filename"] = pubs[c["document_id"]]["filename"]
            result.append(c)
        return result
