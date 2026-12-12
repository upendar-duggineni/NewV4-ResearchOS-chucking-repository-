"""V3 S3 processing core: single chunker, figure + table assets persisted."""
import hashlib
import math
from contextlib import closing
from pathlib import Path
import boto3
from bson.binary import Binary, BinaryVectorDtype
from google import genai
from google.genai import types
from app.scientific_extraction_v31 import extract_pdf
from app.scientific_structure_v3 import reconstruct, merge_tables
from app.scientific_preparation_v3 import prepare
from app.scientific_tables_v3 import extract_tables
from app.scientific_chunking_v3 import build_chunks, VERSION
from app.chunk_quality_v3 import validate, estimate
from app.storage_budget import check_budget


def _figure_assets(parents):
    seen, out = set(), []
    for p in parents:
        for a in p.get("assets", []) or []:
            if a.get("kind") != "image" or a["asset_id"] in seen:
                continue
            seen.add(a["asset_id"])
            out.append(a)
    return out


def _upload_image(cfg, record, asset):
    """Upload an image asset to S3; return the storage key without mutating asset."""
    key = f"figures/{record['_id']}/{asset['sha256']}"
    opts = {"region_name": cfg.get("AWS_REGION") or "ap-south-1"}
    for env, arg in [
        ("AWS_ACCESS_KEY_ID", "aws_access_key_id"),
        ("AWS_SECRET_ACCESS_KEY", "aws_secret_access_key"),
        ("AWS_SESSION_TOKEN", "aws_session_token"),
    ]:
        if cfg.get(env):
            opts[arg] = cfg[env]
    with closing(boto3.client("s3", **opts)) as s3:
        s3.put_object(
            Bucket=record["bucket"],
            Key=key,
            Body=asset["data"],
            ContentType=asset["mime"],
        )
    return key


def _strip_bytes(obj):
    out = dict(obj)
    assets = out.get("assets")
    if assets:
        out["assets"] = [{k: v for k, v in a.items() if k != "data"} for a in assets]
    return out


