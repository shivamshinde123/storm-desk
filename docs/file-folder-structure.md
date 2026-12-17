# Storm Desk file and folder structure

The working tree contains the Python and React scaffolds described in the README. The source CSV is supplied locally. `backend/schemas/{storm,extraction}.py`, `backend/ingestion/{load,extract,normalize,prepare}.py`, `backend/store.py`, `backend/retrieval/lexical.py`, `backend/llm/{provider,openrouter}.py`, `backend/main.py`, `backend/schemas/{plan,answer,api}.py`, `backend/analytics/engine.py`, `backend/workflow/{followup,planner,checks,ask,render}.py` the extraction, follow-up, planner and synthesis prompts, and the page in `frontend/src/` are implemented. The tree shows the target logical ownership for the remaining implementation. [Project specification, §13.2](PROJECT_SPEC.md#132-proposed-repository-layout)

```text
storm-desk/
├── PLAN.md                      Assessment plan, 10–20 lines, before code
├── README.md                    One-command startup, usage, limitations
├── docs/                        Source specification and planning documents
├── data/
│   ├── storm_reports.csv        Supplied source data
│   ├── records.jsonl            Required submission output
│   ├── generated/               Rebuildable DuckDB, search and audit artifacts
│   └── evaluation/              Frozen references, kept replies, answers and reports
├── backend/
│   ├── __main__.py              One-command start: data, page and API
│   ├── main.py                  FastAPI routes and errors
│   ├── store.py                 Prepared table, manifest and compatibility checks
│   ├── schemas/                 Extraction, plan and response contracts
│   ├── ingestion/               Load, extract, normalize, validate, export, prepare and correct by hand
│   ├── retrieval/               Lexical, semantic and fusion implementations
│   ├── analytics/               Metric registry, SQL compiler and execution
│   ├── workflow/                Planner, evidence validation and answer flow
│   └── llm/                     Provider setup and the OpenRouter adapter
├── frontend/
│   ├── vite.config.js           Development server, which passes requests to the API
│   └── src/
│       ├── App.tsx              Page, conversation state, and what the table and map show
│       ├── Exchange.tsx         One question with its answer, limits and sources
│       ├── ReportTable.tsx      Sorting and pages
│       ├── ReportMap.tsx        Leaflet pins over country and US state outlines
│       ├── ReportViewer.tsx     Original text, marked quotes and extracted values
│       ├── api.ts               Response types and requests
│       ├── text.ts              Labels, number formats and quote positions, with text.test.ts
│       └── styles.css           All styles
├── evaluation/
│   ├── models.py                Reply forms, and the client for models B and C
│   ├── reference.py             Agreement of labels, and expected results
│   ├── benchmark.py             Labels, questions, quarantine and freeze
│   ├── evaluate.py              Run of the app, scores and report
│   └── hand_check.py            Page on which a person checks the records
├── prompts/                     Prompt templates and actual coding-agent log
├── tests/                       Deterministic, integration and regression tests
├── pyproject.toml               Python dependencies and tooling
├── uv.lock                      Locked Python dependencies
├── .env.example                 Placeholder configuration only
└── .gitignore                   Credentials and rebuildable artifacts
```

## Documentation ownership

| Document | Maintains |
| --- | --- |
| [`PROJECT_SPEC.md`](PROJECT_SPEC.md) | Source specification and assessment context |
| [`product-requirements-document.md`](product-requirements-document.md) | User needs, priorities, acceptance, assessment boundaries |
| [`technical-design-document.md`](technical-design-document.md) | Extraction, planner/route execution, evidence, evaluation |
| [`system-architecture-document.md`](system-architecture-document.md) | System boundaries, artifact ownership and compliance applicability |
| [`tech-stack.md`](tech-stack.md) | Dependencies, fallbacks and model roles |
| [`database-schema.md`](database-schema.md) | DuckDB data model and artifact relationships |
| [`api-specification.md`](api-specification.md) | Routes, fields, statuses and error semantics |
| [`component-map.md`](component-map.md) | Module responsibilities and dependencies |
| [`ui-ux-wireframes.md`](ui-ux-wireframes.md) | Page, map, evidence viewer, interactions and states |
| [`data-extraction-specification.md`](data-extraction-specification.md) | Source formats, evidence, normalization and export |
| [`environment-config-reference.md`](environment-config-reference.md) | Configuration, defaults, secrets and unresolved values |
| [`coding-conventions.md`](coding-conventions.md) | Naming, implementation patterns and review workflow |
| [`decision.md`](decision.md) | Reasons for decisions, open questions and superseding decisions |
| [`flow.md`](flow.md) | Entry points, ordered calls, state and failure branches |
| [`EVALUATION.md`](EVALUATION.md) | Benchmark, results and failures |
| [`submission.md`](submission.md) | What to send, recording script, known limits and next steps |
| [`file-folder-structure.md`](file-folder-structure.md) | Logical ownership, planned layout, and documentation map |

`techstack.md` and `wireframe.md` provide filename-compatible entry points. Record actual evaluation results and observed failures in `docs/EVALUATION.md`. Record actual coding-agent prompts in `prompts/agent_log.md`. Keep sample prompts and actual interactions distinguishable. The public scaffold ignores `data/`, including the supplied CSV, the scored export and rebuildable artifacts. Include the scored `data/records.jsonl` in the assessment submission. Confirm how to deliver it and check applicable redistribution rights before publishing data or model files.
