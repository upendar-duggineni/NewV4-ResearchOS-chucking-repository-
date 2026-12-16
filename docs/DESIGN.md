# ResearchOS: Design

## 1. Data (MongoDB `researchos_mvp`, knowledge base `research_mvp_18`)
| Collection | Content | Count |
|---|---|---|
| `text_v4` | prose chunks (`scientific_prose`) and `cross_document_combined` | 2,232 |
| `tables_v4` | table rows (`scientific_table_row`) | 612 |
| `images_v4` | figure captions/regions | 156 |
| `relationships_v4` | cross-document links (hints only) | 1,102 |

Vector indexes: `text_vector_index`, `tables_vector_index`, `images_vector_index` (768 dimensions, cosine,
filters: knowledge_base_id, publication_id, kind, searchable). Embeddings: `gemini-embedding-2`.
Only `searchable: True` chunks are used (1,960 of 3,000); `cross_document_combined` chunks are excluded
because they cannot be cited to one paper. Source file name gives the PMID (e.g. `34640448.pdf`).

## 2. Request flow (`POST /v4/chat`)
1. **Condense** (only with history): rewrite the follow-up as a standalone question.
2. **Plan**: the LLM writes up to 5 search queries; the original question is always included.
3. **Retrieve** (`retrieval_v4.py`): one batched embedding call, parallel Atlas vector searches over the three
   collections, plus an in-memory BM25 over the same chunks (no extra Atlas search indexes needed).
   Results fused with reciprocal rank fusion, noise-filtered (reference lists, boilerplate), and capped per
   publication so one paper cannot dominate. Default 30 passages (`V4_EVIDENCE_LIMIT`).
4. **Related hints**: links from `relationships_v4` are added as hints, not as evidence.
5. **Write claims** (`answer_v4.py`): the LLM returns structured claims with evidence-type labels and
   verbatim quotes, using only the supplied passages.
6. **Verify**: a local check that every quote appears verbatim in its passage; then a batched LLM entailment
   check (does the quote support the claim?). Rejected claims get one repair pass and a re-check; remaining
   failures are dropped and reported in `dropped_*` fields.
7. **Assemble**: citations grouped by publication (one numbered source per PMID with a `passages` list).
8. **Cache**: in memory, 100 entries, only for questions without history.

## 3. Key decisions and why
| Decision | Reason |
|---|---|
| Hybrid vector + BM25 | Biomedical terms (gene names, drugs) match better by keyword; vectors catch paraphrase. |
| BM25 in memory | Avoids Atlas free-tier search-index limits; corpus is small. |
| Verbatim quotes + entailment check | Enforces "never fabricate"; claims broader than their quote are rejected. |
| Group citations by PMID | A paper used by several claims appears once. |
| Gemini now, Anthropic later | Team has a Gemini key now; switch with `V4_LLM_PROVIDER`. Embeddings stay on Gemini. |
| `thinking_level=low` | Large latency cut with no visible quality loss. |
| Reference answers never used at query time | Benchmark is for evaluation only; the system must generalize. |
| Removed ingestion UI, sidebar, preset questions | Single-purpose app on a fixed corpus; any question allowed. |
| No "evidence is limited" message | Team decision. |

## 4. Configuration and errors
Config precedence: `backend/.env`, overridden by process environment (`retrieval_v4.cfg()`). Keys are
listed in README.md. Gemini quirks handled in code: keep the client alive (cached), `max_output_tokens` includes
thinking tokens (set to at least 32768), retry JSON truncation, retry 503/429 with backoff.
HTTP 503 with a readable message for spending-cap or rejected-key errors.

## 5. Frontend
`frontend/src/main.jsx`: connection probe on `/v4/publications`, status chip, login form (Basic auth).
`frontend/src/Ask.jsx`: conversation thread, sends the last 3 answered turns as history, claim sections with
evidence-type tags and expandable quotes, sources grouped by PMID, copy/download JSON, "How this was retrieved".

## 6. Known weaknesses
- Chunk text: some lost characters ("ejection raction"), ~19% of prose chunks were reference lists (filtered at
  query time, not removed), 69 chunks start mid-sentence, `section_path` often empty, uneven coverage per paper.
  Root cause is believed to be PDF extraction (unverified). Fixing needs re-extraction and re-embedding.
- No tests for the new modules; no token or latency logging yet.
- Single shared password, no HTTPS or rate limiting; in-memory cache lost on restart.
- Legacy V2/V3 modules in `backend/app/` remain; `main.py` still imports some of them.

## 7. Rebuilding or extending the data
No single "add a PDF" command exists. The scripts that built the data are in `backend/scripts/pipeline/`
(chunk, embed, index, load); older experiments are in `backend/scripts/archive/`. Adding documents needs a
merged pipeline, PMID mapping and re-embedding.