def ingest(db, cfg, path, record, doc, kb, progress):
    digest = record["file_hash"]
    extracted = extract_pdf(path)
    table_sections, table_warnings = [], []
    try:
        table_sections, table_warnings = extract_tables(path)
    except Exception as exc:
        table_warnings = [{"reason": f"table extraction failed: {exc}"}]
    structured = merge_tables(reconstruct(extracted), table_sections)
    result = build_chunks(prepare(structured), doc)
    errors = validate(result)
    if errors or not result["chunks"]:
        raise ValueError(errors or "No extractable evidence")

    model = cfg.get("GEMINI_EMBEDDING_MODEL", "gemini-embedding-2")
    dims = 768
    if int(cfg.get("EMBEDDING_DIMENSIONS", "768")) != dims:
        raise ValueError("V3 production requires 768 dimensions")

    meta = extracted.get("metadata") or {}
    title = meta.get("title") or Path(record["filename"]).stem
    scope = {"document_id": doc, "knowledge_base_id": kb}

    figure_assets = _figure_assets(result["parents"])
    pub = {
        "_id": doc, **scope,
        "filename": record["filename"], "title": title,
        "authors": meta.get("author"),
        "file_hash": digest,
        "pages": len(extracted["pages"]),
        "chunking_version": result["version"],
        "embedding_model": model, "embedding_dimensions": dims,
        "status": "processing",
        "storage_provider": "s3",
        "bucket": record["bucket"],
        "storage_key": record["storage_key"],
        "figure_count": len(figure_assets),
        "table_warnings": table_warnings,
    }
    budget_result = {
        "parents": [_strip_bytes(p) for p in result["parents"]],
        "chunks": [_strip_bytes(c) for c in result["chunks"]],
        "deferred": [_strip_bytes(p) for p in result["deferred"]],
    }
    check_budget(db, cfg, budget_result, scope, pub)
    db.publications_v3.replace_one({"_id": doc}, pub, upsert=True)
    progress(processing_status="embedding", total_chunks=len(result["chunks"]))

    ai = None
    try:
        for asset in figure_assets:
            key = _upload_image(cfg, record, asset)
            asset_doc = {k: v for k, v in asset.items() if k != "data"}
            asset_doc.update({
                "_id": asset["asset_id"],
                **scope,
                "bucket": record["bucket"],
                "storage_key": key,
                "chunking_version": result["version"],
            })
            db.figures_v3.replace_one({"_id": asset["asset_id"]}, asset_doc, upsert=True)

        ai = genai.Client(api_key=cfg["GEMINI_API_KEY"])
        for parent in result["parents"]:
            doc_record = dict(_strip_bytes(parent), **scope, _id=parent["id"])
            db.sections_v3.replace_one({"_id": parent["id"]}, doc_record, upsert=True)
        for i, item in enumerate(result["deferred"]):
            key = f"{doc}:deferred:{i}"
            db.deferred_v3.replace_one(
                {"_id": key},
                dict(_strip_bytes(item), **scope, _id=key),
                upsert=True,
            )
        for i, c in enumerate(result["chunks"], 1):
            clean_c = _strip_bytes(c)
            prompt = _embedding_prompt(title, clean_c)
            fingerprint = hashlib.sha256(prompt.encode()).hexdigest()
            prev = db.chunks_v3.find_one({
                "_id": c["id"],
                "embedding_model": model,
                "embedding_dimensions": dims,
                "embedding_hash": fingerprint,
            })
            vector = prev.get("embedding") if prev else None
            if not isinstance(vector, Binary):
                vector = None
            else:
                try:
                    decoded = vector.as_vector()
                    if (decoded.dtype != BinaryVectorDtype.FLOAT32
                            or len(decoded.data) != dims
                            or not all(math.isfinite(x) for x in decoded.data)
                            or not any(decoded.data)):
                        vector = None
                except Exception:
                    vector = None
            if vector is None:
                response = ai.models.embed_content(
                    model=model, contents=prompt,
                    config=types.EmbedContentConfig(output_dimensionality=dims),
                )
                values = list(response.embeddings[0].values)
                if (len(values) != dims
                        or not all(math.isfinite(x) for x in values)
                        or not any(values)):
                    raise ValueError("Invalid embedding")
                vector = Binary.from_vector(values, BinaryVectorDtype.FLOAT32)
            db.chunks_v3.replace_one(
                {"_id": c["id"]},
                dict(clean_c, **scope, _id=c["id"],
                     embedding=vector, embedding_hash=fingerprint,
                     embedding_model=model, embedding_dimensions=dims,
                     status="ready"),
                upsert=True,
            )
            if i % 10 == 0 or i == len(result["chunks"]):
                progress(embedded_chunks=i)

        for name, ids in [
            ("chunks_v3", [c["id"] for c in result["chunks"]]),
            ("sections_v3", [p["id"] for p in result["parents"]]),
            ("deferred_v3", [f"{doc}:deferred:{i}" for i in range(len(result["deferred"]))]),
            ("figures_v3", [a["asset_id"] for a in figure_assets]),
        ]:
            db[name].delete_many(dict(scope, _id={"$nin": ids}))

        db.publications_v3.update_one(
            {"_id": doc},
            {"$set": {"status": "ready",
                      "chunk_count": len(result["chunks"]),
                      "parent_count": len(result["parents"]),
                      "deferred_count": len(result["deferred"]),
                      "storage_estimate": estimate(result)}},
        )
        progress(processing_status="ready", embedded_chunks=len(result["chunks"]))
    except Exception:
        db.publications_v3.update_one({"_id": doc}, {"$set": {"status": "failed"}})
        raise
    finally:
        if ai is not None:
            ai.close()


def _embedding_prompt(title, chunk):
    """Scientific-rich prompt: title, section, kind, measurements, text."""
    pieces = [f"Title: {title}", f"Section: {chunk.get('section', 'Unclassified')}",
              f"Kind: {chunk.get('kind', 'child')}"]
    measurements = chunk.get("measurements")
    if measurements:
        pieces.append("Measurements: " + "; ".join(measurements))
    assets = chunk.get("assets") or []
    headers = []
    for a in assets:
        if a.get("kind") == "table_row" and a.get("headers"):
            headers.extend(a["headers"])
        elif a.get("kind") == "image":
            pieces.append(f"Figure asset: page {a['page']}")
    if headers:
        pieces.append("Table columns: " + "; ".join(dict.fromkeys(headers)))
    pieces.append(chunk["text"])
    return "\n".join(pieces)
