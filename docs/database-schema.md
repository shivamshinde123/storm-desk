# Storm Desk database schema

Status: implemented in `backend/store.py`. Source: [Project specification, §§4, 6 and 9](PROJECT_SPEC.md#4-data-contracts-and-storage). DuckDB contains one physical application table, `storm_reports`, with one row per source report ID. The CSV supplies metadata and original narratives. The validated export supplies the prescribed extracted values and evidence. Compatible offline extraction metadata supplies status and provenance.

```mermaid
erDiagram
    CSV_REPORT ||--|| STORM_REPORTS : supplies_metadata
    JSONL_RECORD ||--|| STORM_REPORTS : supplies_extractions
    STORM_REPORTS ||--o{ SEARCH_ENTRY : indexes_narrative
    STORM_REPORTS ||--o| AUDIT_RECORD : has_optional_audit
    STORM_REPORTS {
        string id PK
        string state
        string county
        date date
        time time
        double lat
        double lon
        string original_text
        string event_type
        integer deaths
        integer injuries
        decimal property_damage_usd
        decimal hail_size_in
        decimal wind_speed_mph
        string tornado_rating
        list damaged
        json field_evidence
        string summary
        string remaining_information
        string extraction_status
        json field_status
        string extraction_model
        string prompt_version
        string schema_version
        string source_hash
    }
```

The diagram models per-report relationships across files and indexes. `CSV_REPORT`, `JSONL_RECORD`, `SEARCH_ENTRY`, and `AUDIT_RECORD` are logical entries. The export and CSV each join to the DuckDB table by `id`. The audit cardinality denotes one optional per-report audit entry, which may carry several attempts. Each index and the embedding table hold one entry per ID.

## Column contract

| Column | Logical type and nullability | Meaning and constraints |
| --- | --- | --- |
| `id` | Non-null string, primary key | Exact source ID. One row per input report. |
| `state`, `county` | Non-null string | Metadata as supplied. Filters resolve against available values. |
| `date`, `time` | Non-null date and time | Source event date and time. No inferred time zone. The examples in the source ER diagram use `event_date`/`event_time`. This design uses the CSV and query-plan names `date`/`time` consistently. |
| `lat`, `lon` | Nullable finite numeric | Source coordinates, checked as a pair for plotting. No geographic imputation. Missing or invalid coordinates do not disqualify a report from other routes. |
| `original_text` | Non-null text | Unaltered original narrative for searches and evidence. |
| `event_type` | Nullable string enum | One of the 23 assignment values when supported. |
| `deaths`, `injuries` | Nullable `BIGINT` | Nonnegative. Zero requires explicit evidence. |
| `property_damage_usd` | Nullable `DECIMAL(18, 6)` | Nonnegative supported USD amount from the report. The three decimal columns round a value with more than six decimals, such as 1/3 inch. The export keeps the original number. |
| `hail_size_in` | Nullable `DECIMAL(18, 6)` | Positive report-level largest supported hail size. See D-04 for an indeterminate maximum. |
| `wind_speed_mph` | Nullable `DECIMAL(18, 6)` | Nonnegative report-level highest supported wind speed. |
| `tornado_rating` | Nullable string enum | `EF0` through `EF5` supported by narrative evidence. |
| `damaged` | Non-null `VARCHAR[]` | Distinct permitted asset categories, for `list_contains(damaged, 'homes')`. Quotes are in `field_evidence`. `[]` when none is supported. |
| `field_evidence` | Non-null JSON | One quote or null per scalar field, and `damaged` as value/quote pairs. `no_damage` holds the quote that denies damage, if the audit has one. A known extracted value requires evidence. |
| `summary` | Non-null text | Grounded sentence of at most 30 words for display. |
| `remaining_information` | Nullable text | Joined validated verbatim residual spans where the proposed feature is included. |
| `extraction_status` | Nullable enum-like string | `validated`, `partial` or `review_required`. Null means unknown: the export came without a matching audit entry. Pending and failed reports block publication, so they never appear. |
| `field_status` | Nullable JSON | One [field status](data-extraction-specification.md#implemented-field-outcomes) per field, or null if unknown. Notes and review flags are in the audit file. |
| `extraction_model`, `prompt_version`, `schema_version` | Nullable strings | Model identity and prompt/schema versions. Null if unknown. |
| `source_hash` | Non-null string | SHA-256 of `original_text`. |

The [extraction specification](data-extraction-specification.md#export-contract) defines the complete event and damage enums and scored export fields. Internal metadata is excluded from `records.jsonl`. Validate the scalar value/evidence pairs and enums at the typed preparation boundary before creating the analytical table.

## Access, consistency and rebuild

Read access uses the primary key for report detail and scans the fixed table for validated filters, aggregations, groups and contributors. Search ranking uses a separate BM25 index over `original_text` (`backend/retrieval/lexical.py`), with eligibility determined by DuckDB. No secondary SQL index is planned for the baseline.

Preparation checks ID set equality, typed values, exact evidence and artifact compatibility before the runtime uses the prepared dataset. Analytics and source lookup use a coherent version of prepared data. Keep the application database read-only at runtime and rebuild it after verified source, schema, or export changes. Extraction candidates and repair problems are in the `extraction_audit.jsonl` sidecar. An audit file is local and does not add columns to the scored export. See the [architecture](system-architecture-document.md#boundaries-and-data-ownership) for recovery and the [decision log](decision.md#open-questions-for-discussion) for rounding and grading questions.

### Prepared files

`data/generated/prepared/` holds one published build:

| File | Content |
| --- | --- |
| `<build>.duckdb` | The `storm_reports` table |
| `<build>.duckdb`, table `report_embeddings` | `id` and `embedding FLOAT[]`, one row per report. Exists only if `EMBED_MODEL` was set. The manifest names the model in `embedding_model`, or holds null. |
| `<build>.bm25.json` | Term counts and lengths per report |
| `manifest.json` | The current build name, report count, build version, and SHA-256 of the CSV, the export, the table file and the index file |
| `extraction_audit.jsonl` | Extraction status and provenance from the last complete run |
| `prepare.lock` | Empty file that a preparation locks while it runs. It stays in place and does not mean that one is running. |

Each preparation writes a new build, then the audit, the export, and the manifest last. Stopping before the export is replaced leaves the old set valid. Stopping after it leaves an export that the old manifest does not match. `open_prepared()` then refuses the set until preparation runs again. It also refuses a missing, changed or unreadable file, a build name that is not 32 lowercase hexadecimal digits, different report IDs in the table and index, and a build made by other code. The build version hashes `backend/store.py` and `backend/retrieval/lexical.py`, so any edit to them needs a rebuild, which takes seconds. Old builds are deleted after the new one opens. Only files with a build name and a known suffix are deleted.

Preparations of the same directory run one after another, also across processes. A second one waits up to 60 seconds for `prepare.lock` and then fails without changes. The operating system releases the lock if a process dies. Readers and `--check` do not use it, so one that opens the set during a publication can get an `ArtifactError` and should try again. The lock does not cover two prepared directories that share one export.
