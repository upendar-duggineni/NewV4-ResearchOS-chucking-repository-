"""Production scientific chunker: evidence-coherent passages with figure/table assets.

One version, one mode. Every prose chunk ends on a sentence boundary and never
splits a claim-carrying sentence. Figures and tables are first-class chunks that
carry asset references (image bytes, structured table rows) alongside the caption
text so downstream retrieval can surface them as scientific evidence.
"""
import hashlib
import re

VERSION = "research-v3.1-production"

NON_EVIDENCE = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+)?"
    r"(?:references|bibliography|acknowledg(?:e)?ments|data availability|conflicts? of interest|funding)$",
    re.I,
)

CLAIM_SIGNAL = re.compile(
    r"\b(?:significantly|associated with|increased|decreased|inhibited|reduced|"
    r"knockdown|hazard ratio|odds ratio|confidence interval|patients?|participants?|"
    r"mortality|survival|randomized|placebo|phosphorylation|expression|signaling|"
    r"activation|inhibition|dose|treatment|controls?|mechanism|fold change|"
    r"relative risk|sample size|efficacy|incidence|prevalence|cohort)\b"
    r"|\b[np]\s*[=<>≤≥]\s*\d"
    r"|\bp\s*[<=>]\s*0?\.\d+"
    r"|\d\s*(?:%|mmHg|mg|μg|µg|nM|mM|ng|hours?|days?|weeks?|months?|years?)\b",
    re.I,
)

MEASUREMENT = re.compile(
    r"\b[np]\s*[=<>≤≥]\s*\d[\d.,]*"
    r"|\bp\s*[<=>]\s*0?\.\d+"
    r"|\b\d+(?:\.\d+)?\s*%"
    r"|\b\d+(?:\.\d+)?\s*(?:mmHg|mg|μg|µg|nM|mM|ng|hours?|days?|weeks?|fold)\b"
    r"|\b(?:hazard|odds|relative)\s+(?:ratio|risk)\s*[:=]?\s*\d[\d.,]*"
    r"|\b\d+(?:\.\d+)?\s*(?:to|-|–)\s*\d+(?:\.\d+)?\s*(?:%|mmHg|mg|fold)?",
    re.I,
)

SENTENCE_END = re.compile(r"[.!?][)\]\"'”]?$")

PARENT_TARGET, PARENT_MAX, PARENT_MIN = 750, 1000, 400
CHILD_TARGET, CHILD_MAX, CHILD_MIN = 180, 240, 110
MICRO_TARGET, MICRO_MAX, MICRO_MIN = 75, 110, 40


def _tokens(text):
    return list(re.finditer(r"\S+", text))


def spans(text, target, maximum, minimum):
    """Sentence-aligned word windows; never discard a tail or split mid-claim."""
    words = _tokens(text)
    i = 0
    while i < len(words):
        remaining = len(words) - i
        if remaining <= maximum:
            yield words[i].start(), words[-1].end()
            return
        cap = min(i + maximum, len(words))
        floor = max(i + minimum, i + 1)
        candidates = [
            j for j in range(floor, cap + 1)
            if SENTENCE_END.search(words[j - 1].group())
        ]
        if candidates:
            end = min(candidates, key=lambda j: abs(j - (i + target)))
        else:
            # No sentence end in range: fall back to target, preferring to cut
            # just outside a claim-carrying stretch rather than inside one.
            end = min(i + target, cap)
            probe_start = max(end - minimum, i + 1)
            if CLAIM_SIGNAL.search(text[words[probe_start - 1].start():words[end - 1].end()]):
                end = cap
        yield words[i].start(), words[end - 1].end()
        i = end


def _collect_runs(paragraphs, deferred, section_heading):
    """Group paragraphs into coherent runs; keep figures/tables atomic."""
    runs, run = [], []
    for i, p in enumerate(paragraphs):
        kind = p["kind"]
        if kind == "review":
            deferred.append(dict(p, reason="uncertain_fragment", section=section_heading))
            following = paragraphs[i + 1] if i + 1 < len(paragraphs) else None
            pages = lambda q: {s["page"] for s in q["sources"]}
            bridge = (
                run and following and following["kind"] == "body"
                and len(p["text"].split()) <= 3
                and not re.search(r"\d|[=<>%≤≥]", p["text"])
                and bool(pages(run[-1]) & pages(p) & pages(following))
                and sum(len(q["text"].split()) for q in run) < 120
            )
            if bridge:
                run[-1] = dict(
                    run[-1],
                    flags=sorted(set(run[-1].get("flags", []) + ["deferred_gap_review"])),
                )
            elif run:
                runs.append(run)
                run = []
        elif kind in {"caption", "table", "figure"}:
            if run:
                runs.append(run)
                run = []
            runs.append([p])
        else:
            run.append(p)
    if run:
        runs.append(run)
    return runs


def _provenance(mapping, lo, hi):
    """Collect source block_ids, assets and flags for span lo..hi."""
    refs, assets, flags = {}, {}, set()
    for a, b, sources, pf, pa in mapping:
        if a < hi and b > lo:
            flags.update(pf)
            for s in sources:
                refs[s["block_id"]] = {k: s[k] for k in ("page", "block_id", "bbox")}
            for asset in pa:
                assets[asset["asset_id"]] = asset
    return list(refs.values()), sorted(flags), list(assets.values())


