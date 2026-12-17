# ResearchOS

A question-answering app over **18 cardiovascular research PDFs** (PAH, HFpEF, cardiac fibrosis, AF).
You type a question; it answers from the papers, with claims, verbatim quotes and citations by paper.

- Requirements and acceptance criteria: [docs/SPEC.md](docs/SPEC.md)
- How it is built and why: [docs/DESIGN.md](docs/DESIGN.md)

## Stack
React + Vite (frontend) · FastAPI (backend) · MongoDB Atlas (`researchos_mvp`, knowledge base `research_mvp_18`) ·
Gemini (`gemini-embedding-2` at 768 dimensions for search; Gemini or Anthropic for writing answers).

## Run it (Windows PowerShell)
Open two terminals in the repo root.

```powershell
.\run-backend.ps1     # API on http://localhost:8000   (health check: http://localhost:8000/)
.\run-frontend.ps1    # UI  on http://localhost:5173   (runs npm install on first use)
```

Open http://localhost:5173. If it asks for a password, that is `TEAM_ACCESS_PASSWORD` from `backend/.env`
(username `researchos`).

## Configuration: `backend/.env`
This is the only `.env` the running app reads (secrets; git-ignored). The frontend needs none by default
(`frontend/.env.example` shows the optional `VITE_API_URL`).

| Key | Meaning |
|---|---|
| `MONGODB_URI` | Atlas connection string |
| `GEMINI_API_KEY` | Used for query embeddings and, by default, answer writing |
| `GEMINI_MODEL` | Answer model (currently `gemini-3.5-flash`) |
| `V4_LLM_PROVIDER` | `gemini` (default) or `anthropic` |
| `V4_THINKING` | Gemini thinking level, default `low` (faster, cheaper) |
| `V4_EVIDENCE_LIMIT` | Passages sent to the model, default 30 (lower = cheaper) |
| `V4_PER_PUB` | Max passages from one paper in the retrieved set, default half of `V4_EVIDENCE_LIMIT` (15 of 30). Lower = more papers, higher = more depth per paper |
| `V4_PROMPT_VERSION` | `v1` (default, original prompts) or `v2` (upgraded prompts, not yet benchmarked) |
| `V4_MAX_QUERIES` | Maximum planned search queries, default 5 |
| `V4_KB_DESCRIPTION` | One-line description of the knowledge base, used by the v2 prompts |
| `TEAM_ACCESS_PASSWORD` | Password for the Basic-auth login |
| `CORS_ORIGINS` | Allowed UI origins, default `localhost:5173` |

Never print or commit this file.

## Repo layout
```
backend/app/retrieval_v4.py     search: vector + BM25, fusion, noise filter
backend/app/answer_v4.py        answer pipeline: plan, claims, verify, assemble
backend/app/prompts.py          every LLM prompt (v1 original, v2 upgraded)
backend/data/publication_metadata.json   title/authors/journal/year/DOI/PMCID for the 18 PMIDs
backend/app/main.py             FastAPI routes (/v4/chat, /v4/publications, /health)
backend/benchmarks/             researcher's 10 questions + scored run results
backend/scripts/benchmark_researcher_qa.py   scores the system against the 10 questions
backend/scripts/pipeline/       scripts that built the data in MongoDB (re-run only to rebuild)
backend/scripts/archive/        older experiments and audits (history, not used)
backend/app/ (other files)      legacy V2/V3 code, unused by the UI
frontend/src/                   Ask.jsx (the app), main.jsx (connection + login)
```

## Source PDFs and citation metadata
- The 18 source PDFs (named `<PMID>.pdf`) are **not** in this project. They are in the old folder
  `ResearchOS-V4\backend\knowledge_base`. Do not delete that folder; copy the PDFs here first.
  (`backend/knowledge_base` in this project holds 21 PDFs from an older, different set.)
- Citations show title, authors, journal, year, DOI and PMCID from `backend/data/publication_metadata.json`,
  never from the model. To rebuild it (sends only the 18 public PMIDs to PubMed; no LLM calls):
  `python scripts/pipeline/fetch_publication_metadata.py --pdf-dir <folder with the PMID PDFs>`.
  Each record is verified against its PDF (DOI or title) and shows how in `verified_by`.

## Prompts
All prompts are in `backend/app/prompts.py`. `v1` is the original text; `v2` adds project context, question-type
guidance, table/figure rules and a stricter verifier. Both return the same JSON, so switching is only
`V4_PROMPT_VERSION` in `backend/.env`. Keep `v1` until the benchmark shows `v2` is better.

## Benchmark
```powershell
cd backend
python scripts/benchmark_researcher_qa.py            # all 10 questions, with LLM judge
python scripts/benchmark_researcher_qa.py --only Q1 Q4 --no-judge
python scripts/benchmark_researcher_qa.py --compare --dry-run    # plan + rough cost, no API calls
python scripts/benchmark_researcher_qa.py --compare [--repeat 2] # v1 vs v2 prompts on identical frozen evidence
```
`--compare` saves the retrieved passages once (`backend/benchmarks/evidence/frozen.json`, git-ignored) and answers each
question with both prompt versions from them, so score differences come from the prompts. It stops and saves partial
results if the Gemini cap is hit. Latest result (1 run): v1 coverage 0.82 vs v2 0.75, so v1 stays the default.
This **spends API tokens** (roughly 25-40k per question). Results go to `backend/benchmarks/results/`.

## Known problems
- Gemini has a monthly spending cap per project; when hit, the UI shows a clear message (HTTP 503).
- Page numbers are not verified; the UI marks them "unverified".
- Chunk text has minor lost characters; see DESIGN.md.
