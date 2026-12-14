# Storm Desk technology stack

The following are proposed choices for the fixed 300-report dataset and local assessment timebox. Dependency versions are `TBD` until tested and pinned together. Availability, license status, and performance need verification during the pilot. [Project specification, §§3.3, 7, 12–15](PROJECT_SPEC.md#131-selected-stack)

| Layer | Proposed choice | Reason and fallback |
| --- | --- | --- |
| Ingestion and runtime | Python, standard CSV or Pandas, `Decimal`, Pydantic | Python handles source parsing, exact conversion and typed contracts. Standard CSV is sufficient for this corpus. Pandas is an option for profiling or ingest. |
| Inference | OpenRouter free models, then paid Claude Haiku 5.5 at the free limit, or local Ollama, both called with `urllib` | The hosted model is many times faster than a laptop CPU. Ollama keeps all text on the machine and has no quota. |
| Workflow | Plain Python dispatch with one validated LLM planner (`backend/workflow/ask.py`) | The flow is a plan, one branch and at most one repair per model call. LangGraph was proposed for this and would add a dependency without a step that needs it. |
| Structured analytics | DuckDB with a parameterized Python compiler | Embedded scans and grouped SQL cover the corpus. The runtime uses a read-only connection. SQLGlot applies only to any future raw-SQL extension outside the baseline. |
| Lexical retrieval | BM25 in standard Python (`backend/retrieval/lexical.py`) | Supports transparent exact-term ranking over filtered narratives without a dependency. BM25 alone is the timebox fallback for text search. |
| Semantic retrieval and fusion | Embeddings from OpenRouter or Ollama, DuckDB `list_cosine_similarity`, Python RRF | Optional. Scoring all eligible vectors takes milliseconds, and no new dependency is needed. This replaces the proposed Sentence Transformers, which would add PyTorch. |
| HTTP API | FastAPI and Uvicorn | Typed local HTTP contracts and a small startup footprint. |
| Browser and styling | React, TypeScript, Vite and one plain CSS file | Supports the single-page result and evidence workflow without a styling or component library. |
| Map | Leaflet, with outlines from the npm packages `world-atlas` (Natural Earth) and `us-atlas` (US Census Bureau), read with `topojson-client` | Displays source positions, pan and zoom over countries and states. The outlines are installed with the page, so the map works offline and sends no position to a map service. Report positions come only from the supplied coordinates. |
| Testing and evaluation | Pytest, the test runner of Node for the text functions of the page, Python and DuckDB checks, scikit-learn/NumPy where helpful, RAGAS and an independent judge where feasible | Deterministic execution and metrics for numerical results, with an independent model for semantic audits. Custom abstention and extraction metrics remain explicit. |
| Logging and startup | Python logging, and `python -m backend` | One command on Windows, macOS and Linux, without a shell script. Uvicorn also serves the built page, so there is one address. |

## Model roles and selection

| Setting | Responsibility | Model used |
| --- | --- | --- |
| `APP_MODEL` | A. Extract candidates, plan routes, select passages. | `nvidia/nemotron-3.5-super-vl:free`, then `anthropic/claude-haiku-5.5` at the free limit, or Qwen2.5 7B in Ollama |
| `EXTRACTION_MODEL` | A. Extract the records, if set. | `anthropic/claude-haiku-5.5` |
| `BENCHMARK_MODEL` | B. Label all reports and write the benchmark questions. | `anthropic/claude-sonnet-5.5` |
| `EVALUATOR_MODEL` | C. Label the reports and read the questions without seeing B's work, then judge what code cannot. | `anthropic/claude-haiku-4.5` |

Choose distinct identities or checkpoints, preferably different model families. Verify model installation, context length, source-only behavior, tooling restrictions, licensing and throughput in a local/free pilot. Sequential quantized runs may reduce memory pressure. If the independent models cannot run within the assessment timebox, record that part of evaluation as incomplete. See [configuration](environment-config-reference.md) and [the decision log](decision.md#open-questions-for-discussion).
