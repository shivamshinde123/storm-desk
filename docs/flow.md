# Storm Desk flow

Status: offline preparation and the question workflow are implemented. The HTTP API and the page are implemented. Source: [Project specification, §§5 and 7–12](PROJECT_SPEC.md#5-ingestion-and-extraction). Module names describe planned ownership. Update these paths once actual entry points and call order exist. Runtime never runs the assessment evaluation pipeline.

## Startup and read resources

| Entry | Path | Failure behavior |
| --- | --- | --- |
| `uvicorn backend.main:app` | `lifespan` → `inference.check` sets up the provider in a background thread. No data is loaded. | The app starts without data or a model, and `/health` says so. |
| `python -m backend` | Takes port 8000 → `prepare_data` opens the prepared set, or runs `prepare --from-export` if it is missing or stale → `build_page` runs `npm install` and `npm run build` → `add_page` serves `/` and `/assets` → Uvicorn. | Stops before any work if the port is busy, and names a missing file, a missing npm or a failed step. Never starts an extraction. |
| `GET /health` | `store.open_prepared` → `inference.check` retries a missing provider in the background → last known state. | 503 for unusable data. Ready data can coexist with unavailable inference. |
| `GET /dataset` | `open_data` → count reports, dates, coordinate coverage and statuses in SQL. | 503 `data_not_ready`. |
| `GET /reports/{id}` | `open_data` → one row by ID → values paired with `field_evidence` → `ReportDetail`. | 404 for an unknown ID, 503 without data. |
| `POST /ask` | Validate `Question` → `open_data` → `inference.provider()` → `ask` → `Answer`. | `known_failure` maps `ArtifactError`, `ProviderError`, `PlanError`, `EvidenceError` and anything else to a safe envelope. `limit_reached` adds the time at which a `LimitReached` ends. `Watched.for_question` gives `ask` a copy of the provider that counts its own cost. `OpenRouterProvider._post` tries the free model. When OpenRouter says that the free requests of the account are used up (`_free_limit`), it asks `may_pay` and sends the request to the paid Claude model with `_pay`. `may_pay` is false once the client has closed the connection. The cost goes to the log. |
| `GET /reports` | `open_data` → one row per report → empty fields checked against `field_status` → `ReportRow` list. | 503 without data. |
| Page load | `App` → `GET /reports` → table and map of all reports. | Without the reports, the table area shows the error with a retry. Questions stay possible, and a later answer loads the rows again. |

## Offline preparation

Implemented so far: `load_reports(path)` in `backend/ingestion/load.py` checks the header, parses each row into a `SourceReport`, and raises `ValueError` naming the first invalid row. `StormRecord` in `backend/schemas/storm.py` validates one export line on its own, and `validate_against_source(record, report)` then checks the report ID and exact quote substrings.
Pilot command: `uv run python -m backend.ingestion.extract [REPORT_ID ...]`, with eight default IDs. `main` → `load_reports` → `provider.for_extraction` (`ExtractionProvider` if `EXTRACTION_MODEL` is set, otherwise `from_env`, which picks the provider from `LLM_PROVIDER`; Ollama checks the address and that the model is installed and local, OpenRouter checks the key and that the model is free and enforces a schema) → `run_reports(reports, provider, checkpoints)` → `extract_report` for each report → one JSON status line.

`extract_report(report, provider, checkpoints)` builds the checkpoint identity and loads matching raw replies. For each of at most three attempts it uses the saved reply to the same request or calls `provider.chat` and saves the reply. `_read` checks the report ID, merges a correction into the earlier reply and parses `RawExtraction`. `_assess` runs `normalize_*` for each field → `StormRecord` → `validate_against_source`. If problems remain, `_correction` asks for the open fields only. The loop stops when none remain. Then `_second_reading` shows the model the report, the best record so far and the points of `normalize.doubts`, and asks for the whole record again. The same loop checks that reply, with one correction. It replaces the first record only if it has no more open problems. The result is saved and returned as an `ExtractionResult`. `ProviderError` means that inference did not run. `run_reports` yields that report without a result and continues.

Preparation command: `uv run python -m backend.ingestion.prepare [--from-export | --check]`.

1. Without options, `_extract` → `load_corpus` (300 unique reports) → `run_reports` for all of them, with one status line each. If any report is failed or pending, it prints a summary with `"published": false` and the command exits with 1.
2. `prepare(results)` takes `write_lock(directory)` and holds it through step 6. It hashes and loads the CSV, and serializes the records and the audit. `prepare()` for `--from-export` reads both files instead.
3. `read_export` validates the bytes against the CSV. `_read_audit` rejects a failed or pending entry and keeps those that match a record and its narrative.
4. With `EMBED_MODEL`, `provider.embed` returns one vector per narrative. `store.build` writes a new DuckDB file, with those vectors if there are any, and a BM25 index under an unused name.
5. After extraction, the audit and then `records.jsonl` are replaced atomically. The manifest is always replaced last.
6. `store.open_prepared` checks the published set, `summarize` counts its statuses, and `remove_other_builds` deletes older builds. `main` prints the summary after the lock is released.

`--check` runs only `open_prepared` and `summarize`, without the lock. Runtime code reads prepared data only through `open_prepared()`, which returns a read-only `connection` and an `index` or raises `ArtifactError`. `index.search(query, eligible_ids, limit)` ranks inside the IDs that a DuckDB filter selected.

The overall path is: explicit ingestion command → CSV validation → model A raw extraction → typed validation → deterministic normalization → final record/evidence checks → checkpoint and strict export → DuckDB and local search preparation. Invalid model output may trigger bounded correction. If required evidence cannot be established, preserve uncertainty and failure status. Do not accept the export until every input ID is represented exactly once. See the [extraction specification](data-extraction-specification.md).

## Question request

Implemented entry: `ask(question, prepared, provider, trace_id=None, history=())` in `backend/workflow/ask.py` returns an `Answer`. `POST /ask` calls it. From the command line: `uv run python -m backend.workflow.ask "QUESTION"`, with `--source`, `--export` and `--prepared` for another prepared set. Each further question on the command line can be a follow-up to those before.

0. Only with `history`: `followup.standalone` returns a message unchanged if it is a question of its own (`_is_new`). Otherwise it sends the follow-up prompt with the earlier turns, each answer cut to 1,500 characters and followed by the county, state and date of up to ten reports that it names. `_check` refuses a question that loses or invents a detail, and one repair follows. `NeedsClarification` becomes a question to the user: from the model if a reference is open, from `_dropped` if a limit of the last question is gone, and as a request for the complete question if the repair failed too. `_SMALL_TALK` gets a hint before any model call. The steps below see only the complete question, and `Answer.question` returns it.
1. `ask` opens one DuckDB cursor and calls `make_query`. That sends the planner prompt, validates the reply as a `Plan`, and calls `engine.resolve` to type each filter value and check that the question states it. `checks.check_conditions` then refuses a plan that ignores, changes or misplaces a plain condition of the question. One invalid reply gets one repair, and a second raises `PlanError`. A hail comparison without an authorized size raises `NeedsClarification`, which becomes a question to the user.
2. `clarification` and `unsupported` return here, without IDs.
3. `analytical`: `engine.execute` selects the cohort, then runs the aggregate, group or list query. `render.answer` writes the text and `render.limitations` the caveats. `_evidence` loads one reference per contributor and field, and raises `EvidenceError` if a stored quote is not in its report.
4. `hybrid`: the analytical steps, then `_rank` and `_read` over the reports that the result is about. If reading fails, the calculated part is returned as partial.
5. `retrieval`: `engine.select_cohort` filters, `_rank` orders, and `_read` asks the model for claims. `passage` checks each quote and extends it to full sentences. Valid passages are kept, followed by the words of the question that they leave open, if the model names some and code finds them as whole words in what the user typed. The answer is then `partially_answerable`. If none is valid, there is one repair, and then `EvidenceError`. An empty list counts as "not described" only if no quote failed before.
6. `_map_points` adds the matching reports with a valid coordinate pair.

`ProviderError`, `PlanError` and `EvidenceError` mean that processing failed. The caller must not present them as missing facts.

```mermaid
flowchart TD
    Ask[POST ask] --> Input[Validate request and prepared data]
    Input -->|first question| Planner[LLM planner and plan validation]
    Input -->|with earlier turns| Rewrite[Rewrite as one complete question and check it]
    Rewrite --> Planner
    Planner -->|invalid output| Repair[At most one planner repair]
    Repair --> Check{Resolved valid plan?}
    Check -->|yes| Route{Validated route}
    Check -->|no| Error[Operational error or supported clarification]
    Planner -->|valid output| Route
    Route -->|analytical| SQL[Compile and run exact SQL]
    Route -->|hybrid| Hybrid[Run exact SQL then fetch scoped result evidence]
    Route -->|retrieval| Search[Filter eligible IDs then rank narratives]
    Route -->|unsupported or ambiguous| State[Determine answerability]
    SQL --> State
    Hybrid --> State
    Search --> State
    State --> Compose[Compose answer and validate evidence]
    Compose -->|valid| Response[Return answer and matching report sets]
    Compose -->|invalid| Fallback[Validated fallback or processing error]
```

1. The browser submits a question. FastAPI validates the body and invokes the workflow with the enabled route capabilities and current prepared artifacts.
2. The planner provides a typed interpretation. Validate route, filters, operation, metric, grouping and compatible options before dispatch. Invalid plan output gets one repair attempt if possible. A domain ambiguity that can be identified becomes a focused clarification.
3. Analytics operates over all eligible report IDs and retains the exact matching cohort, typed calculations, coverage, group contributors and ties. Retrieval filters first and yields report-level ranked matches. Hybrid uses SQL and then fetches evidence within the analytical result scope. Disabled dynamic analytics has no execution path in the baseline.
4. Assess answerability and assemble exact quotes, claim links, result scope and map points. Match and contributor sets are independent, and coordinates are relevant only for plotting.
5. Final validation checks numbers, evidence, and correspondence to the actual result. Return a typed completed outcome or a safe operational error. A valid partial result may be returned with an explicit limitation.

Request state tracks `question`, `plan`, `eligible_ids`, query trace, typed computation, retrieved reports, evidence, answerability, validation errors, and the final response. State belongs to the current request. The app question workflow does not change prepared data.

## Page

`frontend/src/main.tsx` renders `App`, which holds the turns, the waiting question and the open report.

1. `ask` sends the question with the last five turns, as the API returned them. A failed question stays visible with a retry, and is no turn.
2. The answer becomes a turn, and `Exchange` shows it. If the app asks back, the question field keeps the focus.
3. If the latest answer has a `match_scope`, the table and map show its matching reports, with those that the answer uses first and filled. An unanswered search can match reports and use none. Otherwise they show all reports.
4. `New conversation` cancels a waiting request and clears the turns.

`ReportMap` is loaded apart, with the outlines that it draws. If it cannot load or start, `MapBoundary` shows a message and the rest works.

## Report inspection and evaluation entry points

An answer citation, table row, or map pin selects one source ID. The page calls `GET /reports/{id}` and opens the same evidence viewer, which marks the cited quotes in the text and the cited metadata in the record. A report that the answer does not cite shows the quotes behind its extracted values. The table is still available if the map cannot render.

Offline evaluation has two commands. Neither is part of answering a question.

1. `evaluation.benchmark` never reads the app's output. `make_labels` lets models B and C label all reports, and both read a report again if they differ. `make_questions` lets B write questions with a structured meaning, C reads only the question, and `reference.calculate` runs both meanings over the agreed labels. For text and unanswerable questions, both models scan all reports. `make_follow_ups` does the same with conversations. What both agree on is written to `data/evaluation/` with a hash of each file, and the rest goes to `quarantine.jsonl` with a reason.
2. `evaluation.evaluate` stops if a frozen file changed. `run_app` asks each question through the same `ask` as the API, and follow-ups after the app's own first answer. Code then compares values, reports, quotes and statuses, and C judges passages, values and summaries. The report goes to `data/evaluation/runs/`.

Model replies are kept, so a run that meets the request limit continues where it stopped. See the [technical design](technical-design-document.md#evaluation-and-verification).
