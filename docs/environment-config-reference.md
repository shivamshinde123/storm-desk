# Storm Desk environment configuration

Planning status: proposed. Source: [Project specification, §§5.4, 7.1, 12.1 and 13–15](PROJECT_SPEC.md#13-technology-stack-and-repository-structure). `TBD` identifies choices without confirmed names, defaults or limits. The only environment variable names explicitly specified are the three model identities. Define additional setting names only as implementation needs them.

| Setting | Planned configuration | Default or status |
| --- | --- | --- |
| `APP_MODEL` | Model A for application extraction, planning and synthesis | `TBD` after the local/free pilot |
| `BENCHMARK_MODEL` | Model B for reference annotation and question generation | `TBD`, distinct from A and C |
| `EVALUATOR_MODEL` | Model C for independent audit and qualitative judging | `TBD`, distinct from A and B |
| Inference provider and endpoint | Local Ollama or verified free inference API | Local preferred for pilot. Exact provider and endpoint `TBD`. |
| Provider credential | Only necessary for configured providers that require one | No committed value. Name `TBD` if needed. |
| Data and export paths | Source CSV and strict JSONL | Proposed `data/storm_reports.csv` and `data/records.jsonl` |
| Derived artifact location | DuckDB, indexes, optional audit and extraction cache | Proposed `data/generated/`. Exact filenames `TBD`. |
| Extraction retry and concurrency | Bounded repair and transient provider backoff. Checkpoint accepted outputs. | Proposed two correction attempts after initial extraction. Concurrency and timeouts `TBD` after the pilot. |
| Planner repair and request limits | Bound repair, input length, response, and execution. | Proposed one planner repair. Limits and provider backoff `TBD`. |
| Search configuration | BM25 baseline, optional embedding model and rank fusion | Proposed RRF constant `k=60` if enabled. Model, runtime top-K, and embedding tokenizer/chunk settings `TBD`. |
| Route capabilities | Analytical, retrieval, unsupported and clarification as baseline. Hybrid is a P1 proposal pending D-02. | Dynamic analytics disabled in baseline. Exact configuration mechanism `TBD`. |
| Rounding and precision | Exact assignment conversion first, display rounding later | Proposed display up to two decimal places, trailing zeros trimmed. Rounding mode and storage precision `TBD`. |
| Logs and traces | Local Python logs and JSONL traces for diagnosis or evaluation | Paths and local retention `TBD`. Redact credentials and sensitive diagnostics. |
| API and frontend startup | One command with model and dependency prerequisites documented | Command, port, binding and serving details `TBD`. Intended for local use. |

Keep credentials and local secret values out of Git. `.env.example` documents names and safe placeholders once chosen. Record selected model identifiers and versions, source hash, prompt/schema versions, and relevant parameters with generated artifacts or evaluation outputs. Validate build compatibility on startup. See [stack choices](tech-stack.md) and [open configuration decisions](decision.md#open-questions-for-discussion).

## Reproducibility checklist for implementation

1. Pin the tested dependencies and document the supported startup environment.
2. Install the chosen local models or configure a verified free provider. Verify source-only operation. Use evaluation identities only for their offline roles.
3. Provide the supplied CSV and compatible validated export. Run the explicit ingestion command only when generating or reproducing the export. Prepare missing compatible indexes without re-extracting records every launch.
4. Launch using the documented command and check prepared-data readiness separately from inference availability. Surface stale data or model errors in diagnostics.
