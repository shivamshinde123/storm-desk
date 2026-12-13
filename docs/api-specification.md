# Storm Desk API specification

Status: the `/ask` response contract is implemented in `backend/schemas/answer.py`. The HTTP routes are proposed. Source: [Project specification, §§9–11 and 14](PROJECT_SPEC.md#111-api-design). Paths and purpose follow the source. Field names added to clarify the sketch, HTTP status mappings, and example payloads are proposed design choices. They are tracked under [D-07](decision.md#open-questions-for-discussion).

## Conventions

Use JSON over synchronous HTTP. Resource paths are unversioned for the local assessment. The baseline has no user accounts or authentication. The API is intended for local use. Public access, authentication, user-specific limits, and public API version policy have not been specified. Questions are read-only with respect to the dataset. No streaming, background answer retrieval, or idempotency keys are required by the assessment. A retry sends a fresh question and can pay the inference cost again. A trace ID identifies a request for diagnosis and is independent of report IDs.

| Method and path | Required scope | Purpose |
| --- | --- | --- |
| `GET /health` | Baseline | Show prepared-data readiness and report inference state separately. |
| `POST /ask` | Baseline | Validate a question, run the workflow, and return answer, evidence and report sets. |
| `GET /reports/{id}` | Baseline | Fetch a report by source ID with original text, structured values and evidence. |
| `GET /dataset` | Baseline | Fetch coverage, dates and extraction status. |
| `GET /reports` | Optional | Fetch paginated or filtered report rows if enabled. Parameters and sort capabilities are `TBD` to the extent needed by the implemented UI. |

## `POST /ask`

Request body contains `question`, a nonempty string after trimming. The request is for one question. Reject invalid JSON, blank questions, and length violations. The maximum length, provider timeout, total execution budget, and response size limits are `TBD`. All returned ID sets are complete for their declared scope, so bounds must account for up to 300 IDs. Evidence can be batched or paginated as a compatible extension only if the complete applicable IDs and a way to retrieve remaining evidence are preserved.

```json
{
  "question": "What was the estimated peak wind in report SD-0001?"
}
```

| Response field | Type and meaning |
| --- | --- |
| `status` | `answerable`, `partially_answerable`, `unanswerable`, or `needs_clarification`. All four are completed workflow outcomes. |
| `route` | `analytical`, `retrieval`, `hybrid`, `unsupported`, or `clarification`. `dynamic_analytics` is reserved for the disabled stretch route. |
| `answer` | Plain-language answer, supported portion, abstention, or focused question. |
| `computed` | Result of the analytical and hybrid routes, otherwise `null`. See [computed result](#computed-result). |
| `sources` | Evidence references linked to report IDs and claims. Keep complete applicable sources accessible. |
| `eligible_report_ids` | Full exact-filter cohort examined for eligibility when applicable. For retrieval it also includes reports whose event type is unknown, since their text is searched too. Empty when execution stops before a cohort is determined. |
| `matching_report_ids` | Exact structured filter cohort for analytical and hybrid results. Relevance-ranked report hits for retrieval. The UI uses this complete set for the table and map. |
| `contributing_report_ids` | IDs used directly in the returned result or explanation. For exact report counts this is the matching set, for known-value aggregates it contains contributing values, and for extrema it includes every tied winner. For qualitative claims it contains the supporting source reports. Grouped results retain contributors by group in the typed result. |
| `match_scope` | `exact`, `ranked`, or `null` when no result set was established. The UI labels ranked matches as non-exhaustive. |
| `map_points` | Objects with `report_id`, `lat`, and `lon` for the subset of matching IDs with a valid coordinate pair from the same prepared data. |
| `limitations` | Array of plain-language scope, coverage, unsupported capability, or uncertainty explanations. |
| `trace_id` | Diagnostic request identifier. |

An evidence reference contains `report_id`, `field_or_claim`, `quote`, and `evidence_kind` (`narrative` or `metadata`). Narrative evidence has a nonempty exact quote. Metadata evidence identifies the metadata field or claim and may have a null quote. Offsets are not sent, since the viewer can find an exact quote in the narrative. A displayed value is backed by relevant complete contributors and evidence, or an explicit valid empty result. When no supporting fact is returned, sources may be empty.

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
  "match_scope": "exact",
  "map_points": [{"report_id": "SD-0001", "lat": 37.0264, "lon": -89.7649}],
  "limitations": [],
  "trace_id": "example-ask-001"
}
```

## Read endpoints

| Resource | Response contract |
| --- | --- |
| `/health` | `data_status` is `ready` or `not_ready`. `inference_status` is `available`, `unavailable`, or `unknown`. Return 503 when prepared data is unusable. Ready prepared data can return 200 even with inference unavailable. Clients must inspect both fields when deciding whether the question workflow can run. |
| `/reports/{id}` | `id`, `state`, `county`, `date`, `time`, `lat`, `lon`, `original_text`, prescribed structured values with their quotes, `damaged`, `summary`, and extraction status relevant to the viewer. Use ISO dates and source time without an inferred timezone. An unknown ID returns 404 when data is ready. See the [database schema](database-schema.md) and [export fields](data-extraction-specification.md#export-contract). |
| `/dataset` | `report_count`, minimum and maximum source date, counts with and without valid coordinate pairs, and extraction status counts derived from prepared data. Return 503 if the prepared data cannot supply the summary. |
| `/reports` | Optional report rows and any pagination metadata. Clients may load details for matching IDs in the baseline. Sorting and pagination must keep the answer cohort clear, and a displayed page cannot redefine the IDs used for evidence or the map. |

Example `/health` data response when report access is ready and inference is unavailable:

```json
{
  "data_status": "ready",
  "inference_status": "unavailable"
}
```

## Errors and retries

| HTTP status | Proposed use |
| --- | --- |
| 200 | A completed answerability response, report/dataset resource, or health data ready result. Zero matches and genuine abstention are completed outcomes. |
| 404 | Unknown report ID with data ready. |
| 422 | Invalid request body or field value. |
| 503 | Prepared data or a required execution dependency is unavailable. The health endpoint reports dependency state directly. |
| 500 | Unexpected processing failure without a validated fallback. |

Use a safe error envelope for non-health errors. For example, an unavailable planner returns:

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
