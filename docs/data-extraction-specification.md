# Storm Desk data extraction specification

Status: loading, extraction, normalization, checkpoints, the validated export and artifact preparation are implemented. The full 300-report run is [recorded below](#full-run-with-claude-haiku-55-on-2026-12-13). Source: [Project specification, §§2 and 4–6](PROJECT_SPEC.md#4-data-contracts-and-storage). `data/storm_reports.csv` supplies event facts. The specification describes the assignment PDF rules for evidence, schema and conversions. Input and output validation applies across all 300 reports.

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

Every report is then read a second time. The model gets the report, its record and `prompts/extraction_review.md`, and looks for missing facts, wrong categories and entries without evidence. `doubts` in `normalize.py` adds points from a plain word search: a category or number whose words are in the text while the record has none, and an event type that its quote does not show. These points only ask. They never change a value. The second record passes the same checks, with at most one correction, and is used only if it has no more open problems than the first one. It cannot drop a damage entry whose quote names the thing and the damage, unless the same thing moved to another category.

Each report has one checkpoint file in `data/generated/extractions/`. Its name and contents carry the report ID, narrative SHA-256, model identity (name, digest and decoding options), prompt hash and response schema hash. Each raw reply is saved with an atomic file replacement, so an interrupted repair resumes. Only a matching identity and its raw replies are read back. The replies pass through every check again, so the stored result is for inspection and is never trusted. Each reply is stored with a hash of its request and answers only that request. A changed normalization rule therefore applies without new inference, except where it leads to another request.

## Normalization rules

| Field | Deterministic policy |
| --- | --- |
| `hail_size_in` | Parse explicit inch values, fractions and ranges. The only comparison mappings are quarter = `1.00`, golf ball = `1.75`, and baseball = `2.75` inches. Normalize aliases without adding mapping entries. An unsupported comparison remains textual unless that narrative gives a supported dimension or resolves the descriptor. Select the maximum supported value with its quote. If an unsupported size is also stated, export the largest convertible size for review. Export null if the text itself shows larger hail than that size ([D-17](decision.md)). Keep the exact residual language and every candidate internally. |
| `wind_speed_mph` | Normalize mph variants and convert knot aliases using `mph = knots × 1.15` exactly. Use the upper endpoint of a supported range and compare eligible measurements after conversion. Distinguish actual observations from forecasts, thresholds, and unrelated quantities. Preserve estimated, measured, reported, or lower-bound wording. Do not derive wind speed from a rating. |
| `deaths`, `injuries` | Parse explicit counts or unambiguous number words. Zero requires evidence specific to the field. One clearly described person, such as `the guide died` or `the driver was injured`, counts as 1. Flag counts newly supported by this rule for review ([D-14](decision.md)). "None of the injuries were serious" does not question a count beside it. An unquantified description such as `several` has a null exact count. Preserve known qualitative context internally. |
| `property_damage_usd` | Parse explicit monetary damage amounts, including source-supported magnitude words and separators. Prefer a stated total. Do not sum overlapping or repeated amounts or infer money from damage severity, asset counts, or insurance concepts. Ambiguous totals stay flagged. |
| `tornado_rating` | Canonicalize forms such as `EF-2` or `EF 2` to `EF2` when supported by the report. Do not derive a rating from damage or wind. Flag unresolved multi-rating cases. The project owner's rule for them: the highest rating stated for the report's own county. The code still only flags them, and the two cases were corrected by hand. `EF-U` (unknown) stays empty. |
| `event_type` | Choose the closest supported primary reported event. Preserve relevant facts about additional events as residual spans. Flag ambiguities where appropriate. |
| `damaged` | Use supported asset categories with evidence. Deduplicate categories as appropriate and use the supported `other` grouping when warranted. The prompt defines every category. A road or bridge counts only if it broke, for example washed out or cracked, and not if it was flooded, blocked or closed. Nothing counts as damaged because it was closed or stranded ([decision](decision.md#2026-12-13-more-accurate-extraction-issue-38)). An empty array is proposed when no asset category is supported. Preserve explicit no damage, unknown, and failure internally. |

For D-14, an implied `one` from the model can be accepted when the exact quote independently establishes a single death. If a unique source passage differs from the model quote only in letter case, the extractor retains the model reply and exports the exact source passage with a review flag and repair note.

For D-17, parse object comparisons joined by `or` as separate hail size candidates when the exact quote contains those alternatives.

### Implemented field outcomes

`backend/ingestion/normalize.py` returns one `FieldResult` per field, with the exact value, the quote, every candidate, and notes.

| Field status | Meaning | Exported value |
| --- | --- | --- |
| `known` | One supported value, including an explicit zero | Value and quote |
| `not_stated` | No candidate, and no contrary wording found. A missing event type is `ambiguous` instead. | Null, or `[]` |
| `explicit_none` | `damaged` only. The narrative denies all damage. A denial about one thing, such as "no damage to homes", is `not_stated`, because it says nothing about other assets. | `[]` |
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

### Issue #4 throughput and artifact verification

The comparison used the supplied narratives and ran locally with cloud inference disabled. The field counts describe these samples only.

| Configuration | Reports completed | Elapsed seconds | Targeted field checks |
| --- | ---: | ---: | --- |
| Qwen2.5 1.5B, sequential CPU | 6 of 6 | 178.1 | 6 of 10 matched |
| Qwen3 1.7B, sequential Intel GPU | 6 of 6 | 191.8 | 8 of 10 matched |
| Qwen2.5 7B, sequential Intel GPU | 4 of 4 | 297.9 | 7 of 7 matched |
| Qwen2.5 7B, four concurrent Intel GPU requests | 3 of 4 | 211.4 | One request timed out |

The faster compact models left supported target fields unresolved. The four-request 7B trial projects roughly 5½ hours for the 285 remaining reports at its completed-report rate. No complete assessment export was produced. The 15 compatible 7B checkpoints were revalidated and reused in a separately named local sample. The sample produced an export, DuckDB table, and BM25 index, and passed an offline rebuild. Its outcomes were three validated, two review required, and ten partial. The default 300-report check rejected the 15-report sample as intended.

### Issue #16 hosted model on the same sample

`nvidia/nemotron-3.5-super-vl:free` on OpenRouter extracted the same 15 reports in 65 seconds, one at a time, with five validated, five review required and five partial. Every wind, hail, casualty and dollar value matched the local 7B result. It filled six event types that the 7B model left empty, and found the damaged house in `SD-0001` and the RVs in `SD-0038`. This compares two models on 15 reports and does not measure accuracy.

### Full run with Claude Haiku 5.5 on 2026-12-13

`EXTRACTION_MODEL=anthropic/claude-haiku-5.5` with the second prompt version extracted the current 300 records for $0.57. None failed. 216 records are validated, 57 need review and 27 are partial.

| Field | Reports with a value | Unresolved |
| --- | ---: | ---: |
| Event type | 298 | 2 |
| Deaths | 30 | 3 |
| Injuries | 29 | 6 |
| Property damage | 11 | 1 |
| Hail size | 22 | 3 |
| Wind speed | 106 | 1 |
| Tornado rating | 37 | 4 |

[EVALUATION.md](EVALUATION.md#records) compares them with the labels and with the earlier records.

### First full run on 2026-12-13

`nvidia/nemotron-3.5-super-vl:free` extracted all 300 reports in 19.4 minutes with 406 requests. None failed or stayed pending. The export passed the schema, ID and exact-quote checks: 198 records are validated, 44 need review and 58 are partial.

| Field | Reports with a value | Unresolved |
| --- | ---: | ---: |
| Event type | 279 | 21 |
| Deaths | 30 | 4 |
| Injuries | 28 | 7 |
| Property damage | 10 | 1 |
| Hail size | 20 | 5 |
| Wind speed | 102 | 3 |
| Tornado rating | 36 | 5 |

Most other reports do not state the value. Comparing all casualty, damage, hail and rating values and the 15 highest winds with their quotes showed no wrong value. A word search for missed values found that six wildfire reports state only a cost (`it had cost $ 5.0M`), which D-18 does not count as damage. It also found vague casualties, such as `multiple injuries`, which stay unresolved. This was not an independent evaluation, which is issue #8.

## Export contract

Implemented in `backend/schemas/storm.py`. `StormRecord` checks structure, types, enums, bounds, value/quote pairing, and summary length. It uses a heuristic to check sentence count. `validate_against_source` checks the report ID and that each quote is an exact substring of that narrative. The field checks and semantic review described above assess whether a quote supports its value and whether the summary is grounded.

Write one serialized JSON object per line with exactly `id`, `event_type`, `deaths`, `injuries`, `property_damage_usd`, `hail_size_in`, `wind_speed_mph`, `tornado_rating`, `damaged`, and `summary`. The seven scalar extracted fields are value/quote objects. `damaged` is an array of `{"value": "<category>", "quote": "<verbatim excerpt>"}` pairs. `summary` is a grounded single sentence of at most 30 words, with abbreviation-aware validation. Use a JSON serializer for escaping. Compare input/output ID sets and line cardinality across the full dataset before accepting the export.

### Implemented export and preparation

`backend/ingestion/prepare.py` has three modes. All use a 300-report corpus unless `--expected-reports` says otherwise.

| Command | Effect |
| --- | --- |
| `python -m backend.ingestion.prepare` | Extract every report, reusing compatible checkpoints. Publish the export, the audit and the artifacts only if every report has a usable record. |
| `... --from-export` | Validate the existing CSV and `records.jsonl`, then rebuild the artifacts. The export is not changed. A model is needed only if `EMBED_MODEL` is set. |
| `... --check` | Open the published set and print its contents. Nothing changes. |

`read_export` checks the exact bytes to be published in both write modes. It rejects invalid JSON, repeated or extra keys, `NaN`, blank lines, duplicate, unknown or missing IDs, and any quote that is not an exact substring of that report's own narrative. It cannot show that a hand-edited value agrees with its quote.

A report is *failed* if no reply gave a usable record and *pending* if inference did not run. Either one blocks publication, even if a result or audit entry with that status holds a record: the command lists those IDs, exits with 1 and leaves the published files alone. The expected report count must be at least 1. *Partial* and *review required* records are valid and are exported with nulls where needed. The final summary counts every record and field status and lists the IDs that are not fully validated.

`data/generated/prepared/extraction_audit.jsonl` holds one `ExtractionResult` per report: model, prompt and schema identity, statuses, candidates, notes and residual wording. With `--from-export`, an entry is used only if its record and narrative hash still match. Otherwise the status and provenance of that report are unknown. `backend/ingestion/correct.py` changes single fields of both files after a person's check. It refuses a malformed file, an unknown report or field, a quote that is not in the report, two corrections of one field, an audit that lists a report twice, a failed or pending report, and an audit entry that no longer matches its record or narrative. A field with a value becomes `known` with a note. A null value with a null quote, or an empty `damaged` list, becomes `not_stated`, except that an empty list keeps a verified `explicit_none`. `damaged` takes its quotes inside the replacement list. The report status is set again, only the corrected lines change. Both files are first copied to `<name>.before-correction`. If the second cannot be replaced, the first is put back, and if that fails too, the error names the copies. A complete extraction run replaces `records.jsonl`, including manual edits.

| Enum | Allowed values |
| --- | --- |
| `event_type` | Avalanche, Blizzard, Coastal Flood, Debris Flow, Drought, Dust Storm, Excessive Heat, Extreme Cold/Wind Chill, Flash Flood, Flood, Hail, Heat, Heavy Rain, Heavy Snow, High Wind, Ice Storm, Lightning, Rip Current, Strong Wind, Thunderstorm Wind, Tornado, Wildfire, Winter Storm |
| `tornado_rating` | `EF0`, `EF1`, `EF2`, `EF3`, `EF4`, `EF5` |
| `damaged` values | homes, mobile homes, businesses, schools, churches, farm buildings, vehicles, trees, power lines, roads, bridges, crops, boats, other |

Join validated residual excerpts into optional internal `remaining_information` text. Retain relevant qualifiers even when excerpts overlap a structured field quote. An omitted excerpt does not establish absence. Retrieval and evidence checks use the full original narrative. Do not add provenance, residual text, candidate lists or processing status to the scored JSONL. See the [database schema](database-schema.md#column-contract) for internal storage and the [evaluation plan](technical-design-document.md#evaluation-and-verification) for coverage and evidence checks.
