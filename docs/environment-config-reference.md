# Storm Desk environment configuration

Status: the extraction settings below are implemented. Other settings are proposed. Source: [Project specification, §§5.4, 7.1, 12.1 and 13–15](PROJECT_SPEC.md#13-technology-stack-and-repository-structure). `TBD` identifies choices without confirmed names, defaults or limits. The only environment variable names explicitly specified are the three model identities. Values come from the process environment. The app loads no file itself; `uv run --env-file .env` passes the values in `.env`. Define additional setting names only as implementation needs them.

| Setting | Planned configuration | Default or status |
| --- | --- | --- |
| `LLM_PROVIDER` | `ollama` or `openrouter` | `ollama`, so sending text to a host is opt-in |
| `APP_MODEL` | Model A for application extraction, planning and synthesis. With OpenRouter, an ID that ends in `:free` and supports structured outputs. With Ollama, an installed local model. | Required, no default. Tested with `nvidia/nemotron-3.5-super-vl:free` and `qwen2.5:7b`. |
| `EMBED_MODEL` | Optional model for the search by meaning, from the same provider. Used during preparation and for each text search. | None, so search uses words alone. Tested with `nvidia/nemotron-3.5-embed-1b:free` and `nomic-embed-text`. |
| `OPENROUTER_API_KEY` | Key for OpenRouter | Required for that provider. Never printed or committed. |
| `OPENROUTER_TIMEOUT_SECONDS` | Limit for one hosted request | `120` |
| `OLLAMA_BASE_URL` | Ollama address. The adapter accepts loopback HTTP or HTTPS and refuses redirects. | `http://127.0.0.1:11434` |
| `OLLAMA_TIMEOUT_SECONDS` | Limit for one model call | `900`, since CPU inference is slow |
| `BENCHMARK_MODEL` | Model B, which labels reports and writes questions for the evaluation. An OpenRouter model with `response_format`, from another developer than `APP_MODEL`. A model without `:free` works only with `--credits`. | None, needed for both evaluation commands. Used: `meta/muse-ember`. Free choice: `meta/muse-ember-1.1:free` |
| `EVALUATOR_MODEL` | Model C, which labels and reads the same material on its own, and later judges passages and summaries | None, needed for both evaluation commands. Used: `google/gemma-4-31b-it:free`, paid while the free limit was used up |
| Inference provider | Local Ollama or OpenRouter free models, without tools. Remote Ollama models and paid OpenRouter models are refused. If the user agrees in the page, the paid version of `APP_MODEL` and `EMBED_MODEL` answers while the free limit is used up. No setting turns this on. | Implemented in `backend/llm/` |
| Data and export paths | Source CSV and strict JSONL | `data/storm_reports.csv` and `data/records.jsonl`. Override with `--source` and `--export`. |
| Derived artifact location | DuckDB, indexes, optional audit and extraction cache | Extraction checkpoints use `data/generated/extractions/<report ID>.<key>.json`. Prepared data uses `data/generated/prepared/`. Override with `--checkpoints` and `--prepared`. |
| Extraction retry and concurrency | Run reports sequentially. Checkpoint model replies and revalidate on load. | Two corrections after the first call. A provider failure leaves the report pending, and a rerun resumes it. |
| Planner repair and request limits | Bound repair, input length, response, and execution. | One planner repair and one synthesis repair. Synthesis reads at most 8,000 characters of narrative. OpenRouter requests are tried up to five times after a rate limit or outage, with waits of at most 90 seconds. `POST /ask` accepts 1 to 1,000 characters and up to five earlier turns. A follow-up has one repair and reads the first 1,500 characters of each earlier answer. |
| Search configuration | BM25 baseline, optional embedding model and rank fusion | BM25 uses `k1=1.5`, `b=0.75` and 10 results by default. With `EMBED_MODEL`, the 10 nearest reports are fused with it by reciprocal rank, `k=60`. Reports are embedded whole: the longest has 4,495 characters, within the limit of both tested models. |
| Route capabilities | Analytical, retrieval, hybrid, unsupported and clarification are enabled. | Fixed in the plan schema, without a setting. Dynamic analytics is not implemented. |
| Rounding and precision | Exact assignment conversion first, display rounding later | The answer text shows up to two decimal places, rounded half up, with trailing zeros trimmed. `computed` is not rounded. Grader tolerance `TBD`. |
| Logs and traces | Local Python logs and JSONL traces for diagnosis or evaluation | Paths and local retention `TBD`. Redact credentials and sensitive diagnostics. |
| API and frontend startup | One command with model and dependency prerequisites documented | The API runs with `uv run --env-file .env uvicorn backend.main:app` on `127.0.0.1:8000`. The page runs with `npm run dev` in `frontend/` on `localhost:5173`, and `vite.config.js` passes its requests to port 8000. The single command for both parts is `TBD`. Intended for local use. |

Keep credentials and local secret values out of Git. `.env.example` documents names and safe placeholders. Record selected model identifiers and versions, source hash, prompt/schema versions, and relevant parameters with generated artifacts or evaluation outputs. Validate build compatibility on startup. See [stack choices](tech-stack.md) and [open configuration decisions](decision.md#open-questions-for-discussion).

## Reproducibility checklist for implementation

1. Pin the tested dependencies and document the supported startup environment.
2. Install the chosen local model, or create an OpenRouter key and allow free models in its privacy settings. Verify source-only operation. Use evaluation identities only for their offline roles.
3. Provide the supplied CSV and compatible validated export. Run the explicit ingestion command only when generating or reproducing the export. Prepare missing compatible indexes without re-extracting records every launch.
4. Launch using the documented command and check prepared-data readiness separately from inference availability. Surface stale data or model errors in diagnostics.
