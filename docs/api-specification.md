# Storm Desk API specification

Status: all routes are implemented in `backend/main.py`, with contracts in `backend/schemas/answer.py` and `api.py`. Source: [Project specification, §§9–11 and 14](PROJECT_SPEC.md#111-api-design). Paths and purpose follow the source. Field names added to clarify the sketch and HTTP status mappings are design choices. They are tracked under [D-07](decision.md#open-questions-for-discussion).

## Conventions

Use JSON over synchronous HTTP. Resource paths are unversioned for the local assessment. The baseline has no user accounts or authentication. The API is intended for local use. Public access, authentication, user-specific limits, and public API version policy have not been specified. Questions are read-only with respect to the dataset. No streaming, background answer retrieval, or idempotency keys are required by the assessment. A retry sends a fresh question and can pay the inference cost again. A trace ID identifies a request for diagnosis and is independent of report IDs.

| Method and path | Required scope | Purpose |
| --- | --- | --- |
| `GET /health` | Baseline | Show prepared-data readiness and report inference state separately. |
| `POST /ask` | Baseline | Validate a question, run the workflow, and return answer, evidence and report sets. |
| `GET /reports/{id}` | Baseline | Fetch a report by source ID with original text, structured values and evidence. |
| `GET /dataset` | Baseline | Fetch coverage, dates and extraction status. |
| `GET /reports` | Added for the page | Fetch one short row per report for the table. No parameters. |

## `POST /ask`

Request body contains `question`, a string of 1 to 1,000 characters after trimming, and optionally `history`. The request is for one question. Other fields, invalid JSON, and blank or longer questions return 422 before a model is used. A question needs at most four model calls and one embedding call, and a follow-up at most two more model calls, and each has the provider timeout from the [configuration](environment-config-reference.md). There is no shorter total limit, so a client should show progress. ID sets and evidence are complete and not paginated, for up to 300 reports.

```json
{
  "question": "What was the estimated peak wind in report SD-0001?"
}
```

For a follow-up, `history` holds up to five earlier turns, oldest first. Each has the `question` and `answer` of an earlier response, unchanged. A clarification counts as a turn, so that its reply can be short, and a failed request does not. The server keeps no conversation, so a client sends the turns each time and drops the oldest after five. Without `history`, the question is taken as complete. With it, a whole question about the reports that refers to nothing before, such as `Which reports mention hail?`, is too.

```json
{
  "question": "What about Texas?",
  "history": [
    {
      "question": "What was the highest wind speed in Kansas?",
      "answer": "The highest reported wind speed is 70 mph, in SD-0195.\nFilters: state is Kansas."
    }
  ]
}
```

| Response field | Type and meaning |
| --- | --- |
| `question` | The complete question that was answered, here `What was the highest wind speed in Texas?`. Same as the request without `history`, and if the app asks back about a follow-up. Show it if it differs, since a follow-up can be read wrongly. |
| `status` | `answerable`, `partially_answerable`, `unanswerable`, or `needs_clarification`. All four are completed workflow outcomes. With `needs_clarification`, `answer` is a question to the user, or a hint after a message such as "thanks". |
| `route` | `analytical`, `retrieval`, `hybrid`, `unsupported`, or `clarification`. `dynamic_analytics` is reserved for the disabled stretch route. |
| `answer` | Plain-language answer, supported portion, abstention, or focused question. |
| `computed` | Result of the analytical and hybrid routes, otherwise `null`. See [computed result](#computed-result). |
| `sources` | Evidence references linked to report IDs and claims. Keep complete applicable sources accessible. |
| `eligible_report_ids` | Full exact-filter cohort examined for eligibility when applicable. For retrieval it also includes reports whose event type is unknown, since their text is searched too. Empty when execution stops before a cohort is determined. |
| `matching_report_ids` | Exact structured filter cohort for analytical and hybrid results. Relevance-ranked report hits for retrieval. The UI uses this complete set for the table and map. |
| `contributing_report_ids` | IDs used directly in the returned result or explanation. For exact report counts this is the matching set, for known-value aggregates it contains contributing values, and for extrema it includes every tied winner. For qualitative claims it contains the supporting source reports. Grouped results retain contributors by group in the typed result. |
| `undetermined_report_ids` | Reports left out of an analytical or hybrid result because a filtered field has no usable value. Those whose text may still hold the value come first. Empty for retrieval, which searches these reports too. The UI lists them in a second table. |
| `match_scope` | `exact`, `ranked`, or `null` when no result set was established. The UI labels ranked matches as non-exhaustive. |
| `map_points` | Objects with `report_id`, `lat`, and `lon` for the subset of matching IDs with a valid coordinate pair from the same prepared data. |
| `limitations` | Array of plain-language scope, coverage, unsupported capability, or uncertainty explanations. |
| `trace_id` | Diagnostic request identifier. |

An evidence reference contains `report_id`, `field_or_claim`, `quote`, and `evidence_kind` (`narrative` or `metadata`). Narrative evidence has a nonempty exact quote. Metadata evidence identifies the metadata field or claim and may have a null quote. Offsets are not sent, since the viewer can find an exact quote in the narrative. A displayed value is backed by relevant complete contributors and evidence, or an explicit valid empty result. When no supporting fact is returned, sources may be empty.

### Paid model

When the free limit of OpenRouter is reached, the request goes to `PAID_MODEL`, by default `anthropic/claude-haiku-5.5`. The caller is not asked and the response does not mention it. The server log holds the cost that OpenRouter reported, and the command line prints it to standard error. A provider that is only busy does not lead to payment. Free requests still come first. Each paid request sets a maximum price, $0.20 per million input tokens and $0.60 per million output tokens for Haiku, and allows no fixed fee. It is repeated only if it was refused with 429, since another failure can cost something. If the client closes the connection, no further paid request is sent, but one that is running can still cost something. This does not apply to Ollama.

### Computed result

| Field | Meaning |
| --- | --- |
| `operation`, `metric`, `unit` | What was calculated. `unit` is `reports`, `percent`, `USD`, `inches`, `mph`, `people` or null. |
| `value` | The single result. Null for groups, lists and a metric without known values. Numbers are not rounded. Only the answer text rounds, to two decimal places. |
| `matching_reports` | Reports that match every filter. |
| `known_reports`, `missing_reports` | Matching reports with and without a value for the metric or the percentage condition. |
| `undetermined_reports` | Reports left out of the match because a filtered field has no usable value. |
| `satisfying_reports` | For a percentage, the reports known to meet the condition. `value` is their share of `matching_reports`. Otherwise null. |
| `groups` | `key`, `value`, `matching_reports`, `known_reports`, `satisfying_reports` and `contributing_report_ids` per group. |
| `reports` | `report_id` and `value` per listed report. |

Illustrative contract example using the wind value and quote documented for SD-0001 and the coordinate pair in the supplied CSV.

```json
{
  "question": "What was the estimated peak wind in report SD-0001?",
  "status": "answerable",
  "route": "analytical",
  "answer": "The highest reported wind speed is 115 mph, in SD-0001.\nFilters: report ID is SD-0001.",
  "computed": {
    "operation": "maximum",
    "metric": "wind_speed_mph",
    "unit": "mph",
    "value": 115.0,
    "matching_reports": 1,
    "known_reports": 1,
    "missing_reports": 0,
    "undetermined_reports": 0,
    "satisfying_reports": null,
    "groups": [],
    "reports": []
  },
  "sources": [
    {
      "report_id": "SD-0001",
      "field_or_claim": "id",
      "quote": null,
      "evidence_kind": "metadata"
    },
    {
      "report_id": "SD-0001",
      "field_or_claim": "wind_speed_mph",
      "quote": "The estimated peak wind was 115 mph.",
      "evidence_kind": "narrative"
    }
  ],
  "eligible_report_ids": ["SD-0001"],
  "matching_report_ids": ["SD-0001"],
  "contributing_report_ids": ["SD-0001"],
  "undetermined_report_ids": [],
  "match_scope": "exact",
  "map_points": [{"report_id": "SD-0001", "lat": 37.0264, "lon": -89.7649}],
  "limitations": [],
  "trace_id": "example-ask-001"
}
```

## Read endpoints

| Resource | Response contract |
| --- | --- |
| `/health` | `data_status` is `ready` or `not_ready`. `inference_status` is `available`, `unavailable`, or `unknown`. Returns 503 with the same body when prepared data is unusable, and 200 otherwise, even with inference unavailable. The check opens the data and compares its hashes. `inference_status` is the outcome of setting up the provider or of the last model call, and `unknown` before the first one. The request does not wait for a model. While no provider could be set up, each health request tries again in the background. An `unavailable` provider can have recovered, so a client should still let the user ask. |
| `/reports/{id}` | `id`, `state`, `county`, `date`, `time`, `lat`, `lon`, `original_text`, and the fields of the [export](data-extraction-specification.md#export-contract) in the same form. Measurements are rounded to six decimals, as in the calculations. Also `no_damage_quote` (the words that deny any damage, or null), `extraction_status` (null if unknown) and `field_status` per field, which tells `not_stated` from a value that could not be settled. Dates are ISO, and the source time has no timezone. An unknown ID returns 404 when data is ready. See the [database schema](database-schema.md) and [export fields](data-extraction-specification.md#export-contract). |
| `/dataset` | `report_count`, `first_date`, `last_date`, `with_coordinates`, `without_coordinates` and `extraction_status`, an object with a count per status. |
| `/reports` | An array with every report, ordered by `id`: `id`, `state`, `county`, `date`, `time`, `lat`, `lon`, `event_type`, `tornado_rating`, `wind_speed_mph`, `hail_size_in`, `property_damage_usd`, `injuries`, `deaths`, `damaged`, `summary` and `unsettled`. `damaged` is empty if the text denies damage, and null if it says nothing. Values come without quotes. `lat` and `lon` are both null unless the pair can be plotted. `unsettled` names the null fields whose value the text may state but extraction could not settle. All other null fields are not stated. The client filters, sorts and pages the rows, which does not change the IDs of an answer. |

Example `/health` data response when report access is ready and inference is unavailable:

```json
{
  "data_status": "ready",
  "inference_status": "unavailable"
}
```

## Errors and retries

| HTTP status | Use |
| --- | --- |
| 200 | A completed answerability response, report/dataset resource, or health data ready result. Zero matches and genuine abstention are completed outcomes. |
| 404 | Unknown report ID with data ready. |
| 422 | Invalid request body or field value. |
| 503 | `data_not_ready`: prepared data is missing or stale. `inference_unavailable`: the model cannot be reached or refused the request. `inference_limit_reached`: the provider still refuses requests after the retries because of a rate limit. The message says when to try again, in the local time of the server, or `in a few minutes` if the provider names no time. With a [paid model](#paid-model) this happens only if the limit is met while the provider is set up. An account without credit is `inference_unavailable`, and only the server log names the cause. |
| 500 | `question_not_understood`: no valid plan after one repair. `evidence_not_verified`: no quote passed the checks, also if the model then withdrew its quotes. `internal_error`: anything else. |

404 uses the code `not_found`, 405 `method_not_allowed` and 422 `invalid_request`. Every error except the health response has the same envelope. Paths and provider replies go only to the server log, under the same trace ID. For example, an unavailable planner returns:

```json
{
  "error": {
    "code": "inference_unavailable",
    "message": "The question could not be processed. Try again when the model is available."
  },
  "trace_id": "example-error-001"
}
```

Use bounded repair for invalid model output and bounded retry/backoff for transient provider failures. Do not classify an operational error, unavailable provider, invalid query plan, or timeout as evidence that a fact is absent. The browser can retry a question and still use report detail as long as prepared data is ready. Keep credentials, raw infrastructure diagnostics, and unrestricted query traces out of ordinary responses.
