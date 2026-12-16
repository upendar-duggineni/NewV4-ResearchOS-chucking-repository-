from pathlib import Path
from dotenv import dotenv_values
from pymongo import MongoClient
from pymongo.operations import SearchIndexModel

def main():
    cfg = dotenv_values(Path(__file__).resolve().parents[1]/".env")
    db = MongoClient(cfg["MONGO_URI"])[cfg.get("MONGO_DB") or "researchos"]
    dims = int(cfg.get("EMBEDDING_DIMENSIONS") or 768)
    definitions = [
        SearchIndexModel(name="researchos_v2_vector_index",type="vectorSearch",definition={"fields":[
            {"type":"vector","path":"embedding","numDimensions":dims,"similarity":"cosine"},
            *[{"type":"filter","path":p} for p in ("knowledge_base_id","document_id","status","embedding_model","chunking_version")]]}),
        SearchIndexModel(name="researchos_v2_keyword_index",definition={"mappings":{"dynamic":False,"fields":{
            "text":{"type":"string","analyzer":"lucene.standard"},
            "embedding_text":{"type":"string","analyzer":"lucene.standard"},
            **{p:{"type":"token"} for p in ("knowledge_base_id","document_id","status","embedding_model","chunking_version")}
        }}})
    ]
    existing = {x["name"]:x for x in db.chunks_v2.list_search_indexes()}
    for name, definition in zip(("researchos_v2_vector_index","researchos_v2_keyword_index"),definitions):
        if name not in existing:
            print("Creating",db.chunks_v2.create_search_index(definition))
        else:
            print("Existing",name,"status",existing[name].get("status"),"queryable",existing[name].get("queryable"))
            print("Verify existing definition matches required filters before testing.")
    print("Wait until both indexes are READY and queryable in Atlas.")

if __name__=="__main__": main()
