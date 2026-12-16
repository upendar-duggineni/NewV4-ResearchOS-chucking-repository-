# ResearchOS: Specification

## 1. Goal
A researcher asks any question about the 18 papers in the knowledge base and gets an answer that is
**scientifically similar to what the researcher would write, drawn only from those PDFs, with correct citations**.
It must work for any question, not only the 10 below.

## 2. Scope
- Corpus: 18 PDFs (PMIDs listed in `backend/app/` publication mapping; served at `GET /v4/publications`).
- Users: the research team (shared password).
- Out of scope for now: uploading new documents, page-level citations, multi-language, user accounts.

## 3. Researcher rules (from the researcher's knowledge pack)
1. Never fabricate a PMID, DOI, quote or page number.
2. Show contradictions and limitations, not only agreement.
3. Label the type of evidence (clinical human, human tissue/observational, animal, in-vitro/ex-vivo,
   review/guideline, computational).
4. Every claim must be supported by a passage from a cited paper.
5. Do not show an "evidence is limited" message (team decision).

## 4. Functional requirements
| ID | Requirement |
|---|---|
| F1 | `POST /v4/chat` takes `question`, optional `pmids`, optional `history` (max 6 turns) and returns claims, citations, status. |
| F2 | Claims are grouped into established / emerging / contradictions & limitations. |
| F3 | Each claim carries at least one verbatim quote that exists in a retrieved passage. |
| F4 | Each claim is checked for support by its quotes; unsupported claims are repaired once, then dropped. |
| F5 | Citations are one entry per paper (PMID), listing its passages. Page numbers shown as unverified. |
| F6 | Follow-up questions are rewritten as standalone using recent history. |
| F7 | The UI keeps earlier questions on screen; any free-text question is accepted. |
| F8 | Repeated identical questions are served from cache. |
| F9 | Quota or key errors return HTTP 503 with a readable message. |
| F10 | The 10 benchmark questions and their answers are used for evaluation only, never given to retrieval or answer stages. |

## 5. Non-functional requirements
- Latency: a new answer in under about 45 s (measured 21-45 s); cached repeat under 1 s.
- Access: HTTP Basic with `TEAM_ACCESS_PASSWORD`; secrets only in `backend/.env`.
- Cost: bounded by `V4_EVIDENCE_LIMIT` and `V4_THINKING`; estimate 25-40k tokens per new question (not yet measured).

## 6. Acceptance criteria (benchmark of 10 researcher questions)
Measured by `backend/scripts/benchmark_researcher_qa.py` against `backend/benchmarks/researcher_qa.json`.

| Metric | Target | Latest measured (run-20261216-192805) |
|---|---|---|
| Retrieval recall (expected papers retrieved) | 1.0 | 1.0 |
| Citation recall (expected papers cited) | >= 0.85 | 0.88 |
| Coverage of expected points (judge, 0-2 scaled) | >= 0.75 | 0.70 |
| Unsupported claims shown | 0 | 0 shown (rejected claims are dropped) |
| Fabricated PMIDs | 0 | 0 |

Run-to-run noise is large; compare averages over several runs, not single runs.

## 7. Known limits
- Q7 (HFpEF metabolic aspects) and Q10 (fatty infiltration, trigger vs substrate): the 18 papers cover these
  thinly (keyword-count evidence); the researcher's own notes say to add primary studies. Low coverage there
  is partly a corpus limit.
- Page numbers unverified (`verified_page_provenance: false`); all records `production_approved: False`.
- Cross-document relationship links are model-reviewed, not independently verified; used as hints only.

## 8. Open items
- Token and latency logging (deferred to last by decision).
- Anthropic key to replace the invalid one; then `V4_LLM_PROVIDER=anthropic` is optional.
- Researcher sign-off on answer quality; extra generalization and out-of-scope question set; unit tests.
- Rename `ResearchOS-V4` old folder after the demo (do not delete; holds source PDFs).
