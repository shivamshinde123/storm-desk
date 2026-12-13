# Storm Desk data extraction specification

Status: loading, extraction, normalization and checkpoints are implemented. The full-corpus run, export file and artifacts are planned (issue #4). Source: [Project specification, §§2 and 4–6](PROJECT_SPEC.md#4-data-contracts-and-storage). `data/storm_reports.csv` supplies event facts. The specification describes the assignment PDF rules for evidence, schema and conversions. Input and output validation applies across all 300 reports.

```mermaid
flowchart LR
    CSV[Original CSV] --> Load[Validate metadata and unique IDs]
    Load --> Extract[Model A raw evidence extraction]
    Extract --> Validate[Validate candidates and exact quotes]
    Validate -->|repairable| Retry[Bounded correction]
    Retry --> Extract
    Validate --> Normalize[Python normalization and maxima]
    Normalize --> Final[Validate final record]
    Final --> Export[Strict records.jsonl]
    Final --> Audit[Internal field status and optional audit]
    Load --> Artifacts[Prepare DuckDB and narrative index]
    Export --> Artifacts
    Audit --> Artifacts
```

## Source handling

Validate the eight columns `id`, `state`, `county`, `date`, `time`, `lat`, `lon`, and `text`. Keep `id` unique and preserve the narrative string exactly after CSV parsing, including whitespace and punctuation. Permit missing coordinates. Plot a report only if both values are finite and within valid latitude/longitude ranges. Keep the report regardless of coordinate validity. Parse dates and times as supplied, with no inferred time zone or duration. Use cleaned text only as a derived search representation. Do not deduplicate different report IDs based on narrative similarity.

Implemented in `backend/ingestion/load.py`. The header must hold exactly the eight columns. Dates use `YYYY-MM-DD` and times use `HH:MM`. Any other layout, including a time with an offset, is rejected. A blank or duplicate ID, a blank state, county or narrative, and a malformed row also fail the load. A coordinate that is blank, not a number, or not finite becomes null. A finite out-of-range coordinate is kept as supplied, and the report is not plottable.

## Extract and validate

1. Initially send one report ID and original narrative per model A call. Include the allowed categories and field rules. Treat the narrative as data and disable external research or browsing tools. Ask for raw numeric strings, units, qualifiers, supporting source substrings, all relevant measurement candidates, optional verbatim residual spans, and a grounded summary.
2. Validate output with Pydantic. Every scalar pair is either a known value with a nonempty exact quote, or `{"value": null, "quote": null}`. Exact quote matching is performed against the original report string. Check that the quoted amount or wording is associated with the intended field and observation. Reject mismatched quote and value pairs, invalid types or categories, NaN and infinity, negative counts and damage, and nonpositive hail measurements.
3. Normalize in Python. Allow a bounded correction retry for repairable errors. The source proposes two extraction repair attempts after the first call. Preserve unresolved field reasons and any validated candidates. Use structural nulls only for unresolved fields in an otherwise valid final record. If a structurally valid export cannot be produced for an ID, fail export acceptance and disclose that defect.
4. Checkpoint accepted records, keying reuse on the narrative hash and model, prompt and schema versions, and prevent an entry from being attributed to another report. Use bounded concurrency and backoff within provider quotas. Keep raw candidates and repair provenance in an optional audit sidecar.

### Implemented extraction runner

`backend/ingestion/extract.py` sends one report ID and narrative with `prompts/extraction.md`. The reply must match `RawExtraction` in `backend/schemas/extraction.py`, including the same report ID. A reply with problems gets a correction request that lists them, at most twice. The correction returns only the fields with open problems, which are merged into the earlier reply, so a field that passed cannot change. If no reply was usable yet, the whole object is requested again. The outcome with a usable record and the fewest problems is kept. An invalid candidate leaves its whole field unresolved, because it could have been the largest value. Invalid residual excerpts are dropped and flagged without a retry.

Each report has one checkpoint file in `data/generated/extractions/`. Its name and contents carry the report ID, narrative SHA-256, model identity (name, digest and decoding options), prompt hash and response schema hash. Each raw reply is saved with an atomic file replacement, so an interrupted repair resumes. Only a matching identity and its raw replies are read back. The replies pass through every check again, so the stored result is for inspection and is never trusted. A changed normalization rule therefore applies without new inference, unless it finds a problem and attempts remain.

## Normalization rules

| Field | Deterministic policy |
| --- | --- |
| `hail_size_in` | Parse explicit inch values, fractions and ranges. The only comparison mappings are quarter = `1.00`, golf ball = `1.75`, and baseball = `2.75` inches. Normalize aliases without adding mapping entries. An unsupported comparison remains textual unless that narrative gives a supported dimension or resolves the descriptor. Select the maximum supported value with its quote. If an unsupported size is also stated, export the largest convertible size for review. Export null if the text itself shows larger hail than that size ([D-17](decision.md)). Keep the exact residual language and every candidate internally. |
| `wind_speed_mph` | Normalize mph variants and convert knot aliases using `mph = knots × 1.15` exactly. Use the upper endpoint of a supported range and compare eligible measurements after conversion. Distinguish actual observations from forecasts, thresholds, and unrelated quantities. Preserve estimated, measured, reported, or lower-bound wording. Do not derive wind speed from a rating. |
| `deaths`, `injuries` | Parse explicit counts or unambiguous number words. Zero requires evidence specific to the field. One clearly described death, such as `the guide died`, counts as 1. Flag counts newly supported by this rule for review ([D-14](decision.md)). An unquantified description such as `several` has a null exact count. Preserve known qualitative context internally. |
| `property_damage_usd` | Parse explicit monetary damage amounts, including source-supported magnitude words and separators. Prefer a stated total. Do not sum overlapping or repeated amounts or infer money from damage severity, asset counts, or insurance concepts. Ambiguous totals stay flagged. |
| `tornado_rating` | Canonicalize forms such as `EF-2` or `EF 2` to `EF2` when supported by the report. Do not derive a rating from damage or wind. Flag unresolved multi-rating cases. |
| `event_type` | Choose the closest supported primary reported event. Preserve relevant facts about additional events as residual spans. Flag ambiguities where appropriate. |
| `damaged` | Use supported asset categories with evidence. Deduplicate categories as appropriate and use the supported `other` grouping when warranted. An empty array is proposed when no asset category is supported. Preserve explicit no damage, unknown, and failure internally. |

For D-14, an implied `one` from the model can be accepted when the exact quote independently establishes a single death. If a unique source passage differs from the model quote only in letter case, the extractor retains the model reply and exports the exact source passage with a review flag and repair note.

For D-17, parse object comparisons joined by `or` as separate hail size candidates when the exact quote contains those alternatives.

### Implemented field outcomes

`backend/ingestion/normalize.py` returns one `FieldResult` per field, with the exact value, the quote, every candidate, and notes.

| Field status | Meaning | Exported value |
| --- | --- | --- |
| `known` | One supported value, including an explicit zero | Value and quote |
| `not_stated` | No candidate, and no contrary wording found. A missing event type is `ambiguous` instead. | Null, or `[]` |
| `explicit_none` | `damaged` only. The narrative denies damage. | `[]` |
| `ambiguous` | The wording gives no single supported value, or states one that the model did not list | Null |
| `unsupported_normalization` | No size is convertible, or the text shows that an unconvertible one is larger. For wind, any unresolved unit. | Null |
| `partial` | Some damage pairs or optional residual excerpts were rejected. | The valid damage pairs. Residual text stays internal. |
| `failed` | Evidence was still invalid after the last attempt | Null. `summary` uses a verbatim source sentence if one fits. |

The record status is `failed` without a usable record, `partial` if any field is unresolved, `review_required` if checks could not confirm a model judgement, and otherwise `validated`. A report whose inference did not run is pending and has no result. `validated` covers deterministic checks only.

The checks establish that a quote is verbatim, that its value and unit stand together without another number between them, that a range has both ends, and that nearby words fit the field. Examples are a casualty word tied to that count, a hail sentence for a hail size, and damage wording for a dollar amount. The narrative is also scanned for larger wind, hail, rating and dollar values, and for casualty wording, that the model did not list. These are keyword rules. They can miss unusual wording and they do not prove meaning.

Use exact normalization precision and apply an explicit policy only at display. Rounding, unresolved hail maxima, empty damage representation, and ambiguous combinations are tracked in [D-03 through D-06](decision.md#open-questions-for-discussion).

### Local extraction pilot

The issue #3 pilot ran on CPU with local Ollama `qwen2.5:7b` (digest prefix `845dbda0ea48`) and cloud inference disabled. It preceded the follow-up changes to D-14 and D-17. Run the extraction command with the selected IDs to evaluate the current rules.

| Report | Status | Attempts | Processing seconds |
| --- | --- | ---: | ---: |
| `SD-0001` | Partial | 3 | 278.6 |
| `SD-0002` | Validated | 1 | 56.3 |
| `SD-0004` | Partial | 3 | 188.9 |
| `SD-0033` | Validated | 3 | 178.2 |
| `SD-0038` | Partial | 3 | 190.0 |
| `SD-0044` | Partial | 3 | 64.9 |
| `SD-0117` | Partial | 3 | 124.4 |
| `SD-0281` | Validated | 2 | 73.7 |

All eight reports yielded structurally valid records. A replay of the saved replies through the reviewed code validated every exported quote against its source. Thirteen targeted checks matched the selected source facts and normalization rules, including wind maxima, explicit zero, a stated dollar amount, and unsupported and explicitly resolved hail sizes. These checks cover selected fields only. The model omitted damaged assets and sometimes left the event type unresolved or supplied invalid quotes and non-monetary phrases as damage amounts.

Report processing took 19 minutes 15 seconds in total. At the mean pilot rate, a sequential 300-report run would take about 12 hours. This is an extrapolation from eight selected reports. Measure a faster configuration and check evidence quality before committing to a full-corpus run.

## Export contract

Implemented in `backend/schemas/storm.py`. `StormRecord` checks structure, types, enums, bounds, value/quote pairing, and summary length. It uses a heuristic to check sentence count. `validate_against_source` checks the report ID and that each quote is an exact substring of that narrative. The field checks and semantic review described above assess whether a quote supports its value and whether the summary is grounded.

Write one serialized JSON object per line with exactly `id`, `event_type`, `deaths`, `injuries`, `property_damage_usd`, `hail_size_in`, `wind_speed_mph`, `tornado_rating`, `damaged`, and `summary`. The seven scalar extracted fields are value/quote objects. `damaged` is an array of `{"value": "<category>", "quote": "<verbatim excerpt>"}` pairs. `summary` is a grounded single sentence of at most 30 words, with abbreviation-aware validation. Use a JSON serializer for escaping. Compare input/output ID sets and line cardinality across the full dataset before accepting the export.

| Enum | Allowed values |
| --- | --- |
| `event_type` | Avalanche, Blizzard, Coastal Flood, Debris Flow, Drought, Dust Storm, Excessive Heat, Extreme Cold/Wind Chill, Flash Flood, Flood, Hail, Heat, Heavy Rain, Heavy Snow, High Wind, Ice Storm, Lightning, Rip Current, Strong Wind, Thunderstorm Wind, Tornado, Wildfire, Winter Storm |
| `tornado_rating` | `EF0`, `EF1`, `EF2`, `EF3`, `EF4`, `EF5` |
| `damaged` values | homes, mobile homes, businesses, schools, churches, farm buildings, vehicles, trees, power lines, roads, bridges, crops, boats, other |

Join validated residual excerpts into optional internal `remaining_information` text. Retain relevant qualifiers even when excerpts overlap a structured field quote. An omitted excerpt does not establish absence. Retrieval and evidence checks use the full original narrative. Do not add provenance, residual text, candidate lists or processing status to the scored JSONL. See the [database schema](database-schema.md#column-contract) for internal storage and the [evaluation plan](technical-design-document.md#evaluation-and-verification) for coverage and evidence checks.
