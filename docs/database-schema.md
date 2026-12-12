# Storm Desk database schema

Planning status: proposed logical schema. Source: [Project specification, §§4, 6 and 9](PROJECT_SPEC.md#4-data-contracts-and-storage). DuckDB contains one physical application table, `storm_reports`, with one row per source report ID. The CSV supplies metadata and original narratives. The validated export supplies the prescribed extracted values and evidence. Compatible offline extraction metadata supplies status and provenance.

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
        json damaged
        json field_evidence
        string summary
        string remaining_information
        string extraction_status
        json field_status
    }
```

The diagram models per-report relationships across files and indexes. `CSV_REPORT`, `JSONL_RECORD`, `SEARCH_ENTRY`, and `AUDIT_RECORD` are logical entries. The export and CSV each join to the DuckDB table by `id`. The audit cardinality denotes one optional per-report audit entry, which may carry several attempts. The index can contain more than one entry per ID if semantic chunking is needed.

## Column contract

| Column | Logical type and nullability | Meaning and constraints |
| --- | --- | --- |
| `id` | Non-null string, primary key | Exact source ID. One row per input report. |
| `state`, `county` | Non-null string | Metadata as supplied. Filters resolve against available values. |
| `date`, `time` | Non-null date and time | Source event date and time. No inferred time zone. The examples in the source ER diagram use `event_date`/`event_time`. This design uses the CSV and query-plan names `date`/`time` consistently. |
| `lat`, `lon` | Nullable finite numeric | Source coordinates, checked as a pair for plotting. No geographic imputation. Missing or invalid coordinates do not disqualify a report from other routes. |
| `original_text` | Non-null text | Unaltered original narrative for searches and evidence. |
| `event_type` | Nullable string enum | One of the 23 assignment values when supported. |
| `deaths`, `injuries` | Nullable integer | Nonnegative. Zero requires explicit evidence. |
| `property_damage_usd` | Nullable decimal | Nonnegative supported USD amount from the report. |
| `hail_size_in` | Nullable decimal | Positive report-level largest supported hail size. See D-04 for an indeterminate maximum. |
| `wind_speed_mph` | Nullable decimal | Nonnegative report-level highest supported wind speed. |
| `tornado_rating` | Nullable string enum | `EF0` through `EF5` supported by narrative evidence. |
| `damaged` | Non-null JSON array | Permitted asset categories and exact quotes. The proposed empty representation is `[]`. |
| `field_evidence` | JSON | Source quotes for scalar fields and assets, with optional source offsets. A known extracted value requires evidence. |
| `summary` | Non-null text | Grounded sentence of at most 30 words for display. |
| `remaining_information` | Nullable text | Joined validated verbatim residual spans where the proposed feature is included. |
| `extraction_status` | Non-null enum-like string | `pending`, `validated`, `partial`, `failed`, or `review_required`. A conservative export null can coexist with partial or failed extraction. |
| `field_status` | JSON | Per-field known, not stated, ambiguous, unsupported normalization, or failed state. Preserve uncertainty and any explicit no-damage distinction where available. |
| `extraction_model`, `prompt_version`, `schema_version`, `extracted_at`, `source_hash` | Provenance metadata | Model identity, prompt/schema versions, processing time and source fingerprint. Preserve missing legacy or failed provenance as uncertainty. Exact metadata nullability and decimal precision/scale are `TBD`. |

The [extraction specification](data-extraction-specification.md#export-contract) defines the complete event and damage enums and scored export fields. Internal metadata is excluded from `records.jsonl`. Validate the scalar value/evidence pairs and enums at the typed preparation boundary before creating the analytical table.

## Access, consistency and rebuild

Read access uses the primary key for report detail and scans the fixed table for validated filters, aggregations, groups and contributors. Search ranking uses a separate local index over `original_text`, with eligibility determined by DuckDB. No secondary SQL index is planned for the baseline.

Preparation checks ID set equality, typed values, exact evidence and artifact compatibility before the runtime uses the prepared dataset. Analytics and source lookup use a coherent version of prepared data. Keep the application database read-only at runtime and rebuild it after verified source, schema, or export changes. Keep raw extraction candidates and repair logs in the optional `extraction_audit.jsonl` sidecar when useful. An audit file is local and does not add columns to the scored export. See the [architecture](system-architecture-document.md#boundaries-and-data-ownership) for recovery and the [decision log](decision.md#open-questions-for-discussion) for rounding and grading questions.
