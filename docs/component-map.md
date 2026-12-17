# Storm Desk component map

The runtime, preparation and evaluation parts are implemented. See the related documents for file ownership and execution order. [Project specification, §§3, 7–9 and 13.2](PROJECT_SPEC.md#3-architecture-and-scope), [File layout](file-folder-structure.md), [Flow](flow.md)

```mermaid
flowchart TD
    Page[Question and results page] --> Client[API client]
    Page --> Table[Matching report table]
    Page --> Map[Leaflet map]
    Page --> Viewer[Report evidence viewer]
    Table --> Viewer
    Map --> Viewer
    Client --> HTTP[FastAPI endpoints]
    HTTP --> Graph[Question workflow]
    HTTP --> Store[(Prepared report store)]
    Graph --> Planner[Structured planner]
    Graph --> Analytics[Compiler and analytics executor]
    Graph --> Retrieval[Filtered narrative retrieval]
    Graph --> Evidence[Answer and evidence validation]
    Analytics --> Store
    Retrieval --> Store
    Retrieval --> Index[Local search index]
    Evidence --> Store
    Planner --> Inference[Application inference adapter]
    Graph --> Inference
    Offline[Offline ingestion and preparation] --> Inference
    Offline --> Store
    Offline --> Index
```

## Runtime

| Component | Responsibility | Boundary |
| --- | --- | --- |
| Question and results page (`frontend/src/App.tsx`, `Exchange.tsx`, `api.ts`) | Holds the question, earlier turns, current response, loading/error state, and selected report ID. Sends the last five turns with a follow-up. | Reads data from the API client. Does not calculate storm metrics or source coverage for answers. |
| Matching report table (`ReportTable.tsx`) | Shows the complete result cohort with sorting and pages, and first the reports that the answer uses. Shows the main columns and the cited ones first, every column on request. A closed second table lists the reports that a filter could not check. | Uses the response's matching IDs and the rows of `GET /reports`. Missing coordinates do not remove rows. Display edits do not recalculate the answer or alter the underlying answer cohort. |
| Leaflet map (`ReportMap.tsx`) | Shows only valid map points, over bundled country and US state outlines, with pan and zoom. | A pin selects the same report ID that the table and evidence links use. |
| Report evidence viewer (`ReportViewer.tsx`, `text.ts`) | Shows original text, metadata or narrative provenance, and marks every cited quote of the report with its field label. | Loads report detail by ID from the shared API client. |
| FastAPI endpoints and schemas (`backend/main.py`, `backend/schemas/api.py`) | Validate HTTP input, expose startup readiness and report metadata, serialize typed responses. | Validate at the boundary and delegate question execution to the workflow. No prompt logic in route adapters. |
| Planner and workflow (`backend/workflow/followup.py`, `planner.py`, `checks.py`, `ask.py`) | Complete a follow-up question, derive the plan with the inference adapter, check enabled capabilities, and run the route. | One LLM planner supplies interpretation. Deterministic dispatch selects execution using the validated plan. |
| Metric registry, compiler and executor (`backend/schemas/plan.py`, `backend/analytics/engine.py`) | Define supported metrics and allowed operations, bind SQL values, and compute exact results with coverage and contributors. | Operate on read-only DuckDB prepared data. Never accept model-generated SQL or count search hits as full results. |
| Retrieval (`backend/retrieval/lexical.py`, `semantic.py`) | Rank eligible IDs with BM25, and fuse it with the embedding ranking if vectors are stored. | Uses only report IDs and original narratives from the compatible prepared artifacts. |
| Answer and evidence validation (`backend/workflow/ask.py`, `render.py`) | Assemble typed results, enforce answerability and coverage, render analytical templates, and verify quotes and provenance. | No unsupported value or quote is forwarded. Synthesis can describe evidence but cannot calculate numeric results. |
| Inference adapter | Wraps model/backend configuration and structured model calls. `backend/llm/provider.py` creates the paid `OpenRouterProvider` for follow-ups, planning and synthesis, and for the extraction, which can use another Claude model. | Separates application, benchmark generator, and evaluator identities. No web/search tools or external storm evidence. |
| One-command start (`backend/__main__.py`) | Opens or rebuilds the prepared data, builds the page, and serves the page and the API on one port. | Never starts an extraction. |

## Offline

| Component | Responsibility |
| --- | --- |
| CSV loader and extraction runner (`backend/ingestion/load.py`, `extract.py`) | Parse source columns, preserve narrative text, and request raw candidates and evidence from model A. |
| Normalizer and validators (`backend/ingestion/normalize.py`) | Apply PDF-only conversion, evidence/enum validation, and report-level selection. Flag ambiguous or failed fields. |
| Export and artifact preparation (`backend/ingestion/prepare.py`) | Produce strict `records.jsonl`, validate coverage, and publish the DuckDB table and search index as one set. |
| Hand corrections (`backend/ingestion/correct.py`) | Change single fields of `records.jsonl` and their audit entries after a person's check, with quotes that must stand in the report, without asking a model again. |
| Prepared store (`backend/store.py`) | Define and build the table, and open a set only if its hashes, code version and report IDs match. Also used at runtime. |
| Lexical index (`backend/retrieval/lexical.py`) | Build, store and search BM25 over original narratives, restricted to eligible IDs. Also used at runtime. |
| Benchmark (`evaluation/benchmark.py`, `models.py`) | Models B and C label all reports and read all questions on their own. Accept what both reach, quarantine the rest, and freeze the files. |
| Reference calculation (`evaluation/reference.py`) | Compare the labels and calculate every expected number. Shares no code with the app's normalization or SQL. |
| Scoring (`evaluation/evaluate.py`) | Run the app on the frozen questions, compare with code, and let model C judge passages and summaries. |

The browser depends on API contracts. HTTP handlers call workflows and report data access, and workflows call analytics, retrieval, evidence validation and inference. The evaluation harness consumes interfaces or outputs. It has no call path in normal question answering.
