# Storm Desk technical design

Planning status: proposed. Source: [Project specification, §§3–10 and 12–15](PROJECT_SPEC.md#3-architecture-and-scope). The [decision log](decision.md#open-questions-for-discussion) tracks assumptions and unresolved choices, including ambiguous extraction, model selection, and limits. The design targets one local assessment installation with a fixed 300-report dataset.

## Preparation and extraction

1. Validate and type the eight CSV columns. Preserve report ID and original narrative exactly. Reject duplicate IDs and keep reports with missing map coordinates in the dataset.
2. Start with an extraction pilot of 5–10 representative reports. Send one report ID and one narrative per inference request until attribution is validated. The model supplies raw values, units, ranges, context, exact quotes, a summary, and optional residual spans.
3. Validate the model output with Pydantic. Check report ID, field and enum types, evidence substring and context, raw candidates, and one grounded summary sentence of at most 30 words. Keep source text unchanged through validation.
4. Normalize and choose supported values in Python. Compare wind candidates after conversion. Preserve qualifiers and use the exact quote for the winning measurement. Beside an unsupported hail size, export the largest convertible size for review unless the text identifies a larger unconvertible size. See [D-17](decision.md).
5. Use bounded correction after validation errors. Checkpoint accepted records and reuse only compatible cache entries keyed by source hash and model, prompt, and schema versions. An unresolved value may export as null only within a structurally valid record. Audit its failure and keep failed extraction separate from a source omission.
6. Validate input/export ID set equality and one line per source report. Combine the CSV and validated export by ID to prepare DuckDB. Build BM25 from the original narrative, and optionally build local embeddings from that same narrative. Each artifact carries enough version information to reject stale derived data. See [extraction rules](data-extraction-specification.md) and [database schema](database-schema.md).

## Query plan and execution

Status: implemented in `backend/schemas/plan.py`, `backend/analytics/engine.py` and `backend/workflow/`, except for dynamic analytics. Embeddings and rank fusion are in `backend/retrieval/semantic.py`.

The planner receives the question, supported fields, operators, metric definitions, allowed routes and coverage rules. It does not need the full corpus and receives no tools for source discovery. Pydantic validates the plan before deterministic dispatch. Planner repair is bounded to one attempt as proposed in §9.4. Treat unresolved meaning as `needs_clarification`. If a failed planner cannot establish meaning or answerability, return an operational error.

| Plan element | Planned validation and use |
| --- | --- |
| `route` | `analytical`, `retrieval`, `hybrid`, `unsupported`, or `clarification`. `dynamic_analytics` is reserved for the optional stretch route. The plan schema rejects it, and a question that needs it is `unsupported` with the reason `unmodeled_calculation`. |
| `filters` | An array of validated `field`, `op`, and typed `value` constraints. Resolve categories, geography, and dates against the schema and known dataset values. The operators are `eq`, `ne`, `in`, `known`, `unknown`, and, for numbers, dates, times and ratings, `gt`, `gte`, `lt`, `lte`. All filters apply together. The planner copies a measurement as written, and Python converts it with the extraction rules. |
| `operation` and `metric` | Report counts, known-value counts, supported sums, averages, minima and maxima, grouped aggregation, sorting, top-N, and defined percentages. `METRICS` in `backend/schemas/plan.py` is the registry of allowed combinations. A wind or hail sum is rejected. |
| `group_by`, `sort`, and `limit` | Allow only supported groupings, sorting fields, and typed limits. Preserve all tied extrema. A limit needs a sort, and everything tied with the last place is kept. Group keys are `state`, `county`, `month`, `event_type`, `tornado_rating` and `damaged`. |
| `percentage_of` | The condition whose share is asked. `filters` select the reports it applies to. |
| `complete` | True if the question insists on the complete figure. Missing values then make the status partial. |
| `retrieval_query` | Retrieval text for the retrieval and hybrid routes. The route itself states whether an explanation is needed. |
| `clarification`, `unsupported_reason` | The question to ask the user, or one fixed reason that selects the wording. |

### Analytical path

- Compile allowlisted operations to parameterized SQL. Field and operator identifiers come from validated enums and compiler templates. Bind values separately. Load trusted prepared data and use a read-only runtime connection. Model text never executes as SQL.
- Query the entire eligible structured cohort. Derive matching IDs and all contributor IDs from the same data and plan. Count distinct report IDs. Avoid double-counting reports with multiple damaged categories. For groups retain contributor IDs by group, and for maxima or minima retain all tied result IDs. Preserve denominator and coverage for percentages.
- Compute aggregate values from known inputs. Keep matching, known, and unknown counts separate, and disclose incomplete extraction when it can affect the result. Average wind speed means the mean of each report's highest supported wind speed. A property damage sum covers stated per-report amounts and can include overlapping reports. An all-null metric yields no supported value, while zero matches yields a valid count of zero.
- Render typed values, units, scope, coverage, ties and display rounding in deterministic templates. A numeric fact quoted directly from a narrative may be cited in qualitative prose. Qualitative synthesis performs no arithmetic.

A condition on an extracted field has three outcomes. It is null when the report has no usable value, and SQL then leaves the report out of the match. These reports are counted as `undetermined_reports` and disclosed, because a miss there is not a no. A damaged asset that is not listed counts as a no only if asset extraction finished. A percentage is the share of all matching reports that are known to meet the condition. The limitation gives the share among the reports that could be checked. If no report matches and some could not be checked, the count is partial, because zero is not established.

### Follow-up questions

A whole question about the reports that refers to nothing before, such as "What was the highest reported wind speed?", is taken as typed, without a model call. A model could add a condition of the conversation to it, and no check can tell that from a right reading. `_is_new` reads fixed patterns: a question word, a verb, the word "report", and no word such as "those", "also" or "the state". It is strict, so "What was the highest wind speed?" still goes to the model. If the model then reads it as a follow-up or asks back, a button on the page asks it again without the conversation. A reply to a question of the app is never a new question: only answers from the reports end with the line about their filter, so the rule applies after those.

`backend/workflow/followup.py` turns a follow-up and the earlier turns into one complete question, so planning, checks and evidence stay the same for every question. Code compares the result with the conversation. States, report IDs, dates and figures must survive from the follow-up. A figure keeps its unit or subject (`mph`, `deaths`) and its comparison (`over`, `at most`). None of these may be new. An abbreviated or slightly misspelled state counts as named. An earlier comparison may not turn around, such as `over 60 mph` into `under 60 mph`, unless the message compares or says `the rest`. A detail after `not` or `instead of` may be left out if the message names another one, while `except` states a condition. Words such as `next` or `after` allow a new date. The last question returned again is refused, and an older one unless the message names its state, report or date. `The same month as SD-0001` is refused, because a plan would then search that report alone. The plan check refuses it in a first question too. A comparison of two named reports is fine. The model also gets the place and date of the reports that an answer names, since the answer text often leaves them out. The checks read fixed patterns and are a safety net. They cannot see a lost measure, so the complete question is always returned.

Dropping a limit can be right or wrong, so the app asks. `_dropped` compares the rewrite with the last question: the event type that its answer lists under `Filters`, its states, and its period. It stays silent if the message was already complete, names another event, state or date, names a report, or widens the question with words such as `overall` or `all states`. A county does not replace its state. A reply to such a question settles only the limit that the app asked about. The model can ask too, in its own words, if a reference such as "it" has several meanings. The reply comes back as the next follow-up.

### Checks of the plan against the question

`backend/workflow/checks.py` and `_checked` in the engine compare the typed plan with plain forms in the question. They read text with fixed patterns and can miss other phrasings, so the filters are also shown under every answer.

| In the question | Requirement |
| --- | --- |
| A measurement, amount or casualty number | A filter on that field has the same converted value and the same direction. Code corrects only the limit itself, such as `gte` for "over". A value of zero or one that the question does not state is accepted only to say that something occurred or not. |
| A report ID, as SD-0012, "report 12", "report number 12" or "reports 12, 14, and 57" | The plan uses only IDs that the question names, in the full form SD-0012, and uses each of them. A date such as 03/15/2025 is no ID. A text search that selects named reports cannot count or total over more than one of them, and an exclusion of one report is no such selection. Not checked: whether a named ID is included or excluded as the question says, and a direct comparison such as "which of reports 12 and 14 had more injuries". |
| A state | It is included, or excluded if the question excludes it. This also covers states without reports. |
| A date, month or year | The date filters select exactly that period, with "after", "since", "on or before" and similar words. If the exact days are not certain, such as "late March", "Q1" or "March 1 or 15", the filters only have to be near the named month or year. |
| An EF rating | A filter uses it. |
| "Percentage of X that Y" | X is in `filters` and Y in `percentage_of`. |
| An event type, such as "lightning", "tornadoes" or "thunderstorm-wind", in a calculation | An `event_type` filter with that type, or a group by event type. After "other than", "excluding", "not", "weren't" or "non-", an exclusion of it, and of the events joined to it, as in "excluding tornadoes and hail". Each mention counts. "The largest hail" is a measure that other events report too, so a filter on hail size or a group by event type is enough, but "hail reports", "reports of hail" or "the Hail category" needs the type. If the question names an event, the filter may hold no other type whose words stand outside the named events, so "tornado reports" is not Tornado and Hail, "flash flood" is not Flood, and "excluding tornadoes" does not exclude Hail. A type that the question names outside an exclusion cannot be excluded. Two filters on one field in `filters`, or in `percentage_of`, must both hold, so they must name the same values. A plan that selects only report IDs that the question names, as in "Was SD-0001 a tornado?" or "Was SD-0012 a Hail event?", needs no event filter if it selects one report, unless the question asks for a cohort such as "tornado reports among SD-0001 and SD-0002". The description of a hybrid question, after "and what", "? How", "Please describe" or "Can you explain" and similar, is not checked. Not checked either: which event of a percentage belongs to the group and which to the share, a description that comes before the calculation, and a mention that a group by event type covers although it restricts the reports, as in "mention lightning, grouped by event type". Without this, "How many reports per state mention lightning?" counted all 300 reports. |
| One report ID, as SD-0001 or "report 1", and "than the others", "than all of the rest", "than any other report" or "than other reports" | No filter can compare one report with others, so the plan must be `unsupported`. In a text search, "than the others" counts only with the word report, since "roads closed longer than the others" compares parts of one report. |

### Retrieval and hybrid paths

Retrieval filters only by source metadata and event type. The planner prompt uses the event type only for "reports of a type", and puts a word that describes what happened, such as flooding, in the search, since reports of another type can describe it too. A road or bridge that is only flooded, closed or blocked is not damaged, so such a question is no filter on damaged roads. Reports with an unknown event type stay eligible and are disclosed, because their text can settle what extraction left open. A hybrid explanation reads the winning reports of a minimum, maximum or list, and otherwise every matching report of the shown groups or cohort. If a question ranks groups, as in "which state had the highest", the explanation reads the whole winning group and starts with the winning report.

Implemented limits: BM25 returns up to 10 reports. The model reads them in rank order up to 8,000 characters of narrative. If at most 10 reports are eligible, all are candidates, and a search without hits still reads up to 10 eligible reports before abstaining. Each claim has one report ID and one exact quote. Code checks both and extends the quote to its full sentences, so that a part cannot lose its "no". The answer shows those sentences, and no words of the model. The model may name the words of the question that no passage answers. If code finds them as whole words in what the user typed, where an apostrophe or hyphen belongs to its word, the answer adds "The passages above do not answer: “what did officials do about those homes”." and is `partially_answerable`. Other words are left out, since they could state a fact that no quote shows. This includes words that only the rewritten question of a follow-up has, and words over 150 characters. A hybrid answer shows none, since the model there does not see the calculated result and named it as missing. The model still decides which passages are relevant, so relevance needs the independent evaluation. A question that counts, totals or compares a field cannot use the retrieval route, unless it names one report.

- Resolve exact filters in DuckDB before ranking. Use BM25 for lexical ranking. With stored vectors, DuckDB ranks the 10 nearest eligible reports by cosine similarity, and reciprocal rank fusion (`k=60`) merges both rankings. Treat ranking parameters as starting configurations to validate, with `K=10` used for the proposed Recall@10 evaluation.
- Start with one index entry per original narrative. The longest narrative has 4,495 characters, which both tested embedding models accept whole, so there are no chunks. Ollama is told to refuse a text that is too long, not to cut it.
- Provide the synthesis model with selected original narratives and IDs. Ask for structured claims linked to exact source evidence. Validate the quote belongs to the claimed report, is an exact substring, and supports the linked field or claim. Record retrieval scope. Broaden search or inspect eligible text when warranted before stating evidence was not found. A top-K miss or similarity score cannot establish dataset-wide absence.
- For hybrid, perform analytics first. Use the winning report IDs or selected result cohort to scope qualitative evidence. Propagate ties and coverage from the analytical result. A failed retrieval explanation is an operational error. In hybrid, a failure in the qualitative stage may leave a validated analytical portion that can be shown with a limitation.
- If dynamic analytics is later enabled, enumerate all eligible narratives, extract evidence-bearing candidates for the attribute, apply only supported units, and compute deterministically with coverage. A stretch route should never estimate exact totals from text search hits.

## Answerability and failure handling

| State | Behavior |
| --- | --- |
| `answerable` | Show the supported result and scope. A valid exact count of zero may have empty source and match arrays. A request for an explicitly reported subset may be answerable with a coverage caveat. |
| `partially_answerable` | Return the supported portion and disclose what remains unknown. An exact total request with only a known subset is partial. |
| `unanswerable` | Explain the source or capability limitation. A disabled capability is tracked separately from an inherently absent fact in evaluation. |
| `needs_clarification` | Ask a focused question about the unresolved metric or scope. |
| Operational error | Surface data, provider, planning, or processing failure under the API error contract. If a verified deterministic fallback can answer part or all of the question, use its supported result and disclose any limitation. |

The validator checks the typed result, displayed numbers, contributor cohort, evidence kind, and report/quote attribution before a response is sent. Metadata claims use metadata provenance and may include a narrative excerpt for inspection. The API exposes safe errors and trace IDs. Prepared artifacts are checked at startup and expensive extraction runs separately. See [flow](flow.md) and [API specification](api-specification.md).

## Prompt inventory

| Prompt | Model role | Outputs and guardrails |
| --- | --- | --- |
| `prompts/extraction.md` (implemented) | A | Raw candidates, exact evidence, one short summary and internal residual spans. No conversions or arithmetic. |
| `prompts/extraction_review.md` (implemented) | A | The second reading of a report next to its record. Returns the whole record. |
| `prompts/followup.md` | A | One complete question from a follow-up and the earlier turns. |
| `prompts/planner.md` | A | Structured route, field/operator selections, metric, filters and any interpretation limitation. No arbitrary SQL. |
| `prompts/synthesis.md` | A | Claims and exact quotes from the supplied context. Deterministic values may be referenced without recomputation. |
| `prompts/benchmark_labels.md` | B and C | The facts that one report states, as raw values with quotes. Code converts them. |
| `prompts/benchmark_meaning.md` | B and C | How to write down the meaning of a question. Part of the next two prompts. |
| `prompts/benchmark_generation.md` | B | Questions and follow-ups with their meaning. No answers and no arithmetic. |
| `prompts/benchmark_audit.md` | C | The meaning of each question, read without B's version. |
| `prompts/benchmark_relevance.md` | B and C | The reports that answer a question, from a scan of all of them. |
| `prompts/evaluation_judge.md` | C | Whether the quoted passages help and the answer is complete. Code alone judges numbers. |
| `prompts/evaluation_records.md` | C | Whether the quotes of a record show its values, and whether its summary adds anything. |

## Evaluation and verification

Run deterministic validation over all 300 exports, covering exact quotes, normalization, field and enum types, output coverage, and null semantics. Use fixed fixtures to isolate planner, SQL, tie handling, filter compliance, aggregation and response validation. Test a report without coordinates through the same API and UI entry points used in the demonstration.

All 300 reports are labelled, not a sample, so that totals over the whole set have a reference. B and C work without seeing each other's results or the app's. A reference is kept only if both reach it:

| Reference | Accepted if |
| --- | --- |
| A label | Both models give the same value after the conversions, at first or after reading the report again. |
| A calculation | Both meanings of the question give the same result. Where the models dispute a label, the result must be the same with the label of either one. |
| Relevant reports for a text question | Both scans of all reports name them. A report that only one names is ignored in scoring. |
| An unanswerable question | Neither scan finds a report that answers it. |
| A question that needs clarification | Both models call it ambiguous. |

On a disputed label, each model is told the other's value before it reads the report again, so the second reading is no longer blind. A question that fails is kept in the quarantine with its reason. Because disputed cases are left out, the benchmark is easier than real use. These references are model-audited silver-standard labels, and no person has checked them. C also judges, so its own errors can repeat.

A calculated answer is compared twice: operation, measure, value or groups, ranking order and ties. `Right calculation` uses the app's own records, which shows whether it understood the question, and `Same reports` whether the number rests on the same reports. `Right result` uses the agreed labels, which also needs correct records. Abstention is the positive class: recall is `TP / (TP + FN)` and precision `TP / (TP + FP)`. Asking back is neither an abstention nor an answer, and is reported apart. Operational failures count as failures, also as missed abstentions. A run keeps the models, code and files that it began with, and refuses to continue with others. A metric without cases is `N/A`. Results are in [EVALUATION.md](EVALUATION.md).
