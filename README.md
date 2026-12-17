# Storm Desk

Ask plain-English questions about 300 storm reports and get answers that cite the reports they come from.
Built for an insurance underwriter.

A model turns each report into a record of checked values. When you ask a question, a model only works out
what you mean and picks quotes; SQL and Python calculate every number. Design notes are in [docs/](docs/).

## Features

- Counts, totals, averages, percentages, highest and lowest values, and lists of reports, filtered and grouped
- Follow-up questions, and asking back when a question is unclear
- "How I read it" shows the filters each answer used
- Sources with the supporting words marked in the original report
- Says so when the reports do not hold the answer
- Sortable table and map of the matching reports
- Search by words and by meaning
- HTTP API, with docs at `/docs`

## Models

All run at [OpenRouter](https://openrouter.ai/), paid from your credit.

| Step | Setting | Model |
| --- | --- | --- |
| Extract the reports | `EXTRACTION_MODEL` | Claude Haiku 5.5 |
| Answer questions | `APP_MODEL` | Claude Haiku 5.5 |
| Search by meaning | `EMBED_MODEL` | NVIDIA Nemotron 3.5 Embed 1B |
| Evaluation: labels and test questions | `BENCHMARK_MODEL` | Claude Sonnet 5.5 |
| Evaluation: second labels and judge | `EVALUATOR_MODEL` | Claude Haiku 4.5 |

## Setup

You need [uv](https://docs.astral.sh/uv/), Node.js 22.18 or later, and an OpenRouter
[API key](https://openrouter.ai/settings/keys).

1. Copy `.env.example` to `.env` and put your key in it.
2. Put `storm_reports.csv` and `records.jsonl` in `data/`.

## Run the app

```sh
uv run --env-file .env python -m backend
```

Open <http://127.0.0.1:8000>. It prepares the data and builds the page on the first start.

## Run each part

| What | Command |
| --- | --- |
| API only | `uv run --env-file .env uvicorn backend.main:app` |
| Page with live reload (with the API running) | in `frontend/`: `npm install`, then `npm run dev`; open <http://localhost:5173> |
| Ask from the command line | `uv run --env-file .env python -m backend.workflow.ask "Which state has the most tornado reports?"` |
| Extract a few reports | `uv run --env-file .env python -m backend.ingestion.extract SD-0001 SD-0002` |
| Extract all reports (about $0.55) | `uv run --env-file .env python -m backend.ingestion.prepare` |
| Prepare the data from `records.jsonl` | `uv run --env-file .env python -m backend.ingestion.prepare --from-export` |
| Build a test set (about $3.20) | `uv run --env-file .env python -m evaluation.benchmark --credits 4` |
| Score the app (about $0.56) | `uv run --env-file .env python -m evaluation.evaluate --run mine --credits 0.75` |
| Tests | `uv run pytest`, and in `frontend/`: `npm test` |

Do not extract all reports again over the hand-checked `records.jsonl`: the values can differ.

## The whole pipeline

1. Extract the reports, or use the supplied `records.jsonl` and prepare the data from it.
2. Start the app.
3. Optional: build a test set and score the app.

## Evaluation results

210 questions, scored against records checked by hand:

| Measure | Result |
| --- | --- |
| Right calculation results | 98.3% (118 of 120) |
| Unanswerable questions declined | 97.5% (78 of 80) |
| Answerable questions declined | 1.0% (1 of 98) |
| Quoted passages true to their report | 99.6% (246 of 247) |
| Median answer time | 1.6 s |

Text answers are the weak part: 13 of 30 judged complete. Details in [docs/EVALUATION.md](docs/EVALUATION.md).

## Data

Everything in `data/` and `.env` stays out of Git. Run the app only on your own computer.

## Future scope

Highest priority first:

1. Data governance: retention and deletion policy for source reports, records and indexes
2. PII detection and redaction, with guardrails on every answer before release
3. Periodic access reviews so permission changes reach the reports and index
4. Incident response: named owners, notification steps and index correction after a leak
5. Audit logging and monitoring across ingestion, extraction, retrieval and answer generation
6. In-app flagging of wrong answers, sent for review with plan and sources
7. Human-verified test sets, with automated evaluation run on every change
8. Scheduled reindexing and tested backups for the database and embeddings
9. Feedback loop: user ratings that drive prompt, retrieval and test improvements
10. Spending caps, per-user rate limits and cost reporting by team
11. WCAG 2.2 AA accessibility, held to the same standard as customer-facing software
12. Saved sessions, access-controlled and covered by the same retention policy
