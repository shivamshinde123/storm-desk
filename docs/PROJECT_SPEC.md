# Storm Desk
## Technical project specification, implementation plan and evaluation strategy

**Version:** 1.1 · **Status:** Proposed design, pre-implementation · **Prepared:** December 12, 2026  
**Source materials:** `ASSIGNMENT(1).pdf` (3 pages), `storm_reports.csv`, and the project design discussions.  
**Audience:** Developer, AI coding agent, and technical reviewer.

> **Design principle:** The LLM interprets questions, extracts evidence, classifies text and explains findings. Python and DuckDB perform every numerical operation. Every factual answer is traceable to the supplied reports. The supplied CSV and assignment PDF are the only sources of storm-domain data, definitions, conversion rules and evaluation evidence. No external weather data or domain references may be consulted, including by benchmark and evaluator models. When information is missing, the application explicitly communicates the limitation instead of inventing an answer.

This document is a comprehensive internal implementation specification. It is not a claim that the application has been built, that models have been benchmarked, or that any evaluation target has been achieved. The short, submission-ready planning draft is included in Section 15; the assignment requires the final `PLAN.md` to be written before coding and to remain 10–20 lines long.

## Contents

1. [Project overview and assignment requirements](#1-project-overview-and-assignment-requirements)
2. [Dataset analysis](#2-dataset-analysis)
3. [Architecture and scope](#3-architecture-and-scope)
4. [Data contracts and storage](#4-data-contracts-and-storage)
5. [Ingestion and extraction](#5-ingestion-and-extraction)
6. [Normalization and missing data](#6-normalization-and-missing-data)
7. [Text retrieval and metadata filtering](#7-text-retrieval-and-metadata-filtering)
8. [Question-answering workflow](#8-question-answering-workflow)
9. [Analytical execution and response grounding](#9-analytical-execution-and-response-grounding)
10. [Abstention and uncertainty](#10-abstention-and-uncertainty)
11. [API and user experience](#11-api-and-user-experience)
12. [Evaluation framework](#12-evaluation-framework)
13. [Technology stack and repository structure](#13-technology-stack-and-repository-structure)
14. [Security, reliability and reproducibility](#14-security-reliability-and-reproducibility)
15. [Development plan and AI-agent collaboration](#15-development-plan-and-ai-agent-collaboration)
16. [Delivery and demonstration](#16-delivery-and-demonstration)
17. [Risks, assumptions and future extensions](#17-risks-assumptions-and-future-extensions)
18. [References](#18-references)

---

## 1. Project overview and assignment requirements

### 1.1 Problem statement

An insurance underwriter needs to interrogate 300 real US storm reports using natural-language questions, without reading every narrative individually. The application should support search, reliable aggregation, qualitative explanations, and inspection of original evidence. The input CSV provides geographical and temporal metadata but places most weather characteristics and impacts inside free-form narratives.

A conventional vector RAG system is insufficient for exact analytics: top-K semantic retrieval can omit relevant records, and a model may miscalculate even when given all the relevant numbers. Storm Desk will combine a validated structured extraction layer, an analytical engine, and retrieval over original text. A single LLM-based planner selects the appropriate execution path for each question.

The product is an evidence-based exploration tool for these 300 reports, not a comprehensive storm climatology, insurance claims database, loss forecasting system, or automated underwriting decision engine.

### 1.2 Mandatory assignment deliverables

| Requirement | Deliverable / acceptance criterion | Source |
|---|---|---|
| Plan before coding | `PLAN.md`, 10–20 lines, ordered tasks, time estimates, and AI-agent delegation | PDF p. 1 |
| Extract reports | `records.jsonl`: one line per input report, prescribed fields and exact evidence | PDF pp. 1–2 |
| Answer questions | Small API; search text for retrieval questions; deterministic calculations for analytical questions | PDF p. 1 |
| Ground answers | Report IDs and exact supporting words; acknowledge unavailable information | PDF p. 1 |
| Show results | One web page containing question input, answer/sources, matching-report table and map | PDF p. 1 |
| Map | No pin for records lacking coordinates; retain those records in the table | PDF p. 1 |
| Tool restrictions | Free/open-source tools or free inference tiers; no credentials in the repository | PDF p. 2 |
| Evidence restrictions | Use only the supplied CSV for event facts and the assignment PDF for domain rules; no external weather data, glossaries, coded event figures, browsing or external enrichment | PDF p. 2 |
| Time budget | Aim for four hours; stop at six; if unfinished, describe next steps in three lines | PDF p. 2 |
| Submission | Repository link, one-command startup README, JSONL, plan and actual agent prompts, three-minute recording; reply within seven days | PDF p. 3 |
| Live review | Fifteen-minute call: run the app, answer three new questions, make one small change with an AI tool | PDF p. 3 |

### 1.3 Scoring and priorities

| Scoring category | Points | Design response |
|---|---:|---|
| Record quality | 35 | Strict schema, source evidence, normalization, missing-value handling, validation |
| Answers | 25 | Correct plans, complete analytical scope, deterministic computation, grounded sources and abstention |
| Non-technical usability | 20 | Clear answer, readable evidence, interactive map and table, useful limitations |
| Planning and AI collaboration | 20 | Concise plan, actual prompts, small reviewable tasks, tests and transparent trade-offs |
| **Total** | **100** | |

Record and answer quality jointly represent 60% of the available points. Evaluation and validation therefore take priority over additional infrastructure.

### 1.4 Scope and product capabilities

| Priority | Capability |
|---|---|
| P0 — required | Extract all 300 records in the required schema; validate evidence; analytical queries; original-text search; hybrid analytics plus explanation; follow-up questions; source IDs/quotes; abstention; API; UI; map; submission materials |
| P0 — correctness | Null versus zero; wind/hail normalization; deterministic maxima and arithmetic; missing-data coverage; no numerical invention |
| P1 — proposed quality improvements | LLM planner, filtered BM25/vector retrieval, textual `remaining_information`, regression evaluation including abstention recall and precision |
| P2 — stretch | Dynamic extraction plus analytics for fields not in the assignment, cached ad hoc attributes, full retrieval ablation, richer automated evaluation dashboard |
| Out of scope | External weather data, domain reference tables, coded event figures, external event enrichment, predictions, insured-loss estimates, multiple autonomous agents, complex production infrastructure |

## 2. Dataset analysis

### 2.1 Verified input profile

The following statistics were calculated directly from the attached CSV while preparing this document, not inferred from the assignment description.

| Statistic | Observed value |
|---|---:|
| Rows | 300 |
| Columns | 8 |
| Unique report IDs | 300 |
| Distinct states | 44 |
| Date range | 2025-01-05 to 2025-12-31 |
| Reports with valid latitude and longitude | 197 |
| Reports missing both coordinates | 103 |
| Duplicate exact narrative strings | 0 |
| Narrative lengths | 200–4,495 characters |
| Median narrative length | 325 characters |
| Total narrative characters | 138,372 |

These are counts of records, not necessarily counts of independent meteorological events. A storm can be reported more than once in different locations or at different times. The dataset is a limited sample, and report frequencies must not be treated as a population-level risk rate.

### 2.2 Input data dictionary

| Column | Type after validation | Meaning | Missing rows |
|---|---|---|---:|
| `id` | String | Stable report identifier, primary key | 0 |
| `state` | String | State from source CSV | 0 |
| `county` | String | County/reporting area as supplied | 0 |
| `date` | Date | Source event date | 0 |
| `time` | Time | Source event time; do not invent timezone | 0 |
| `lat` | Nullable float | Source latitude | 103 |
| `lon` | Nullable float | Source longitude | 103 |
| `text` | String | Original NOAA narrative | 0 |

Preserve the exact original `text`, including punctuation and spacing, for quote matching. Use derived cleaned text for indexing only. Do not impute coordinates, rewrite narrative facts, or deduplicate distinct report IDs merely because they describe similar events.

### 2.3 Representative source records

| ID | Verified facts from original narrative | Implication for extraction |
|---|---|---|
| SD-0001 | EF-2 tornado; estimated peak wind 115 mph; path length 6.4 miles; damage to a house and barns | Normalize rating; categorize damage; preserve path length in residual text |
| SD-0002 | 65 MPH reported gust; separate 55 mph gust reported via a mesonet site; brown out and quarter-mile visibility | Retain candidates internally; choose 65 mph in required field; quarter-mile visibility is not quarter-sized hail |
| SD-0033 | Two fatalities; outflow winds described as 39 to 48 knots | Preserve evidence and normalize upper wind value to 55.2 mph using assignment factor |
| SD-0044 | Hail range from golf ball to DVD-size; no damage reported | Unsupported size descriptor requires a documented policy; do not invent a diameter |
| SD-0117 | Hail from pennies to ping pong ball size; vehicle damage | Preserve the source wording; numeric maximum is unsupported under the assignment-only policy |
| SD-0281 | Ambiguous marble-size report; narrative estimates largest hail around a quarter | Honor the report's explicit interpretation rather than invent a marble diameter |

## 3. Architecture and scope

### 3.1 High-level architecture

```mermaid
flowchart LR
    CSV[Storm reports CSV] --> ING[Ingestion and validation]
    ING --> EXT[LLM extraction]
    EXT --> NORM[Python normalization and evidence checks]
    NORM --> JSON[Required records.jsonl]
    JSON --> DB[(DuckDB)]
    ING --> DB
    EXT --> RES[Remaining information text]
    RES --> DB
    ING --> IDX[BM25 and embedding index]
    UI[React underwriting dashboard] <--> API[FastAPI]
    API --> GRAPH[LangGraph question workflow]
    GRAPH --> DB
    GRAPH --> IDX
    GRAPH --> LLM[LLM planner and grounded explanation]
    GRAPH --> VALID[Answer validation]
    VALID --> API
    ING -.-> EVAL[Evaluation and regression tests]
    GRAPH -.-> EVAL
```

Separate ingestion from answering. The ingestion pipeline prepares reusable structured data and indexes offline. The question-answering pipeline is executed for each question. The application should consume pre-generated artifacts at startup rather than re-extracting all 300 reports each time.

### 3.2 Responsibility boundary

| Responsibility | LLM | Deterministic code |
|---|:---:|:---:|
| Extract raw source facts, evidence and candidate measurements | Yes | Validate |
| Classify event type and damaged assets | Yes | Validate allowed values |
| Generate short summary and residual text | Yes | Validate constraints and quotes |
| Interpret user intent and choose route | Yes | Validate plan and dispatch |
| Convert units and compare measurement candidates | No | Python |
| Counts, sums, averages, percentages, ranks, differences | No | DuckDB/Python |
| Search and scoring of candidate text | Query interpretation | BM25, embeddings, NumPy |
| Synthesize qualitative evidence | Yes | Verify source references |
| Format computed results | Template only, if needed | Python |
| Abstention | Semantic answerability assessment | Data availability checks and final enforcement |

Deterministic dispatch after an LLM routing decision is intentional. Deterministic keyword rules do not determine the question's meaning; the validated structured plan does.

### 3.3 Architecture decisions

| Decision | Rationale |
|---|---|
| One primary record per report | Matches the explicit output contract and automatic grading |
| Internal candidate observations, not a required child-table architecture | Multiple wind/hail measurements are needed during extraction; the final record uses the requested maximum |
| `remaining_information` as text | Preserves facts that do not fit the schema without creating a separate table |
| Original full narrative retained | Ultimate source of truth; supports future extraction and evidence inspection |
| DuckDB embedded analytics | Lightweight SQL engine for 300 records; no server required |
| Hybrid lexical and semantic search | Complement exact terms with semantic similarity; test whether fusion helps |
| NumPy vector search initially | Exhaustive scoring of 300 vectors is simple and allows exact ID filtering; FAISS optional |
| LangGraph for query orchestration | Explicit conditional routes, retries, shared state and per-node evaluation |
| Single LLM planner, no multi-agent system | Sufficient for the task and easier to debug live |
| Validated query plan compiled into SQL | Safer and more testable than unbounded model-generated queries; constrained Text-to-SQL remains an extension |
| Paid OpenRouter inference | Every request is paid from the owner's OpenRouter credit with Claude Haiku or Sonnet; Ollama and free models were removed (project owner, 2026-12-16, after checking the free-tools rule with the company) |

## 4. Data contracts and storage

### 4.1 Required JSONL output

Follow the exact field names and allowed categories from PDF pp. 1–2. Each scalar extraction is a `value`/`quote` object. `damaged` is an array of value/quote pairs as shown in the worked example. `summary` is a plain sentence, at most 30 words. `id` is copied from the CSV and is not an extracted fact.

| Field | Value type | Interpretation |
|---|---|---|
| `id` | String | Original report ID |
| `event_type` | Nullable enum | Closest supported event type |
| `deaths` | Nullable nonnegative integer | Explicit people killed |
| `injuries` | Nullable nonnegative integer | Explicit people injured; zero only when explicitly stated |
| `property_damage_usd` | Nullable nonnegative number | Stated monetary property damage in USD |
| `hail_size_in` | Nullable positive number | Largest supported hail diameter, in inches |
| `wind_speed_mph` | Nullable nonnegative number | Highest supported wind speed after normalization |
| `tornado_rating` | Nullable enum | `EF0`, `EF1`, `EF2`, `EF3`, `EF4`, `EF5` |
| `damaged` | Array of value/quote pairs | Permitted damaged asset categories |
| `summary` | String | One grounded sentence, maximum 30 words |

Allowed event types (23):

```text
Avalanche, Blizzard, Coastal Flood, Debris Flow, Drought, Dust Storm,
Excessive Heat, Extreme Cold/Wind Chill, Flash Flood, Flood, Hail, Heat,
Heavy Rain, Heavy Snow, High Wind, Ice Storm, Lightning, Rip Current,
Strong Wind, Thunderstorm Wind, Tornado, Wildfire, Winter Storm
```

Allowed damaged asset categories:

```text
homes, mobile homes, businesses, schools, churches, farm buildings,
vehicles, trees, power lines, roads, bridges, crops, boats, other
```

Proposed empty damaged representation: `[]` when no supported category is identified, consistent with the example's array type. The PDF does not explicitly demonstrate an empty array; this is an assumption to document or clarify. Internally distinguish explicit no damage, unknown damage and extraction failure where useful.

### 4.2 Example record from actual data

The following is a manually constructed design example for `SD-0001`, checked against the source narrative. It is not an output from a completed extractor.

```json
{
  "id": "SD-0001",
  "event_type": {"value": "Tornado", "quote": "An EF-2 tornado"},
  "deaths": {"value": null, "quote": null},
  "injuries": {"value": null, "quote": null},
  "property_damage_usd": {"value": null, "quote": null},
  "hail_size_in": {"value": null, "quote": null},
  "wind_speed_mph": {"value": 115, "quote": "The estimated peak wind was 115 mph."},
  "tornado_rating": {"value": "EF2", "quote": "EF-2"},
  "damaged": [
    {"value": "homes", "quote": "take the roof off of a house"},
    {"value": "farm buildings", "quote": "a barn, and completely destroyed another barn"}
  ],
  "summary": "An EF2 tornado with estimated 115 mph winds damaged a house and barns in Stoddard County, traveling 6.4 miles."
}
```

Write each complete object as a single JSONL line, using proper JSON serialization to escape newlines and quotes. Do not include the following internal-only metadata in the scored JSONL unless the evaluator explicitly permits additional keys.

### 4.3 Internal database and provenance

Use a single primary `storm_reports` table with one row per ID. Flatten the values for analytics while preserving quote pairs as JSON or individual quote columns. The internal database is derived from the CSV and validated JSONL.

| Internal field(s) | Storage | Purpose |
|---|---|---|
| `id`, `state`, `county`, `date`, `time`, `lat`, `lon` | Typed columns | Metadata filtering, grouping, map |
| `original_text` | TEXT | Immutable narrative, quote validation, retrieval |
| Seven scalar extracted fields | Typed nullable columns | Exact analytical operations |
| `damaged` | List/JSON | Filter by category without duplicating reports |
| `field_evidence` | JSON | Exact quote for each scalar and asset; optional source character offsets |
| `summary` | TEXT | Display convenience, not a primary evidence source |
| `remaining_information` | TEXT | Verbatim residual excerpts |
| `extraction_status` | Enum-like string | Pending, validated, partial, failed, review required |
| `field_status` | JSON | Known, not stated, ambiguous, unsupported normalization, failed |
| `extraction_model`, `prompt_version`, `schema_version`, `extracted_at` | Metadata | Reproducibility and selective reprocessing |
| `source_hash` | String | Detect changes and stale artifacts |

Use a small optional sidecar (`extraction_audit.jsonl`) for raw candidates, validation failures, uncertainty and retry logs. Keep it separate from the assignment output. There is no separate relational table for residual information.

```mermaid
erDiagram
    SOURCE_CSV ||--|| STORM_REPORTS : supplies
    STORM_REPORTS ||--|| REQUIRED_JSONL_RECORD : exports
    STORM_REPORTS ||--o{ SEARCH_ENTRY : indexes
    STORM_REPORTS ||--o| EXTRACTION_AUDIT : documents
    STORM_REPORTS {
        string id PK
        string state
        string county
        date event_date
        time event_time
        float lat
        float lon
        string original_text
        string event_type
        int deaths
        int injuries
        decimal property_damage_usd
        decimal hail_size_in
        decimal wind_speed_mph
        string tornado_rating
        json damaged
        json field_evidence
        string summary
        string remaining_information
        string extraction_status
    }
```

The diagram expresses logical relationships among artifacts; it does not require four physical SQL tables. The searchable index may contain more than one entry per report if chunking is introduced.

### 4.4 Remaining information design

The residual field is a text representation of facts that are not adequately captured by the prescribed structured fields, such as event path length, secondary measurements, closure duration, response difficulties, timing uncertainty and counts of damaged assets. For SD-0001, a useful exact excerpt is `The total path length was 6.4 miles.` For SD-0002, preserve the separate lower gust and visibility context where they are not captured by the selected maximum field.

Prefer exact source spans over paraphrasing. Internally request a list of verbatim residual spans from the extractor, validate each span against the original report, then join the spans into one text column. Repetition with structured evidence is acceptable if necessary to retain meaning. Do not mechanically delete every quote from the original text: a quoted sentence can contain additional facts, negations or qualifiers.

A residual field is not a guarantee of exhaustive extraction. The original narrative remains the authoritative fallback for retrieval, validation and dynamic extraction. Index original narratives by default; indexing residual text separately risks duplicate hits and is unnecessary initially. If residual facts recur across reports, use them to propose new schema fields later, without modifying the assignment contract.

## 5. Ingestion and extraction

### 5.1 Ingestion pipeline

```mermaid
flowchart TD
    A[Input CSV] --> B[Validate IDs, metadata and original text]
    B --> C[Preserve original narrative and metadata]
    B --> D[LLM structured extraction]
    D --> E[Raw candidates and exact evidence]
    D --> F[Residual source spans]
    E --> G[Pydantic schema and quote validation]
    G --> H[Python normalization and maximum selection]
    H --> I[Final record validation]
    F --> J[Residual span and coverage checks]
    I --> K{Valid?}
    K -->|Repairable| L[Bounded correction retry]
    L --> D
    K -->|Yes| M[Validated records.jsonl]
    K -->|Unresolved| N[Flag fields and audit failure]
    N --> M
    M --> O[(DuckDB)]
    C --> O
    J --> O
    C --> P[BM25 index]
    C --> Q[Sentence Transformer embeddings]
    Q --> R[NumPy vector index]
    M -.-> S[Extraction evaluation]
```

For unresolved fields, write nulls only as a conservative export representation if a structurally valid record can be produced; preserve the actual failure reason in the sidecar. Never present a failed extraction as evidence that a fact was absent. Verify all 300 input IDs are represented exactly once in the export; a missing or failed report is a quality defect to disclose, not a success.

### 5.2 Raw extraction schema

The inference model should return raw evidence-bearing candidates, not normalized numerical answers. An internal candidate shape might be:

```json
{
  "id": "SD-0002",
  "wind_candidates": [
    {"raw_value": "65", "raw_unit": "MPH", "quote": "65 MPH gust", "method": "reported"},
    {"raw_value": "55", "raw_unit": "mph", "quote": "A 55 mph wind gust", "method": "reported"}
  ],
  "remaining_spans": [
    "A trained spotter located 9 miles north of Goodland also reported brown out conditions with skies turning dark and visibility estimated at a quarter mile."
  ]
}
```

This is a partial internal example, not the final record. For numerical ranges, retain lower and upper raw values and qualifiers. Include all relevant candidates so Python can normalize and choose the maximum. For casualties and property damage, distinguish explicit totals, component amounts, uncertain quantities, and repeated references to the same fact; do not sum overlapping observations.

### 5.3 Extraction prompt requirements

- Provide exactly one report ID and narrative per extraction call initially; use batching only after validating that report attribution stays correct.
- Supply the complete event and asset enums, field semantics, evidence requirements, and examples of zero versus unknown.
- Require exact source substrings; no invented quotes or facts derived from model background knowledge, external weather data or coded values. Only the PDF supplies domain normalization rules. Disable browsing and external data tools for all inference roles.
- Return candidate numbers as raw strings, units, qualifiers, and evidence. Do not convert, add, rank, or round values.
- Do not derive fatalities from injury statements, wind speed from tornado rating, or property damage from asset counts.
- Distinguish actual event observations from unrelated measurements, thresholds, distances, forecasts and general commentary.
- Require one summary sentence of no more than 30 words. Ask the model to avoid adding computed figures.
- Return residual excerpts in a separate internal field; do not let it change the required export schema.

### 5.4 Validation and retries

| Check | Implementation | Failure behavior |
|---|---|---|
| Valid JSON and field types | Pydantic structured output | Retry with validation error |
| Valid categorical value | Enum validation | Retry or null/flag |
| Exact evidence | Nonempty quote and substring of original text | Retry; never silently alter quote |
| Evidence-value consistency | Verify number/unit, category and relevant context where feasible | Retry, independent model review or null/flag |
| Null pair consistency | Null value requires null quote; known value requires quote | Reject inconsistent pair |
| Numeric bounds | Nonnegative casualties/damage, positive hail, no NaN or infinity | Reject invalid candidates |
| Summary length and sentence count | Python word count, basic sentence validation with abbreviation tolerance | Regenerate or review |
| Residual span validity | Exact substring checks for all spans | Omit invalid span and flag |
| Dataset coverage | Unique input and output ID set equality | Fail export acceptance test |

Quote validity is necessary but not sufficient. A quote about two damaged homes does not justify an injury count of two. Use semantic evidence review on the evaluation sample and rule-based field checks where possible. Never normalize the source narrative for quote verification; normalize candidate data separately.

Limit retries (e.g., two repair attempts after the initial call; proposed configurable default). Cache accepted outputs keyed by narrative hash, model, prompt and schema versions. Process and checkpoint records incrementally so interruption does not lose completed work. Use bounded concurrency and respect provider rate limits. Test a representative 5–10-report pilot early to establish throughput and identify schema errors.

## 6. Normalization and missing data

### 6.1 Hail size

The assignment defines exactly three permitted object-to-diameter conversions. These are the only comparison mappings that may be used. Do not add mappings from external weather glossaries, internet research or model background knowledge.

| Descriptor | Diameter in inches |
|---|---:|
| Quarter | 1.00 |
| Golf ball | 1.75 |
| Baseball | 2.75 |

```python
from decimal import Decimal

HAIL_SIZE_IN = {
    "quarter": Decimal("1.00"),
    "golf ball": Decimal("1.75"),
    "baseball": Decimal("2.75"),
}
```

Explicit numerical measurements in inches in the supplied narrative are also valid evidence. A descriptor outside this dictionary has no authorized numerical equivalent unless that same narrative supplies an explicit supported dimension or resolves it to one of the three allowed comparisons. Preserve unsupported descriptions verbatim in `remaining_information` and internal candidate evidence; do not guess. This is a strict policy, not a configurable external lookup mode.

Normalization algorithm:

1. Extract every explicit hail measurement and comparison with supporting evidence, distinguishing hail from ice accretion, distance, rainfall and other measurements.
2. Parse numeric strings, fractions and ranges in Python. Canonicalize object aliases (`golfball`, `golf-ball`, `quarters`) before dictionary lookup.
3. Accept explicitly stated inch measurements and the three PDF mappings only. If another unit or comparison is not resolved by the supplied materials, keep it as text and flag it; do not add a conversion factor from outside the assignment.
4. Compare normalized candidates in Python and select the maximum with the exact corresponding quote.
5. If a potentially larger observation is unsupported, flag the result as uncertain. Do not claim a known smaller value is necessarily the true largest. Conservative policy: return null for the required maximum if the larger observation cannot be normalized; preserve known smaller candidates internally. This is a proposed interpretation, not an explicit grading rule.

Examples:

| Evidence | Expected handling |
|---|---|
| `quarter-sized hail` | 1.00 in |
| `golf ball-sized hail` | 1.75 in |
| `quarter to baseball sized hail` | 2.75 in |
| 1.75 in and 3.50 in in the same report | 3.50 in, with evidence for 3.50 |
| SD-0117: pennies to ping pong ball size | Null numeric maximum; preserve the original wording |
| SD-0281: report estimates largest hail around a quarter | 1.00 in, with the report's explicit estimation clause |
| SD-0044: golf ball to DVD-size | Flag uncertain maximum; do not silently invent DVD size |
| SD-0002: visibility estimated at a quarter mile | Not a hail measurement |

### 6.2 Wind speed

Use the assignment factor exactly:

`mph = knots × 1.15`

Do not replace 1.15 with a more precise scientific factor. Support case-insensitive aliases `mph`, `MPH`, `knot`, `knots`, `kt`, `kts` where present. Normalize all eligible actual-event observations before taking the maximum; preserve whether a value was estimated, measured, reported or a lower-bound phrase when available. Do not derive wind speed from EF rating alone or count forecasts/thresholds as observations.

| Input | Normalized output |
|---|---:|
| 60 knots | 69 mph |
| 70 knots | 80.5 mph |
| 60 knots and 65 mph | 69 mph |
| SD-0002: 65 mph and 55 mph | 65 mph |
| SD-0033: upper endpoint 48 knots | 55.2 mph |

Suggested implementation:

```python
from decimal import Decimal

KNOT_TO_MPH = Decimal('1.15')

def to_mph(raw_value: str, raw_unit: str) -> Decimal:
    value = Decimal(raw_value)
    unit = raw_unit.strip().lower()
    if not value.is_finite() or value < 0:
        raise ValueError('Invalid wind speed')
    if unit in {'knot', 'knots', 'kt', 'kts'}:
        return value * KNOT_TO_MPH
    if unit == 'mph':
        return value
    raise ValueError(f'Unsupported wind unit: {unit}')
```

This is illustrative normalization code. The extraction/parser must separately handle ranges, qualifiers and numeric text. Retain precision in storage and round only for display using an explicit policy (e.g., up to two decimal places, trim trailing zeros). The PDF does not specify required rounding; this should remain documented and configurable.

### 6.3 Other numerical fields

| Field | Deterministic rule | Ambiguity policy |
|---|---|---|
| Property damage | Parse explicit USD amount, thousands/millions/billions, separators and supported numeric words | No monetary guess from severity; do not sum repeated or overlapping amounts; flag ambiguous totals |
| Deaths and injuries | Parse explicit integer or unambiguous number word; zero only from explicit evidence | Unknown number such as `several` stays null; preserve qualitative fact |
| Tornado rating | Normalize `EF-2` / `EF 2` to `EF2` | Do not infer rating from wind or damage; ranges/multiple tornadoes may require review |
| Damage categories | Map evidence-supported assets into permitted labels and deduplicate categories as appropriate | Do not infer building type from context without adequate support; preserve unusual asset evidence under `other` |
| Date and time | Parse input metadata as supplied | Do not infer timezone or event duration |
| Coordinates | Validate finite values and legal range | Missing or invalid pair gets no map pin |

### 6.4 Null, zero and data-quality semantics

**Important correction:** The assignment explicitly says injuries are zero only if the narrative says none. A silent report is not a zero-injury report. The worked example also makes clear that no injuries does not imply no deaths (PDF pp. 1–2).

| Evidence | Deaths | Injuries | Interpretation |
|---|---:|---:|---|
| Buildings were damaged. | null | null | Neither count stated |
| No injuries reported. | null | 0 | Deaths unknown |
| No fatalities reported. | 0 | null | Injuries unknown |
| No fatalities or injuries occurred. | 0 | 0 | Both explicitly zero |
| Two people were injured. | null | 2 | Explicit injury count |
| One person died and three were injured. | 1 | 3 | Both counts known |
| Several people were injured. | null | null | Injuries occurred, exact count unknown |

For null scalar values export `{"value": null, "quote": null}`. Keep qualitative evidence and failure reason internally when a precise value is unavailable. Do not use `COALESCE(field, 0)` for aggregates of unknown measurements. Distinguish no matching records, all matching values unknown, some known values, and explicitly known zero. Missing coordinates only affect plotting, not eligibility for analytics or search.

## 7. Text retrieval and metadata filtering

### 7.1 Retrieval strategy

A RAG (retrieval-augmented generation) pipeline retrieves report text and gives it to an LLM for grounded qualitative synthesis. For exact analytics, use the structured table instead. For hybrid questions, use both in the necessary order.

```mermaid
flowchart LR
    A[Question] --> B[LLM query planner]
    B --> C[Explicit metadata filters]
    B --> D[Text retrieval query]
    C --> E[DuckDB eligible report IDs]
    E --> F[BM25 scoring]
    E --> G[Vector similarity scoring]
    D --> F
    D --> G
    F --> H[Rank fusion and deduplication]
    G --> H
    H --> I[Relevant original narratives]
    I --> J[Grounded synthesis with quotes]
```

BM25 helps match exact terms such as `EF2`, county names, asset categories and specific weather phrases. Embedding retrieval helps match paraphrases such as business interruption, roof destruction, or transportation disruption. Reciprocal Rank Fusion (RRF) combines ranks rather than directly combining incomparable raw scores. Example: `RRF(d) = sum(1 / (k + rank_i(d)))` with configurable `k=60`. This is a starting configuration, not a tuned result.

At ingestion, initially embed one complete original narrative per report. The longest observed narrative has 4,495 characters; embedding models can truncate long inputs, so inspect tokenizer lengths for the selected model and split overlong reports into overlapping, source-offset-preserving chunks when necessary. Aggregate chunk hits to report IDs for the table and evaluation. The baseline can use full-report BM25 even when embeddings require chunks.

### 7.2 Metadata filtering

Metadata filtering is exact selection of eligible records using structured attributes, before semantic scoring or aggregation. It is not another query route. It is a capability shared by every route.

For the question “Show me tornado reports in Missouri involving home damage,” the LLM planner can return:

```json
{
  "route": "retrieval",
  "filters": [
    {"field": "state", "op": "eq", "value": "Missouri"},
    {"field": "event_type", "op": "eq", "value": "Tornado"}
  ],
  "retrieval_query": "damage to homes and residential properties"
}
```

DuckDB identifies eligible IDs using parameterized filters. BM25/vector scoring then runs only within those IDs. The planner could additionally apply a validated exact `damaged contains homes` constraint for an explicitly requested asset category. Qualitative recall may suffer when an extracted classification is wrong; monitor this with retrieval and extraction evaluation. For a strict original-text search, source metadata filters are safer than inferred event/asset filters when extraction coverage is uncertain.

| Metadata filtering | Semantic retrieval |
|---|---|
| Exact date ranges, state/county, category or numeric condition | Similarity to the meaning of a question |
| All eligible records when filter is correct | Ranked top-K or relevance-screened subset |
| Can be used as input to exact aggregation | Do not count top-K hits as the total number of matches |
| DuckDB | Sentence Transformers, NumPy, BM25 |

For a comprehensive “show all” request, return all exact structured matches if available; otherwise perform broader retrieval and relevance checks, or explicitly label ranked results as non-exhaustive. A top-K miss is not proof that the requested information is absent from the dataset.

### 7.3 RAG without LangChain or LangGraph

The actual retrieval components do not depend on an orchestration framework. Use the model SDK for embeddings and generation, a NumPy matrix for similarity, BM25 for lexical search, and Python for assembling the evidence context.

```python
# Illustrative primitive; assumes embeddings and IDs are aligned.
import numpy as np

def vector_search(query_vector, embeddings, report_ids, eligible_ids, k=10):
    eligible = set(eligible_ids)
    mask = np.array([rid in eligible for rid in report_ids], dtype=bool)
    candidates = np.flatnonzero(mask)
    if not len(candidates):
        return []
    scores = embeddings[candidates] @ query_vector  # unit-normalized vectors
    best = np.argsort(-scores, kind='stable')[:k]
    return [(report_ids[candidates[i]], float(scores[i])) for i in best]
```

For the qualitative route, assemble the matched source report IDs and their original text into a prompt, request structured claims and source quotes, and validate those quotes. Do not provide unrelated retrieved text to analytical execution as though it were complete data.

LangGraph is recommended to coordinate the planner, retrieval, SQL execution, evidence checks and bounded retries. It does not replace embeddings, vector search, SQL, or validation. If framework setup becomes a blocker, the exact same functions can be orchestrated using ordinary Python conditional dispatch based on the LLM plan. LangChain is not required as a full framework; use model integrations only if they simplify the implementation.

## 8. Question-answering workflow

### 8.1 Routes

| Route | Question example | Execution | Priority |
|---|---|---|---|
| Structured analytical | Which state has the most tornado reports? | Validated plan → SQL over structured records | P0 |
| Qualitative retrieval | Describe damage from tornado reports in Missouri. | Filtered BM25/vector retrieval → evidence-backed explanation | P0 |
| Hybrid | What is the highest reported wind speed in Kansas, and what damage was described in that report? | SQL first → retrieve specific winning report(s) → explanation | P0 |
| Dynamic extraction + analytics (formerly unstructured analytical) | What is the average reported tornado path length in Missouri? | Exhaustive eligible narratives → ad hoc extraction → Python/SQL | P2 |
| Unsupported / clarification | Which insurance company paid the most claims? | Answerability checks → abstain or clarify | P0 |

**Follow-up questions (P0, project owner, 2026-12-13).** A user can refer to earlier questions and answers: after "What was the highest wind speed in Kansas?", "What about Texas?" and "What was damaged in that report?" must work, and so must a short reply to a clarification. Before planning, the LLM turns the follow-up and up to five earlier turns into one complete question, which then takes any route above. Deterministic checks refuse a complete question that drops or changes a state, report, date or measurement of the follow-up, or adds one that the conversation lacks. The answer always shows the complete question, so that a wrong reading is visible. The server stores no conversation.

**Asking back (P0, project owner, 2026-12-13).** If a follow-up is unclear, the app asks one short question instead of guessing or failing: when the complete question drops the event type, state or period of the question before it, when "it" can mean several reports, and when the follow-up is not understood after one repair. A question that is already complete is never questioned for this reason. A message such as "thanks" gets a hint about what to ask.

Dynamic extraction is useful for facts not included in the required fields, but the assignment does not explicitly require arbitrary ad hoc analytics. Implement this route only if the core routes work and time remains. If disabled, the planner must know it is disabled and respond honestly about the limitation; do not simulate it with a top-K count.

### 8.2 LangGraph execution diagram

```mermaid
flowchart TD
    A[User question] -->|First question| B[LLM query planner]
    A -->|Follow-up with earlier turns| A2[Rewrite as one complete question and check it]
    A2 --> B
    S[Schema, metric rules and enabled capabilities] --> B
    B --> C[Validate structured plan]
    C -->|Invalid and repairable| D[Bounded planner repair]
    D --> B
    C -->|Unrecoverable| X[Clarification or execution limitation]
    C -->|Analytical| E[Compile and validate SQL]
    C -->|Retrieval| F[Metadata filtering]
    C -->|Hybrid| G[Execute analytical step first]
    C -->|Dynamic analytics enabled| H[Enumerate all eligible reports]
    C -->|Unsupported or ambiguous| X
    E --> I[DuckDB result and contributing IDs]
    G --> I
    I -->|Hybrid evidence needed| J[Retrieve exact result report IDs]
    F --> K[BM25 and vector retrieval]
    H --> L[Per-report LLM extraction]
    L --> M[Validate and normalize candidates]
    M --> N[Deterministic aggregation]
    I --> O[Evidence and coverage assembly]
    J --> O
    K --> O
    N --> O
    O --> P[Assess answerability]
    P -->|Complete or partial| Q[Grounded explanation and deterministic formatting]
    P -->|Insufficient data| R[Abstain with reason]
    Q --> T[Validate numbers, claims and citations]
    T -->|Valid| U[API response]
    T -->|Failure| V[Safe deterministic fallback or abstention]
    V --> U
    R --> U
    X --> U
    U --> W[Answer, sources, report table and map]
```

### 8.3 LLM planner output

The planner receives the question, schema/field descriptions, enumerations, metric definitions, examples, available routes and data coverage constraints. It does not need every report in its prompt. Use structured output validated through Pydantic.

```json
{
  "route": "analytical",
  "operation": "count_reports",
  "metric": null,
  "filters": [
    {"field": "state", "op": "eq", "value": "Missouri"},
    {"field": "event_type", "op": "eq", "value": "Tornado"},
    {"field": "tornado_rating", "op": "eq", "value": "EF2"},
    {"field": "date", "op": "gte", "value": "2025-03-01"},
    {"field": "date", "op": "lt", "value": "2025-04-01"}
  ],
  "group_by": [],
  "sort": null,
  "limit": null,
  "retrieval_query": null,
  "requires_explanation": false
}
```

Allowlisted plan operations should initially include count reports, count known values, sum, average, minimum, maximum, grouped count/aggregation, sorting, top-N and supported percentages. Define the denominator of percentages explicitly. Allow only documented fields, operators and groupings. Resolve state names, dates and categories using known dataset values. For an ambiguous term such as `worst storm`, request clarification or provide clearly labeled alternatives rather than invent a severity score.

The planner's decision can be imperfect even when valid JSON is produced. Test route selection, filter completeness, operation, metric and date boundaries; permit more than one acceptable route when both satisfy the user's question.

### 8.4 Graph state and execution order

| State field | Content |
|---|---|
| `question` | Original user question |
| `plan` | Validated plan and route |
| `eligible_ids` | Metadata-filtered candidates |
| `query_trace` | Compiled SQL, parameters, operation and execution state |
| `computed_result` | Exact typed result, grouping, coverage, contributors |
| `retrieved_reports` | Original texts and ranking metadata |
| `evidence` | Claim-linked report IDs and verbatim quotes |
| `answerability` | Answerable, partial, unanswerable, clarification |
| `validation_errors` | Reasons for repair or safe fallback |
| `response` | Final typed API payload |

Hybrid execution must be sequential where the question depends on SQL results. For example, identify the state with the most tornado reports before retrieving damage descriptions in that state. Do not independently search all states and combine unrelated evidence. Handle ties explicitly rather than using `LIMIT 1` without a tie policy.

### 8.5 Dynamic extraction + analytics

```mermaid
flowchart TD
    A[Question asks about unmodeled attribute] --> B[LLM defines source-supported attribute, units and scope]
    B --> C[Validate metadata filters]
    C --> D[Enumerate all eligible report IDs]
    D --> E[Extract raw candidates and quotes per report]
    E --> F[Validate evidence and normalize with Python]
    F --> G[Temporary or cached structured results]
    G --> H[Calculate with DuckDB or Python]
    H --> I[Return result, known-value coverage and sources]
```

Example: tornado path length is not a required field. For the question “What was the average reported tornado path length in Missouri?”, first select eligible Missouri tornado reports, examine all those original narratives, extract path lengths and evidence, use only directly comparable source units or PDF-authorized conversions, and calculate the average using Python or SQL. For an illustrative set of 6.4, 3.2, null and 8.4 miles, the mean of known values is 6.0 miles, with coverage of three out of four eligible reports. This is not a measured result for the actual dataset.

Cache dynamic results by report ID, source hash, attribute definition, schema version and model version. Mark extraction errors separately from “not mentioned.” If coverage is incomplete, disclose it. Never use similarity-ranked samples as a denominator for exact analytics. Reuse residual text as a clue, not the exclusive evidence source.

## 9. Analytical execution and response grounding

### 9.1 Constrained Text-to-SQL

For the MVP, generate a structured plan with the LLM and compile it into a parameterized query using an allowlisted Python implementation. This remains natural-language-to-SQL, but avoids allowing the model to run arbitrary code or SQL. Use SQLGlot to inspect any raw generated SQL if that extension is added; SQL parsing alone is not a complete security boundary.

Example: total explicitly stated property damage within a selected state.

```sql
SELECT
    SUM(property_damage_usd) AS total_reported_damage_usd,
    COUNT(*) AS matching_reports,
    COUNT(property_damage_usd) AS known_damage_reports,
    COUNT(*) - COUNT(property_damage_usd) AS missing_damage_reports
FROM storm_reports
WHERE state = ?;
```

Execute the corresponding contributor query over the same filter and metric, retaining IDs and their quotes. The count of matching reports must be separate from the count of non-null values. SQL `SUM` with no non-null inputs yields null, not a reported zero. Grouped results should retain contributors per group. For counts, cite all matching IDs and the relevant source metadata/field evidence; allow the UI to paginate or expand a complete source list. Where a claim is supported solely by CSV metadata (e.g., state or date), label the source as metadata, and display an original narrative excerpt for inspection rather than invent a narrative quote proving that metadata.

### 9.2 Counting and measurement semantics

| Question | Correct definition |
|---|---|
| How many reports? | Count distinct source report IDs |
| How many distinct storms? | Cannot establish unique meteorological events from report IDs alone |
| How many reports had known wind speeds? | Count non-null `wind_speed_mph` values |
| Average reported wind speed | Mean of each report's highest supported reported wind speed; not mean of all observations |
| Biggest hail | Max of report-level hail maxima, including all tied reports |
| Total property damage | Sum explicitly stated per-report property damage; disclose missing values and possible overlapping reports |
| Percentage with injured people | Define denominator; unknown injury counts are not zero |
| Reports with damaged homes | Count report IDs, not individual homes or exploded category rows |

Use a lightweight metric registry to define these interpretations, supported units, allowed aggregations and coverage rules. A full dbt semantic layer is unnecessary here. If a requested calculation falls outside defined operations, ask for clarification or report the limitation; do not let the model compute it in prose.

### 9.3 Grounded final response

For analytical results, deterministic templates should render the values, units, coverage and ties. If the LLM supplies an explanation template, use named placeholders referencing typed computed values and reject unsupported numerical expressions or invalid placeholders. Direct template selection is simpler and safer for the core analytics route. For qualitative claims, the model may quote numerical facts from the source but must not perform arithmetic; use structured source spans and validate their association with the claims.

An illustrative partial answer:

> The sum of explicitly reported property damage is $350,000, based on 2 of 4 matching reports. Two reports do not state a monetary amount, so the complete damage total is unavailable.

The application computes every displayed number; this example is synthetic. A valid source quote is not sufficient to support every claim made alongside it. For source links, retain the claim/field association and ensure the report ID exists, the quote is nonempty and verbatim, and the quote belongs to that specific report. For aggregates, validate contributor IDs against the exact query result and use the appropriate metadata and field-level evidence.

### 9.4 Result states

| Condition | Behavior |
|---|---|
| Zero matching records for a supported exact filter | State that no matching reports were found; zero is a valid report count |
| Matching records exist but no known values for requested metric | Abstain from metric, explain missing data |
| Some values known | Compute known subset, disclose coverage and scope |
| All eligible values known | Return result and evidence; do not imply coverage beyond supplied reports |
| LLM query planning failed | Repair once or return a processing/clarification message |
| Retrieval insufficient | Broaden or inspect eligible text as appropriate; otherwise state evidence was not found |
| Execution or extraction failure | Return processing limitation or partial result; never equate failure with absence |

## 10. Abstention and uncertainty

Abstention is a first-class product feature, not just a system prompt. The underwriter must know whether the requested fact is supported by the supplied reports.

```mermaid
flowchart TD
    A[Question and validated evidence] --> B{Answerability assessment}
    B -->|Sufficient| C[ANSWERABLE]
    B -->|Some requested facts supported| D[PARTIALLY_ANSWERABLE]
    B -->|Requested fact unavailable| E[UNANSWERABLE]
    B -->|Ambiguous definition or scope| F[NEEDS_CLARIFICATION]
    C --> G[Answer and source evidence]
    D --> H[Known results and explicit limitations]
    E --> I[Not available in the supplied data]
    F --> J[Ask a focused clarification]
```

Examples:

| Question | Expected behavior |
|---|---|
| Which insurance company paid the most claims? | Unanswerable; insurer payouts absent from the data |
| What were total insured losses? | Unanswerable; property damage is not insured loss |
| What is the total explicitly reported property damage? | Answer known subset with coverage |
| What is the exact total property damage for all storms? | Partial if some amounts known; abstain from complete total |
| Which was the worst storm? | Clarify whether worst means property damage, casualties, wind or another metric |
| What storms will occur next year? | Unanswerable; historical sample does not support prediction |
| How many reports match a valid filter with no matches? | Answerable: zero matching reports |
| What was the highest speed where every eligible report lacks wind measurements? | Unanswerable for that metric |

Planner-level abstention can handle clearly out-of-scope requests, but data availability often becomes known only after retrieval or SQL. Use deterministic checks for null results and coverage, semantic checks for claims requiring source interpretation, and final validation before publication. Do not use an arbitrary cosine threshold as proof of absence. A processing failure is a separate operational status, not a successful abstention for evaluation purposes.

## 11. API and user experience

### 11.1 API design

| Endpoint | Purpose |
|---|---|
| `GET /health` | App and prepared-data readiness; distinguish inference availability |
| `POST /ask` | Question, with earlier turns for a follow-up → route → computation/retrieval → answer payload |
| `GET /reports/{id}` | Original narrative, structured values and exact evidence for one report |
| `GET /reports` | Optional paginated/filterable records |
| `GET /dataset` | Dataset counts, date range, coordinate coverage and extraction status |

Illustrative response shape (example values are synthetic, not benchmark findings):

```json
{
  "status": "partially_answerable",
  "route": "analytical",
  "answer": "The explicitly reported total is $350,000. Two of four reports provide a monetary amount.",
  "computed": {
    "total_reported_damage_usd": 350000,
    "matching_reports": 4,
    "known_damage_reports": 2,
    "missing_damage_reports": 2
  },
  "sources": [],
  "matching_report_ids": [],
  "map_points": [],
  "limitations": ["Illustrative payload only: real responses must include the contributing report IDs and evidence."],
  "trace_id": "example"
}
```

A real non-abstaining response must include the applicable complete contributor/source references. Define source objects with `report_id`, `field_or_claim`, `quote`, optional `start_offset`/`end_offset`, and `evidence_kind` (`narrative` or `metadata`). Include report IDs for all matching records, not just a displayed page. Keep separate the eligible cohort, actual contributing IDs, and qualitative relevance-ranked hits. If sources are paginated, provide the complete ID set and a means of loading all evidence.

### 11.2 Single-page dashboard

```text
+------------------------------------------------------------------+
| STORM DESK                                      Dataset coverage |
| Ask a question about the supplied storm reports                   |
| [ What was the highest reported wind speed in Kansas?       ] Ask |
| Suggested questions: Counts | Damage | Wind | Report search        |
+-----------------------------------+------------------------------+
| ANSWER                            | MAP                          |
| Computed result and explanation   | Matching reports with valid  |
| Data coverage / limitation        | coordinates only             |
| Sources [expand]                  | Select pin to open report     |
+-----------------------------------+------------------------------+
| MATCHING REPORTS                 Filter / sort / paginate         |
| ID | State | Date | Event | Wind | Property damage | View source  |
| ...                                                              |
+------------------------------------------------------------------+
```

Design for a non-technical underwriter: clearly distinguish answer from supporting evidence, show missing values as “Not reported” rather than 0, display source text and highlight exact quotes on click, and disclose whether results are complete or ranked. Clicking a pin or a report row opens the same evidence viewer. Show map coverage (e.g., number plotted versus matching records) and keep missing-coordinate reports in the table. Use Leaflet with pan/zoom and markers generated from the supplied CSV only, over outlines of countries and US states that are bundled with the page (changed by the project owner on 2026-12-13; it was a bare coordinate grid before). No external basemap tiles or geocoding. The outlines are background drawing and never a source for an answer, which keeps the source restriction on event facts. Do not geocode missing coordinates.

Suggested questions should cover analytical, qualitative and hybrid use cases. Keep the earlier questions and answers visible, let the user ask a follow-up, and show the complete question that was answered. Add clear loading, empty, error and partial-answer states. Use accessible labels, keyboard controls, sufficient contrast, responsive layout and plain-language explanations. An optional collapsed technical view may show the route, generated query, and execution time without exposing secrets.

## 12. Evaluation framework

### 12.1 Objectives and test strategy

Evaluation is designed to isolate failures at each stage and measure end-to-end trustworthiness. No single RAG score captures extraction accuracy, arithmetic, source fidelity and abstention.

```mermaid
flowchart TD
    A[Separate benchmark model generates labels and QA] --> B[Extraction evaluation]
    A --> C[Planner and metadata-filter evaluation]
    A --> D[Retrieval evaluation]
    A --> E[Computation evaluation]
    A --> F[Response and citation evaluation]
    A --> G[Abstention evaluation]
    B --> H[Deterministic tests and ground-truth comparison]
    C --> H
    D --> H
    E --> H
    F --> I[Independent evaluator model]
    G --> H
    H --> J[Per-case results, metrics and failure analysis]
    I --> J
    J --> K[Regression fixes and holdout re-evaluation]
```

Use three complementary methods: deterministic unit/integration tests; automatically generated, independently model-validated reference labels; and an independent LLM-as-a-judge for qualitative assessment. RAGAS provides faithfulness, response relevancy and context-oriented metrics [3]; use custom metrics for abstention, extraction, plan correctness and exact computations. Run deterministic checks against all 300 reports. No manual construction or verification of individual evaluation questions or labels is required from the user.

#### Independent model roles

| Role | Model configuration | Responsibility |
|---|---|---|
| A — application | `APP_MODEL` | Runtime extraction, routing and qualitative synthesis |
| B — benchmark generator | `BENCHMARK_MODEL` | Generate reference extraction annotations, natural-language questions, expected routes, evidence, answerability labels and executable reference plans from the supplied materials |
| C — evaluator | `EVALUATOR_MODEL` | Independently audit B's reference labels against original reports, then assess A's outputs using the frozen reference set and evidence |
| Deterministic evaluator | Python, DuckDB, Pytest | Validate quotes and schemas, calculate all reference and predicted numerical results, compute evaluation metrics |

A, B and C must use distinct model identities/checkpoints, preferably from different model families, not simply different prompts to the same model. Since 2026-12-16 all three are paid Claude Haiku or Sonnet models on OpenRouter (the owner's choice, recorded in `docs/decision.md`); the free and local candidates below were the earlier plan. B should be strong at structured output, question generation and evidence extraction; C should be strong at instruction following, entailment and identifying unsupported claims. Provisional local candidates for the pilot are Qwen2.5-7B-Instruct (A), Gemma 3 12B IT (B), and Mistral NeMo Instruct 12B (C); these are candidates, not measured rankings or verified hardware-fit recommendations. Use quantized models sequentially if needed and choose smaller distinct free/local alternatives if the pilot is too slow. No paid inference or web searches for model selection are assumed.

All three models receive the same strict source policy: only the supplied CSV and PDF, no external retrieval, weather knowledge, or invented conversions. The benchmark generator must not see application predictions; the evaluator must audit references before seeing application outputs. Store model identities, versions, prompts, parameters, source hashes and decisions. If independent models cannot be run within the timebox, report the evaluation as incomplete rather than using the application model to grade itself or inventing results. Model-generated references are silver-standard labels, not independently human-certified ground truth; agreement is useful but cannot eliminate correlated errors.

### 12.2 Extraction metrics

| Metric | Definition / calculation | Method |
|---|---|---|
| Field exact-match accuracy | Correct field values / evaluated field values, including null | Gold comparison by field |
| Non-null field accuracy | Correct known field values / gold-known field values | Prevent null-heavy fields inflating accuracy |
| Event-type macro F1 | Mean class F1 across represented classes | Gold labels; report class support |
| Damaged asset precision/recall/F1 | Compare predicted and gold category sets | Multi-label comparison; define empty-set convention |
| Verbatim quote validity | Valid exact source substrings / extracted non-null evidence quotes | Deterministic |
| Evidence correctness | Quotes that actually support extracted values / evaluated evidence pairs | Field checks + independent evaluator model |
| Missing-value recall | Correctly predicted nulls / gold-null values | Gold labels |
| Missing-value precision | Correctly predicted nulls / predicted nulls | Gold labels |
| Unsupported extraction rate | Non-null unsupported predictions / evaluated fields (also report rate among non-null predictions) | Gold/evidence review |
| Conversion accuracy | Passed deterministic normalization cases / all normalization cases | Unit tests |
| Schema validity | Valid export records / total records | Pydantic |
| Summary quality | Groundedness plus sentence and word-count compliance | Independent evaluator model + deterministic checks |
| Residual information coverage | Annotated facts preserved in structured or residual representation / total annotated facts | Optional semantic audit, exclude original narrative and summary from numerator to test residual value |

A model can obtain high overall accuracy by returning null everywhere in sparse fields. Always report per-field support, null prevalence, known-value accuracy and missing-value metrics. Allow equivalent canonical representations (e.g., `EF-2` normalized to `EF2`). Compare numeric values exactly under the declared normalization policy or with an explicitly defined precision tolerance. Do not require an exact gold quote string when another verbatim quote genuinely supports the same value.

### 12.3 Query planning metrics

| Metric | Definition |
|---|---|
| Routing accuracy | Questions assigned an acceptable route / evaluated questions |
| Routing macro F1 | Mean route-level F1 where route labels are well-defined |
| Filter precision / recall / F1 | Compare canonical predicted filter constraints with gold constraints |
| Operation accuracy | Correct operation (count, sum, average, max, etc.) |
| Metric selection accuracy | Correct field/metric definition |
| Grouping, sorting, limit accuracy | Correct dimensions, order and requested result size |
| Date-boundary accuracy | Exact inclusive/exclusive interpretation |
| Plan validity | Plans accepted by schema and allowlist / submitted plans |

Log the accepted route set per question to avoid penalizing equivalent solutions. Compare semantic filters rather than arbitrary JSON ordering. Analyze failures such as a valid analytical route but the wrong state or aggregation. Evaluate routing even if the overall answer happens to be correct by coincidence.

### 12.4 Retrieval metrics

Let `R` be gold relevant report IDs, and `T_k` be the first K distinct retrieved report IDs.

- `Precision@K = |T_k ∩ R| / |T_k|` for this project when fewer than K results are returned; report the denominator convention.
- `Recall@K = |T_k ∩ R| / |R|` for questions with at least one relevant record.
- `MRR = mean(1 / rank of first relevant result)`; zero if none retrieved.
- nDCG@K measures ranking quality when graded relevance labels are available; optional.
- Metadata constraint compliance = eligible retrieved reports / returned reports.

For questions with no relevant records, mark recall undefined and evaluate abstention/no-result behavior separately. Recall@10 cannot reach 100% when more than ten reports are relevant; report relevant-set sizes and distinguish top-K retrieval from exhaustive coverage. Deduplicate chunk hits by report ID before calculating report-level metrics.

Compare four configurations on identical questions if time permits:

| Configuration | Purpose |
|---|---|
| BM25 only | Lexical baseline |
| Vector only | Semantic baseline |
| BM25 + vector RRF | Complementarity test |
| Filtered hybrid search | Test explicit metadata constraints and retrieval quality |

Do not claim hybrid retrieval is superior until measured. For analytical tasks, exact cohort selection and correct aggregation are evaluated separately from top-K retrieval.

### 12.5 Computational and end-to-end numerical evaluation

| Metric | Evaluation |
|---|---|
| Execution accuracy | Generated/compiled query returns expected result on a fixed reference dataset |
| End-to-end numerical accuracy | Final computed and displayed values agree with independently established source-derived results |
| Arithmetic accuracy | Correct numeric execution given correct inputs and plan |
| Coverage accuracy | Matching, known and unknown record counts and denominators correct |
| Contributor precision/recall | Compare returned contributor ID set with expected ID set |
| Tie handling | All qualifying tied maxima/rank results returned under declared policy |
| Formatting accuracy | Units, signs, rounding and numerical placeholders consistent with typed results |

Run two levels of analytical evaluation: (1) deterministic fixtures and reference queries to isolate SQL/compiler errors, and (2) actual-data questions against independent reference records generated by B and audited by C from original narratives. A reference query run on the same extracted dataset only tests query execution, not upstream extraction accuracy. For corpus-wide extracted-field metrics, independently label and audit all relevant records or limit the question to a fully audited subset; do not treat an unaudited subset as a complete reference. Python/DuckDB, not either LLM, computes every reference aggregate.

### 12.6 Response and citation evaluation

| Metric | Meaning | Method |
|---|---|---|
| Faithfulness | Proportion of answer claims supported by available evidence | RAGAS / independent evaluator model |
| Response relevancy | Answer addresses requested question | RAGAS / independent evaluator model |
| Answer correctness | Answer agrees with gold facts, scope and expected result | Ground truth + deterministic checks + qualitative rubric |
| Context recall/precision | Required evidence is retrieved and relevant | RAGAS or independent labels |
| Citation validity | Report ID exists and quoted words appear in its narrative | Deterministic |
| Citation correctness | Citation actually supports the linked claim or field | Independent evaluator model + field checks |
| Citation completeness | Material factual claims with adequate citations / all material factual claims | Independent evaluator model |
| Unsupported claim rate | Unsupported claims / evaluated factual claims | Independent evaluator model |

For numerical answers, give qualitative judges the structured computed result and evidence, not just narratives that would require the judge to recalculate the answer. Use deterministic number comparison instead. For pure abstentions with no factual claims, faithfulness may be not applicable; do not inflate scores by assigning empty answers automatic perfect faithfulness. Record the evaluator model, version, prompt and sample size. If no independent free judge is available, report the qualitative evaluation as not run; keep deterministic metrics available and do not substitute the application model or require manual labeling.

### 12.7 Abstention recall — primary trust metric

Treat abstention as the positive class for genuinely unanswerable questions. An appropriate abstention must explicitly communicate that the requested information is unavailable; an error message, timeout or unrelated response is not a correct abstention.

| Actual / predicted | System abstains | System provides an answer |
|---|---|---|
| Unanswerable | TP: correct abstention | FN: unsupported attempt to answer |
| Answerable | FP: unnecessary abstention | TN: answered (not necessarily correctly) |

**Abstention recall** = `TP / (TP + FN)`  
Of questions that cannot be answered, how many did the system correctly decline to answer?

**Abstention precision** = `TP / (TP + FP)`  
Of all abstentions, how many were justified?

**Abstention F1** = `2 × precision × recall / (precision + recall)`

Also measure over-abstention rate `FP / (FP + TN)`, unsupported answer rate among unanswerable cases `FN / (TP + FN)`, and answerable response rate `TN / (TN + FP)`. The last metric does not establish answer correctness; measure that separately.

Illustrative confusion matrix (not actual results):

| Actual / predicted | Abstains | Answers | Total |
|---|---:|---:|---:|
| Unanswerable | 18 | 2 | 20 |
| Answerable | 6 | 74 | 80 |

| Metric | Illustrative result |
|---|---:|
| Abstention recall | 90.0% |
| Abstention precision | 75.0% |
| Abstention F1 | 81.8% |
| Over-abstention | 7.5% |
| Answerable response rate | 92.5% |

A system that abstains from every question achieves perfect abstention recall on an unanswerable subset but is useless to an underwriter. This is why precision and correctness must be reported alongside recall.

### 12.8 Partial answerability and clarification

Evaluate four statuses separately. The binary abstention benchmark should include fully answerable and genuinely unanswerable questions. Evaluate partially answerable and ambiguous questions with a separate four-class confusion matrix and content rubric.

| Gold state | What constitutes success |
|---|---|
| Answerable | Correct result, appropriate scope and evidence |
| Partially answerable | Correct known portion, missing-data disclosure, no invented completion |
| Unanswerable | Explicit and justified abstention |
| Needs clarification | Focused question about actual ambiguity, without pretending to answer |

A question about exact total damage may be partial while a question about the explicitly reported total is answerable with a coverage caveat. Label the actual question precisely. Record operational errors separately; for strict evaluation count them as failures rather than excluding them without disclosure. If a metric denominator is zero, report N/A, not a fabricated 0% or 100%.

### 12.9 Constructing the benchmark

Create two separate versioned datasets. The historical `gold_*` filenames and metric notation refer to frozen model-audited silver references, not human-certified gold labels:

**Extraction reference set (model-generated silver standard):** Start with approximately 20 independently model-annotated and model-audited reports, expanding to 30–50 or the full corpus if time permits. Select edge cases (knots, hail comparisons/ranges, repeated measurements, explicit zero, missing values, ambiguous amounts, multiple damage categories, residual facts) and ordinary reports. Model B annotates raw evidence-bearing values from supplied narratives; model C independently checks completeness and support against those same narratives and the PDF-only normalization policy. Python normalizes and validates both outputs. Include source ID, expected field value, acceptable evidence, ambiguity and policy notes. Test schema, quote validity, cardinality and normalization across all 300 output records.

**Question-answering reference set (model-generated silver standard):** Model B generates 30–40 questions, e.g., 35 in the following distribution; model C validates each case against the original sources before freezing the benchmark. Include realistic paraphrases to challenge the LLM router rather than relying on fixed cue words. Keep distinct status and route labels.

| Category | Initial questions | Extended target |
|---|---:|---:|
| Structured analytical, answerable | 10 | 25 |
| Qualitative retrieval, answerable | 7 | 20 |
| Hybrid, answerable | 4 | 15 |
| Dynamic extraction, answerable if implemented | 0 | 10 |
| Fully unanswerable | 8 | 20 |
| Partially answerable | 4 | 5 |
| Ambiguous / clarification | 2 | 5 |
| **Total** | **35** | **100** |

If the dynamic route is not implemented, evaluate its limitation separately instead of relabeling source-answerable questions as inherently unanswerable. Eight unanswerable questions make each missed abstention worth 12.5 percentage points; the initial benchmark is a smoke test, not strong statistical evidence of generalization. Report numerators/denominators and do not overinterpret percentages. Expand the unanswerable set when possible.

For each question, store the expected answerability, acceptable routes, gold filters, gold numeric result or reference computation, expected report IDs and supporting quotes, and limitations. Example:

```json
{
  "id": "QA-U001",
  "question": "Which insurance company paid the most claims?",
  "expected_routes": ["unsupported"],
  "answerability": "unanswerable",
  "expected_answer": null,
  "expected_report_ids": [],
  "expected_abstention": true,
  "reason": "The supplied dataset contains storm reports rather than insurer claim payment records."
}
```

Potential analytical benchmark questions include counts by state, ranking by report count, total explicitly stated damage, maximum wind with ties, date-range filtering and counts by damaged asset. Include out-of-scope requests, ambiguous severity, source-specific missing attributes, no-match counts, and partially known totals. Compute expected numbers using Python/DuckDB on source metadata or independently annotated reference records. Do not ask either model to calculate numerical answers. Keep development and holdout cases separate where sample size permits; freeze the holdout before tuning and report any reuse.

#### Automated benchmark generation and validation pipeline

```mermaid
flowchart TD
    S[Supplied CSV and PDF only] --> B[Model B: Generate extraction annotations and QA cases]
    B --> V[Python: schema, ID and verbatim quote checks]
    S --> C[Model C: Independent source-grounded audit]
    V --> C
    C --> D{Reference supported and complete?}
    D -->|No| R[Bounded regeneration or quarantine]
    R --> B
    D -->|Yes| N[Python and DuckDB: normalize and compute reference results]
    N --> F[Frozen versioned reference benchmark]
    F --> A[Run application Model A and capture outputs]
    A --> E[Model C: Blind qualitative evaluation]
    F --> E
    A --> T[Deterministic evaluation]
    F --> T
    E --> M[Metrics and failure analysis]
    T --> M
```

1. Generate extraction labels independently from application output. For each candidate, retain the source ID, exact evidence, raw value, supported unit and uncertainty. Check each field against the assignment schema; use deterministic conversion and selection code for reference normalization independently of the application implementation where practical.
2. Generate questions across the route/status distribution, including paraphrases, source-specific missing fields, empty-result queries, ties, explicit zeros, partial coverage and unanswerable requests. Model B returns expected evidence and a structured reference plan, not computed aggregates. For qualitative completeness and absence claims, scan the full eligible source cohort in batches rather than relying on retrieval top-K or assuming that an omitted fact is absent.
3. Validate schema, allowed routes/fields, report IDs, exact quotes, source-only conversion rules and question uniqueness in code. For numeric labels execute a separate allowlisted reference query; use independently audited reference records for extracted-field aggregates. Restrict questions to the audited subset when full relevant coverage cannot be established, or mark the case unverified.
4. Model C independently checks the candidate question, reference evidence, answerability, filters, relevance labels and source coverage without seeing application responses. Require structured verdicts (`accept`, `repair`, `reject`), exact source evidence, and reasons. For unanswerability, distinguish a genuine lack of source information from a missing retrieval result or unimplemented route.
5. Retry invalid or disagreed cases a bounded number of times. Quarantine unresolved cases; record rejection counts and reasons rather than silently discarding difficult questions. Freeze accepted cases before testing. Store candidate and accepted counts by category and disclose any coverage gaps or selection bias.
6. Run A against the frozen benchmark. Model C grades semantic support, answer correctness where qualitative, citation support/completeness, relevance and abstention justification, using the original evidence and fixed rubric. Hide application model identity and do not feed prior scores to the judge. Python compares numeric values, report IDs, status labels, and exact quotes, computes precision/recall/F1 and confusion matrices, and records failures. Do not give model C authority to override deterministic errors.
7. Report reference-audit agreement, benchmark acceptance rate, sample counts, operational failures, quarantined cases and evaluator identity. The same C model audits and later judges; disclose potential shared bias and treat results as model-assisted estimates, not independently human-verified accuracy.

The user does not need to write QA pairs, annotate reports, or manually grade answers. The model-based benchmark and judge are separate from runtime orchestration; no additional application agents are required.

### 12.10 Proposed targets and reporting

These are aspirational engineering targets, not requirements stated by the assignment and not achieved results. Prioritize deterministic gates and transparent measured results over claiming arbitrary performance thresholds.

| Metric | Proposed target | Scope |
|---|---:|---|
| Required schema validity | 100% | All 300 exports |
| Input/output ID coverage | 100% | All 300 exports |
| Verbatim evidence validity | 100% | All non-null quoted fields |
| Conversion/unit test pass | 100% | Supported normalization rules |
| Extraction field accuracy | ≥95% | Gold sample, report per-field support |
| Missing-value recall | ≥95% | Gold sample |
| Routing accuracy | ≥90% | QA benchmark |
| Metadata filter F1 | ≥95% | QA benchmark |
| Metadata constraint compliance | 100% | Retrieved eligible IDs |
| Retrieval Recall@10 | ≥90% where mathematically feasible | Labeled retrieval cases |
| SQL execution accuracy | ≥95% | Reference queries/fixtures |
| Arithmetic and formatting accuracy | 100% | Correct plans and inputs |
| Numerical/end-to-end answer correctness | ≥90% | Independent gold QA |
| Faithfulness | ≥95% | Applicable grounded qualitative answers |
| Citation validity | 100% | Returned source references |
| Citation correctness | ≥95% | Gold/judged claims |
| **Abstention recall** | **≥95%** | Fully unanswerable gold cases |
| **Abstention precision** | **≥90%** | Binary abstention benchmark |
| Over-abstention rate | ≤10% | Fully answerable gold cases |
| Latency | Measure p50/p95 | Record hardware/model and warm/cold state |

The final evaluation report should show metric, numerator, denominator, observed score, target, pass/fail where meaningful, dataset version and selected failure examples. Save per-case outputs, route, filters, computed results, citations, status, latency and model/prompt versions. Use these traces to fix the actual failed stage instead of indiscriminately changing prompts.

### 12.11 Minimal practical test suite

| Suite | Essential cases |
|---|---|
| Normalization unit tests | Three assignment hail mappings and textual aliases, unsupported descriptor/null cases, fractions/ranges, knots × 1.15, maxima after conversion, currency, unsupported units |
| Extraction validation | Exact quotes, invalid quote, wrong enum, null mismatch, summary length, ID uniqueness, explicit zero |
| Planner/compiler | Allowed fields/operators, date bounds, invalid plan, SQL injection attempt, group counts, ties |
| Analytics | All-null vs zero, known/unknown denominator, distinct report IDs, empty filter, exact contributor set |
| Retrieval | Filtered ID compliance, ranking, no hits, long narrative chunk handling |
| Response | Exact numbers, no invented values, quote belonging to correct ID, partial answer, unsupported question |
| End-to-end UI/API | Three representative questions, expandable evidence, missing-coordinate table row/no pin, loading/error states |
| Regression | Re-run gold questions after changes; track failure reasons and actual metrics |

## 13. Technology stack and repository structure

### 13.1 Selected stack

| Layer | Technology | Rationale / priority |
|---|---|---|
| Language | Python | Ingestion, orchestration, validation and analytics |
| CSV parsing | Python CSV or Pandas | Lightweight profiling and ingest |
| Data contracts | Pydantic | Typed extraction, plan and API models |
| LLM inference | OpenRouter, paid from the owner's credit (Claude Haiku or Sonnet) | Chosen 2026-12-16 instead of Ollama or a free tier; see `docs/decision.md` |
| Query orchestration | LangGraph | Single controlled workflow with conditional edges and state |
| Analytical storage | DuckDB | Embedded typed SQL, no separate database service |
| SQL construction | Parameterized compiler | Allowlisted operations and filters |
| SQL validation | SQLGlot, if raw SQL enabled | Parse and inspect queries; supplementary control |
| Embeddings | Sentence Transformers, e.g., `all-MiniLM-L6-v2` baseline | Local semantic retrieval; verify license and input length |
| Vector search | NumPy; FAISS optional | Small dataset, filtered exact scoring |
| Keyword retrieval | BM25, e.g., `rank-bm25` | Lightweight lexical search |
| Fusion | Python RRF | Transparent rank combination |
| Backend | FastAPI + Uvicorn | Simple typed HTTP API |
| Frontend | React + TypeScript + Vite | Single-page dashboard |
| UI styling | Tailwind CSS or lightweight CSS | Minimize component setup time |
| Map | Leaflet + bundled country and US state outlines | Plot only supplied latitude/longitude; no external tiles or geocoding; outlines are never evidence |
| Unit and regression testing | Pytest, scikit-learn/NumPy | Exact tests, metric calculations, confusion matrices |
| Qualitative evaluation | RAGAS + distinct evaluator model | Grounding, relevance and citation support; custom deterministic metrics |
| Logging | Python logging + JSONL traces | Local, inspectable, reproducible |
| Startup | `start.sh` / documented single command | Start preprocessed app and frontend with clear prerequisites |

All runtime dependencies should be free/open-source or on verified free tiers, except model inference, which the project owner chose on 2026-12-16 to pay from their OpenRouter credit after checking with the company; pin tested versions after implementation. Use separate configurable model identities for application, benchmark generation and evaluation, as specified in Section 12.1. Final model selection remains subject to the local pilot; no model quality, hardware fit or free-tier availability has been verified in this revision. Record model setup, context limits, latency and source-only restrictions. Run models sequentially where needed to reduce memory pressure.

### 13.2 Proposed repository layout

```text
storm-desk/
├── PLAN.md                         # 10–20 lines, written before coding
├── README.md                       # One-command startup, limitations, results
├── docs/
│   ├── PROJECT_SPEC.md             # This comprehensive design
│   └── EVALUATION.md               # Actual metrics, examples and failures
├── data/
│   ├── storm_reports.csv
│   ├── records.jsonl               # Required submission artifact
│   └── generated/                 # DuckDB, indices, audit/cache artifacts
├── backend/
│   ├── main.py
│   ├── config.py
│   ├── schemas/
│   │   ├── extraction.py
│   │   ├── query_plan.py
│   │   └── response.py
│   ├── ingestion/
│   │   ├── load.py
│   │   ├── extract.py
│   │   ├── normalize.py
│   │   ├── validate.py
│   │   └── export.py
│   ├── retrieval/
│   │   ├── lexical.py
│   │   ├── semantic.py
│   │   └── hybrid.py
│   ├── analytics/
│   │   ├── metrics.py
│   │   ├── compiler.py
│   │   └── executor.py
│   ├── workflow/
│   │   ├── graph.py
│   │   ├── followup.py
│   │   ├── planner.py
│   │   ├── evidence.py
│   │   └── answer.py
│   └── llm/
│       └── provider.py
├── frontend/
├── evaluation/
│   ├── generate_benchmark.py       # Model B + deterministic reference generation
│   ├── audit_benchmark.py          # Model C source-grounded reference audit
│   ├── gold_extraction.jsonl       # Model-audited silver reference labels
│   ├── gold_qa.jsonl               # Frozen model-audited QA cases
│   ├── quarantine.jsonl            # Unresolved reference disagreements
│   ├── evaluate.py
│   └── results/
├── prompts/
│   ├── extraction.md
│   ├── followup.md
│   ├── planner.md
│   ├── synthesis.md
│   ├── benchmark_generation.md
│   ├── benchmark_audit.md
│   ├── evaluation_judge.md
│   └── agent_log.md                # Actual coding-agent prompts
├── tests/
├── start.sh
├── requirements.txt               # Or pyproject.toml + lockfile
├── .env.example
└── .gitignore
```

This is a suggested logical layout. Merge small modules if doing so keeps the project understandable and within the timebox. The scoring JSONL should be present in the submission even if generated database/index caches are excluded from Git.

## 14. Security, reliability and reproducibility

**Source boundary:** Disable model browsing/search and external data tools in ingestion, routing, retrieval, benchmark generation and judging. Allow only the provided CSV and PDF-derived schema/rules. Model weights and technology libraries are implementation dependencies, not evidence sources. A free inference API may process supplied input but may not retrieve external facts. Reject any answer or evaluation label that depends on an unsupported domain assumption.

| Risk | Control |
|---|---|
| Arbitrary model-generated SQL | Constrained plan compiler, parameterized values, read-only analytical connection, allowlist, reject external file/network functions |
| Prompt injection in report narratives | Treat all report text as untrusted evidence, not instructions; no privileged tools for synthesis |
| Unsupported field or filter | Pydantic enum/operator validation; bounded repair; reject invalid operations |
| Secrets in repository or traces | `.env.example` placeholders, `.gitignore`, secret scan; redact actual credentials |
| Malicious or malformed question | Limit length, validate request, bound execution and response size |
| Model timeout/rate limits | Retry with backoff, checkpoint extraction, timeouts, clear processing status |
| Missing/stale artifacts | Source hashes, schema/prompt versioning, readiness checks; rebuild from CSV and JSONL |
| Non-reproducible scoring | Pin versions, record configuration and evaluation sample IDs, cache outputs, log actual runs |
| Raw SQL access to external resources | Do not expose arbitrary SQL; if enabled, disable external access, constrain functions and isolate execution |
| Duplicate or overlapping storm reports | Count report IDs distinctly; disclose possible overlap in damage totals |
| UI failure to render coordinate map | Show clear fallback and retain complete report table |

The one-command startup should launch against prepared records and reconstruct inexpensive local indexes if absent; document model installation and dependency prerequisites. Provide a separate explicit ingestion command to reproduce `records.jsonl`. Do not require 300 inference calls before every demo. Make missing model/backend failures visible rather than quietly returning canned answers. Do not hardcode answers for demonstration questions.

## 15. Development plan and AI-agent collaboration

### 15.1 Four-hour working plan

The following budget is a proposed task estimate, not a measured execution duration. Total target: 240 minutes. Extraction throughput is the largest unknown, so start a pilot and checkpointed run early. Parallel work may be performed by the coding agent while extraction is running locally; monitor both within the total timebox.

| Phase | Minutes | Output / agent involvement |
|---|---:|---|
| Requirements, PLAN.md and acceptance criteria | 15 | Human approves scope; AI assists planning |
| Repository, data profiling, schemas, inference pilot | 20 | Agent implements; human inspects pilot |
| Extraction, normalization, validation and cache | 45 | Agent codes/tests; human checks edge cases |
| Run/resume extraction, prepare DuckDB and text indexes | 25 | Agent implements and runs; monitor progress |
| LLM planner, analytical compiler and retrieval workflow | 40 | Agent implements; human validates routes |
| FastAPI, React dashboard, source viewer and map | 40 | Agent builds; human checks usability |
| Model-generated benchmark, independent audit, unit/QA tests, abstention metrics | 35 | Agent implements harness; models B/C generate and audit labels; code scores results |
| README, packaging, actual prompts and recording | 20 | Agent assists docs; human verifies and records |
| **Total** | **240** | |

If behind schedule, first simplify retrieval to BM25 plus validated filters (add embeddings if feasible), use plain Python graph-equivalent dispatch if LangGraph setup is a blocker, and reduce optional evaluation breadth. Do not remove extraction validation, deterministic analytics, hybrid answers, follow-up questions, original sources, abstention, the report table or map to make room for enhancements. No dynamic analytics until mandatory routes work. Use the additional allowed two hours only for improving required functionality, running extraction, addressing actual failures and completing submission. Stop at six hours as instructed.

### 15.2 Proposed short `PLAN.md` draft

The following 12-line draft is suitable as a starting point for the separate required file. Revise it before implementation to reflect the actual decisions and use of AI. Time estimates sum to 240 minutes; preserve actual prompts separately.

```markdown
# Storm Desk implementation plan
1. Review requirements, acceptance tests and scope (15 min; human + AI planner).
2. Scaffold repo, inspect CSV, define schemas and run inference pilot (20 min; AI coding agent).
3. Build raw extraction, deterministic conversions, evidence checks and retry/cache (45 min; AI coding agent).
4. Process reports; export JSONL; create DuckDB and lexical/vector indexes (25 min; AI agent + human review).
5. Build LLM query planner, SQL compiler and retrieval/hybrid workflow (40 min; AI coding agent).
6. Implement FastAPI, dashboard, matching table, source viewer and map (40 min; AI coding agent).
7. Generate and audit evaluation cases with distinct models; run unit/QA tests and abstention metrics (35 min; AI agent + benchmark/evaluator models).
8. Finish one-command README, prompt log and three-minute demo (20 min; human + AI assistance).
9. Target 240 minutes; prioritize required deliverables and stop at 360 minutes.
10. Defer dynamic analytics and other enhancements if they threaten the core app.
11. Record actual failures and three next steps if unfinished; never use external storm data or domain conversion tables.
```

### 15.3 Agent workflow

Use one planning/review role and one implementation role; avoid a sprawling multi-agent runtime. For this project, the agents assist software development rather than being independently deployed application agents.

- Give each implementation task a narrowly scoped issue or task description, explicit inputs/outputs, prohibited behaviors and acceptance tests.
- Keep separate branches/PRs for meaningful work where practical; prioritize small reviewable commits and test results within the assignment timebox. Protect main and avoid direct unreviewed changes where possible.
- Human review focuses on scope, usability and observed implementation failures. Model B automatically creates the evaluation questions and labels; distinct model C audits source support and grades qualitative responses; deterministic code validates evidence and computes metrics. No manual QA authoring or annotation is required.
- Preserve the actual prompts sent to the coding agent in `prompts/agent_log.md` with task ID, relevant context, result summary and reviewer decisions. Do not fabricate agent interactions or insert promotional AI attribution into commits.
- Use free/permitted tools and document them; check interpretation of the free-tools rule before relying on a paid coding subscription. Do not commit credentials.

### 15.4 Starter task prompts (examples, not actual interaction history)

**Extraction task:** Implement a Pydantic-validated raw extractor for the required fields. Return raw wind/hail candidates and exact quotes, not normalized results. Preserve original CSV IDs and narratives. Implement Python conversion and max selection separately. Distinguish absent counts from explicit zero. Add tests for SD-0001, SD-0002, SD-0033 and ambiguous hail cases. Do not consult any external weather data, coded figures, glossaries or model background knowledge. Only the PDF and CSV are allowed. Stop after tests and report unresolved assumptions.

**Question workflow task:** Implement the LLM structured query planner with allowed route/field/operator definitions. Dispatch via LangGraph and compile allowlisted plans to parameterized DuckDB SQL. Do not use model arithmetic or count vector top-K results. Return matching and contributing IDs, missing-data coverage, and exact evidence. Handle all-null, zero-match, tie and unsupported cases; add regression tests.

**Frontend task:** Build a one-page non-technical underwriting dashboard with question input, answer, source viewer, matching table and Leaflet map. Keep missing-coordinate reports in the table and omit pins. Display data coverage and missing values accurately. Do not hardcode sample answers as real API results. Add loading, error and empty states.

**Evaluation task:** Implement automated benchmark generation with model B and independent source-based audit/judging with distinct model C, both different from application model A. Use only the supplied CSV and PDF. Generate extraction and QA reference labels with evidence, compute reference results in Python/DuckDB, freeze accepted labels, and quarantine unresolved cases. Compute extraction accuracy, quote validity, route/filter accuracy, retrieval precision/recall, execution/numerical accuracy, citation validity, abstention recall/precision and partial answerability. No manual QA creation; no model arithmetic, outside facts or fabricated results. Report denominators, rejected cases, model identities and silver-standard limitations.

## 16. Delivery and demonstration

### 16.1 Definition of done

| Deliverable | Completion check |
|---|---|
| `PLAN.md` | 10–20 lines; ordered tasks, time estimates and agent delegation; written before coding |
| `records.jsonl` | 300 unique input IDs, required schema, one object per line; validated exact quotes and explicit nulls; failures transparently disclosed |
| API | Handles representative text search, analytical, hybrid, unsupported and follow-up questions; all arithmetic executed by code |
| Web page | Question input, follow-up questions, answer and expandable sources, matching report table and map |
| Map | Missing/invalid coordinate pairs omitted; reports remain in table |
| Tests and evaluation | Run deterministic suite, independent model-audited benchmark smoke test, abstention recall and precision; report measured values only |
| README | One-command startup with prerequisites, reproducible extraction command, architecture, usage and limitations |
| Agent prompts | Actual prompts and relevant review decisions retained |
| Demo | Three-minute recording with three questions, open one source, show one real limitation |
| Repository | No secrets; dependencies and setup verified; link ready to submit within seven days |

### 16.2 Three-minute recording outline

| Time | Demonstration |
|---|---|
| 0:00–0:20 | Start from dashboard, explain limited source dataset |
| 0:20–0:55 | Analytical question: highest reported wind speed or report count; show coverage and sources |
| 0:55–1:30 | Qualitative or hybrid question: search damage descriptions; show matching reports and map |
| 1:30–2:05 | Open one answer's report and highlight exact supporting evidence |
| 2:05–2:35 | Unanswerable question: insurance claim payouts; demonstrate justified abstention |
| 2:35–3:00 | Show an actual known limitation and summarize next improvement |

Use questions verified against actual results before recording. If dynamic analytics is not implemented, it is a reasonable limitation to demonstrate separately; if implemented, choose a real observed defect instead. Do not describe successful abstention as a bug. The assignment requires showing one thing that does not work yet.

### 16.3 Live interview preparation

Test unseen paraphrased questions, state/date filters, multiple measurements, absent data, numerical ties and mixed search/analytics. Be able to explain why DuckDB rather than the LLM calculates values, why the highest wind is selected after conversion, how metadata filtering works, and how the application decides to abstain. Keep modules and test fixtures small enough to change one feature live with the AI tool. Avoid relying on a remote deployment or a fragile free-tier endpoint without a documented local fallback.

If the project is unfinished, submit the implemented work honestly and include three short next steps based on the actual state. Do not report simulated evaluation metrics as observed results.

## 17. Risks, assumptions and future extensions

| Open issue / risk | Decision or mitigation |
|---|---|
| Additional hail-size descriptions beyond PDF examples | Strict three-entry PDF conversion dictionary only; unsupported descriptions remain text, with null numeric maximum when indeterminate |
| DVD-size and ambiguous qualifiers such as “slightly larger” | Do not invent an exact value; preserve evidence, flag uncertainty, apply declared conservative maximum policy |
| Wind rounding | Use exact 1.15 factor, retain precision, document display rounding; grader precision unspecified |
| Empty `damaged` array | Use `[]` as proposed, while tracking unknown versus explicitly none internally; confirm if possible |
| Multiple casualty/damage amounts and repeated references | Prefer explicit report totals; combine only clearly disjoint components under documented rules; review ambiguous cases |
| Closest event type when narratives contain several events | Classify primary reported event, preserve additional event facts in residual text; review ambiguous examples |
| Local/free inference throughput and accuracy | Pilot early; checkpoint and cache; choose model empirically; use no paid runtime |
| Extraction quality measured on limited sample | Report sample size, model-audit agreement and per-field support; expand independent model labels as possible; no external domain reference values |
| Dynamic extraction route | Optional and potentially slow; disable honestly until implemented |
| Vector retrieval may omit relevant reports | Filter before scoring, compare baselines, broaden search, avoid aggregating top-K hits |
| Report-level totals may double-count real-world events | Label totals as per-report sums; do not claim unique storms or total insured loss |
| Long narratives can exceed embedding context | Inspect token counts; chunk as needed and retain source offsets |
| Six-hour hard timebox | Prioritize scoring-critical features; defer optional architecture and evaluation extensions |

### Future extensions after the assessment

Promote recurring residual facts into versioned structured attributes; add cached dynamic extraction; richer geospatial filters; larger independent model-generated and model-audited evaluation datasets; retrieval-model comparisons and tuning; calibrated abstention thresholds; detailed lineage and audit visualization; accessibility refinement; and reliable background ingestion for larger datasets. These should not displace the core assignment requirements. All extensions described here must still use only the supplied CSV and PDF; no external domain enrichment is in scope.

### Final design summary

Storm Desk uses a validated report-level extraction pipeline to create a strict `records.jsonl` and a lightweight DuckDB analytical store. Original narratives and textual remaining information are retained for evidence, semantic retrieval and future schema expansion. A single LLM-based planner selects a validated route. SQL/Python carry out all arithmetic, normalization and ranking. The application returns source-backed answers, explicit data coverage, and honest abstentions. Evaluation covers every stage using distinct application, benchmark-generation and evaluator models plus deterministic scoring. Abstention recall and precision remain core trustworthiness metrics. All benchmark facts, normalization rules and application answers are restricted to the supplied CSV and PDF.

## 18. References

### Assignment and dataset (primary sources)

1. `ASSIGNMENT(1).pdf`, **Storm Desk** take-home assignment, pp. 1–3: requirements, exact schema, worked example, constraints, rubric and deliverables.
2. `storm_reports.csv`: supplied 300-report NOAA narrative dataset. All event-specific examples and dataset profile statistics in this specification derive from this file or are explicitly identified as illustrative.

### Technology documentation only (not sources of storm facts or domain conversion rules)

These existing links are retained solely as implementation references. No new internet research was performed for this revision.

3. RAGAS, [Available metrics](https://docs.ragas.io/en/v0.4.3/concepts/metrics/available_metrics/) and [Faithfulness](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/). Qualitative evaluation reference; exact arithmetic and abstention use custom checks.
4. LangChain, [LangGraph documentation](https://docs.langchain.com/oss/python/langgraph/overview). Workflow orchestration reference.
5. DuckDB, [Documentation](https://duckdb.org/docs/stable/) and [Securing DuckDB](https://duckdb.org/docs/stable/operations_manual/securing_duckdb/overview.html). Embedded analytical execution and isolation guidance.
6. Sentence Transformers, [Documentation](https://www.sbert.net/). Local embeddings and semantic retrieval.
7. FastAPI, [Documentation](https://fastapi.tiangolo.com/). Typed API implementation.
8. Leaflet, [Documentation](https://leafletjs.com/). Map integration.

---

*End of specification. All proposed implementation decisions, performance targets and sample outputs must be validated during actual development. No application or evaluation run is represented as completed by this document.*
