# Storm Desk flow

Planning status: proposed call paths. Source: [Project specification, §§5 and 7–12](PROJECT_SPEC.md#5-ingestion-and-extraction). Module names describe planned ownership. Update these paths once actual entry points and call order exist. Runtime never runs the assessment evaluation pipeline.

## Startup and read resources

| Entry | Planned path | Failure behavior |
| --- | --- | --- |
| Documented startup command | Load configuration → verify prepared data/version compatibility → load DuckDB → load or rebuild inexpensive enabled search index → start API and frontend. | Surface incomplete data readiness. Do not run 300 extraction calls on startup. |
| `GET /health` | Read prepared data readiness and inference state separately → return typed health. | Ready data can coexist with unavailable inference. |
| `GET /dataset` | Read prepared metadata → compute report count, dates, coordinate coverage, and status counts. | Return a processing error if prepared data cannot supply the summary. |
| `GET /reports/{id}` | Lookup source ID → assemble original text, metadata, extracted values and source evidence → validate and serialize. | Return not found for an unknown ID when data is ready. |
| Optional `GET /reports` | Validate implemented filters/page options → query prepared data → return rows and pagination metadata. | Optional contract under D-07. Baseline report inspection works via ID. |

## Offline preparation

Implemented so far: `load_reports(path)` in `backend/ingestion/load.py` checks the header, parses each row into a `SourceReport`, and raises `ValueError` naming the first invalid row. `StormRecord` in `backend/schemas/storm.py` validates one export line on its own, and `validate_against_source(record, report)` then checks the report ID and exact quote substrings. No command calls them yet. The rest of this path is planned.

Explicit ingestion command → CSV validation → model A raw extraction → typed validation → deterministic normalization → final record/evidence checks → checkpoint and strict export → DuckDB and local search preparation. Invalid model output may trigger bounded correction. If required evidence cannot be established, preserve uncertainty and failure status. Do not accept the export until every input ID is represented exactly once. See the [extraction specification](data-extraction-specification.md).

## Question request

```mermaid
flowchart TD
    Ask[POST ask] --> Input[Validate request and prepared data]
    Input --> Planner[LLM planner and plan validation]
    Planner -->|invalid output| Repair[At most one planner repair]
    Repair --> Check{Resolved valid plan?}
    Check -->|yes| Route{Validated route}
    Check -->|no| Error[Operational error or supported clarification]
    Planner -->|valid output| Route
    Route -->|analytical| SQL[Compile and run exact SQL]
    Route -->|hybrid when enabled| Hybrid[Run exact SQL then fetch scoped result evidence]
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
3. Analytics operates over all eligible report IDs and retains the exact matching cohort, typed calculations, coverage, group contributors and ties. Retrieval filters first and yields report-level ranked matches. If hybrid is enabled, it uses SQL and then fetches evidence within the analytical result scope. Disabled dynamic analytics has no execution path in the baseline.
4. Assess answerability and assemble exact quotes, claim links, result scope and map points. Match and contributor sets are independent, and coordinates are relevant only for plotting.
5. Final validation checks numbers, evidence, and correspondence to the actual result. Return a typed completed outcome or a safe operational error. A valid partial result may be returned with an explicit limitation.

Request state tracks `question`, `plan`, `eligible_ids`, query trace, typed computation, retrieved reports, evidence, answerability, validation errors, and the final response. State belongs to the current request. The app question workflow does not change prepared data.

## Report inspection and evaluation entry points

An answer citation, table row, or map pin selects one source ID. The page calls `GET /reports/{id}` and opens the same evidence viewer. The table is still available if the map cannot render.

Offline evaluation runs model B reference generation → deterministic checks → independent model C audit before predictions → freeze or quarantine → run application model A → deterministic comparison and qualitative model C judging → report metrics and failed cases. If the full eligible cohort for an extracted-field metric lacks audited labels, restrict the reference question or mark it unverified. See the [technical design](technical-design-document.md#evaluation-and-verification).