def _measurements(text):
    return sorted({m.group().strip() for m in MEASUREMENT.finditer(text)})


def _atomic_chunk(pid, run, text, document_id, heading):
    """Emit one parent + one typed child for a figure/table/caption run."""
    kind = run[0]["kind"]
    sources = [
        {k: s[k] for k in ("page", "block_id", "bbox")}
        for s in run[0]["sources"]
    ]
    assets = list(run[0].get("assets", []))
    flags = sorted(run[0].get("flags", []))
    parent = {
        "id": pid,
        "document_id": document_id,
        "section": heading,
        "text": text,
        "sources": sources,
        "assets": assets,
        "flags": flags,
        "kind_hint": kind,
        "version": VERSION,
    }
    chunk = {
        "id": f"{pid}:{kind}:0:{len(text)}",
        "parent_id": pid,
        "document_id": document_id,
        "section": heading,
        "kind": kind,
        "text": text,
        "start": 0,
        "end": len(text),
        "sources": sources,
        "assets": assets,
        "flags": flags,
        "measurements": _measurements(text),
        "table_schema": run[0].get("table_schema"),
        "version": VERSION,
    }
    return parent, chunk


def build_chunks(document, document_id=None):
    """Produce evidence-coherent hierarchical chunks with figure/table assets."""
    if document_id is None:
        document_id = hashlib.sha256(document["filename"].encode()).hexdigest()
    parents, chunks, deferred = [], [], []
    for si, section in enumerate(document["sections"]):
        heading = section["heading"]
        if NON_EVIDENCE.fullmatch(heading):
            deferred.extend(
                dict(p, reason="non_evidence_section", section=heading)
                for p in section["paragraphs"]
            )
            continue
        runs = _collect_runs(section["paragraphs"], deferred, heading)
        for ri, run in enumerate(runs):
            text = ""
            mapping = []
            for p in run:
                if text:
                    text += "\n\n"
                start = len(text)
                text += p["text"]
                mapping.append((
                    start,
                    len(text),
                    p["sources"],
                    p.get("flags", []),
                    p.get("assets", []),
                ))
            if run[0]["kind"] in {"caption", "table", "figure"} and len(run) == 1:
                pid = f"{document_id}:v31:{si}:{ri}:0"
                parent, chunk = _atomic_chunk(pid, run, text, document_id, heading)
                parents.append(parent)
                chunks.append(chunk)
                continue
            for pi, (a, b) in enumerate(spans(text, PARENT_TARGET, PARENT_MAX, PARENT_MIN)):
                pid = f"{document_id}:v31:{si}:{ri}:{pi}"
                body = text[a:b]
                refs, flags, assets = _provenance(mapping, a, b)
                parents.append({
                    "id": pid,
                    "document_id": document_id,
                    "section": heading,
                    "text": body,
                    "sources": refs,
                    "assets": assets,
                    "flags": flags,
                    "version": VERSION,
                })
                seen = set()
                micros_per_child = {}

                def add(kind, x, y):
                    value = body[x:y]
                    key = (kind, x, y)
                    if not value or key in seen:
                        return False
                    seen.add(key)
                    r_, f_, s_ = _provenance(mapping, a + x, a + y)
                    chunks.append({
                        "id": f"{pid}:{kind}:{x}:{y}",
                        "parent_id": pid,
                        "document_id": document_id,
                        "section": heading,
                        "kind": kind,
                        "text": value,
                        "start": x,
                        "end": y,
                        "sources": r_,
                        "assets": s_,
                        "flags": f_,
                        "measurements": _measurements(value),
                        "version": VERSION,
                    })
                    return True

                previous_start = None
                for x, y in spans(body, CHILD_TARGET, CHILD_MAX, CHILD_MIN):
                    add("child", x, y)
                    if previous_start is not None:
                        left = list(re.finditer(r"\S+", body[previous_start:x]))
                        right = list(re.finditer(r"\S+", body[x:y]))
                        if len(left) >= 20 and len(right) >= 20:
                            lo = previous_start + left[-min(25, len(left))].start()
                            hi = x + right[min(25, len(right)) - 1].end()
                            bridge = body[lo:hi]
                            if (CLAIM_SIGNAL.search(bridge)
                                    and "deferred_gap_review" not in flags):
                                add("micro", lo, hi)
                    previous_start = x
                    picked = 0
                    for u, v in spans(body[x:y], MICRO_TARGET, MICRO_MAX, MICRO_MIN):
                        candidate = body[x + u:x + v]
                        if not CLAIM_SIGNAL.search(candidate):
                            continue
                        if MICRO_MIN <= len(candidate.split()) <= MICRO_MAX:
                            if add("micro", x + u, x + v):
                                picked += 1
                                if picked >= 2:
                                    break
                    micros_per_child[(x, y)] = picked
    return {
        "version": VERSION,
        "document_id": document_id,
        "parents": parents,
        "chunks": chunks,
        "deferred": deferred,
    }
