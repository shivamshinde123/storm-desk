# Storm Desk technology stack

The following are proposed choices for the fixed 300-report dataset and local assessment timebox. Dependency versions are `TBD` until tested and pinned together. Availability, license status, and performance need verification during the pilot. [Project specification, §§3.3, 7, 12–15](PROJECT_SPEC.md#131-selected-stack)

| Layer | Proposed choice | Reason and fallback |
| --- | --- | --- |
| Ingestion and runtime | Python, standard CSV or Pandas, `Decimal`, Pydantic | Python handles source parsing, exact conversion and typed contracts. Standard CSV is sufficient for this corpus. Pandas is an option for profiling or ingest. |
| Inference | Configurable adapter with Ollama or a verified free API tier | Local execution fits the assessment and can limit sharing. A free hosted provider is an option if availability, data handling and the source-only boundary are verified. |
| Workflow | Plain Python dispatch with one validated LLM planner (`backend/workflow/ask.py`) | The flow is a plan, one branch and at most one repair per model call. LangGraph was proposed for this and would add a dependency without a step that needs it. |
| Structured analytics | DuckDB with a parameterized Python compiler | Embedded scans and grouped SQL cover the corpus. The runtime uses a read-only connection. SQLGlot applies only to any future raw-SQL extension outside the baseline. |
| Lexical retrieval | BM25 in standard Python (`backend/retrieval/lexical.py`) | Supports transparent exact-term ranking over filtered narratives without a dependency. BM25 alone is the timebox fallback for text search. |
| Semantic retrieval and fusion | Sentence Transformers, NumPy, Python RRF | Exhaustive local vector scoring over eligible IDs is small enough to keep simple. `all-MiniLM-L6-v2` is an example to pilot for length and license. FAISS is optional and has no initial dependency. |
| HTTP API | FastAPI and Uvicorn | Typed local HTTP contracts and a small startup footprint. |
| Browser and styling | React, TypeScript, Vite, lightweight CSS or Tailwind CSS | Supports the single-page result and evidence workflow. Choose one simple styling approach during implementation. |
| Map | Leaflet with a local latitude/longitude grid | Displays source positions, pan and zoom. All geography comes from the supplied coordinates. |
| Testing and evaluation | Pytest, Python and DuckDB checks, scikit-learn/NumPy where helpful, RAGAS and an independent judge where feasible | Deterministic execution and metrics for numerical results, with an independent model for semantic audits. Custom abstention and extraction metrics remain explicit. |
| Logging and startup | Python logging, local JSONL traces, documented single command such as `start.sh` | Support traceability and the demo without repeating extraction. The final startup command and prerequisites are `TBD`. |

## Model roles and selection

| Setting | Responsibility | Pilot candidate from the specification |
| --- | --- | --- |
| `APP_MODEL` | A. Extract candidates, plan routes, synthesize grounded evidence. | Qwen2.5-7B-Instruct |
| `BENCHMARK_MODEL` | B. Generate raw extraction reference labels and benchmark questions. | Gemma 3 12B IT |
| `EVALUATOR_MODEL` | C. Audit those labels before seeing application outputs, then judge qualitative results. | Mistral NeMo Instruct 12B |

Choose distinct identities or checkpoints, preferably different model families. Verify model installation, context length, source-only behavior, tooling restrictions, licensing and throughput in a local/free pilot. Sequential quantized runs may reduce memory pressure. If the independent models cannot run within the assessment timebox, record that part of evaluation as incomplete. See [configuration](environment-config-reference.md) and [the decision log](decision.md#open-questions-for-discussion).
