# Storm Desk environment configuration

Status: the extraction settings below are implemented. Other settings are proposed. Source: [Project specification, §§5.4, 7.1, 12.1 and 13–15](PROJECT_SPEC.md#13-technology-stack-and-repository-structure). `TBD` identifies choices without confirmed names, defaults or limits. The only environment variable names explicitly specified are the three model identities. Values come from the process environment, and no `.env` file is loaded yet. Define additional setting names only as implementation needs them.

| Setting | Planned configuration | Default or status |
| --- | --- | --- |
| `APP_MODEL` | Model A for application extraction, planning and synthesis. Extraction needs an installed local Ollama model, such as `qwen2.5:7b`. | Required, no default. Final choice `TBD` after the pilot. |
| `OLLAMA_BASE_URL` | Ollama address. The adapter accepts loopback HTTP or HTTPS and refuses redirects. | `http://127.0.0.1:11434` |
| `OLLAMA_TIMEOUT_SECONDS` | Limit for one model call | `900`, since CPU inference is slow |
| `BENCHMARK_MODEL` | Model B for reference annotation and question generation | `TBD`, distinct from A and C |
| `EVALUATOR_MODEL` | Model C for independent audit and qualitative judging | `TBD`, distinct from A and B |
| Inference provider | Local Ollama for extraction, without tools. Remote Ollama models are refused. | Implemented in `backend/llm/ollama.py` |
| Provider credential | Only necessary for configured providers that require one | No committed value. Name `TBD` if needed. |
| Data and export paths | Source CSV and strict JSONL | `data/storm_reports.csv` and `data/records.jsonl`. Override with `--source` and `--export`. |
| Derived artifact location | DuckDB, indexes, optional audit and extraction cache | Extraction checkpoints use `data/generated/extractions/<report ID>.<key>.json`. Prepared data uses `data/generated/prepared/`. Override with `--checkpoints` and `--prepared`. |
| Extraction retry and concurrency | Run reports sequentially. Checkpoint model replies and revalidate on load. | Two corrections after the first call. A provider failure leaves the report pending, and a rerun resumes it. |
| Planner repair and request limits | Bound repair, input length, response, and execution. | One planner repair and one synthesis repair. Synthesis reads at most 8,000 characters of narrative. Input length and provider backoff `TBD`. |
| Search configuration | BM25 baseline, optional embedding model and rank fusion | BM25 uses `k1=1.5`, `b=0.75` and 10 results by default. Proposed RRF constant `k=60` if enabled. Model, runtime top-K, and embedding tokenizer/chunk settings `TBD`. |
| Route capabilities | Analytical, retrieval, hybrid, unsupported and clarification are enabled. | Fixed in the plan schema, without a setting. Dynamic analytics is not implemented. |
| Rounding and precision | Exact assignment conversion first, display rounding later | The answer text shows up to two decimal places, rounded half up, with trailing zeros trimmed. `computed` is not rounded. Grader tolerance `TBD`. |
| Logs and traces | Local Python logs and JSONL traces for diagnosis or evaluation | Paths and local retention `TBD`. Redact credentials and sensitive diagnostics. |
| API and frontend startup | One command with model and dependency prerequisites documented | Command, port, binding and serving details `TBD`. Intended for local use. |

Keep credentials and local secret values out of Git. `.env.example` documents names and safe placeholders once chosen. Record selected model identifiers and versions, source hash, prompt/schema versions, and relevant parameters with generated artifacts or evaluation outputs. Validate build compatibility on startup. See [stack choices](tech-stack.md) and [open configuration decisions](decision.md#open-questions-for-discussion).

## Reproducibility checklist for implementation

1. Pin the tested dependencies and document the supported startup environment.
2. Install the chosen local models or configure a verified free provider. Verify source-only operation. Use evaluation identities only for their offline roles.
3. Provide the supplied CSV and compatible validated export. Run the explicit ingestion command only when generating or reproducing the export. Prepare missing compatible indexes without re-extracting records every launch.
4. Launch using the documented command and check prepared-data readiness separately from inference availability. Surface stale data or model errors in diagnostics.
