# Storm Desk decision log

Source: [Project specification v1.1](PROJECT_SPEC.md). Dates identify when decisions were recorded in this planning set. No implementation or assessment confirmation is implied. `TBD` marks choices that require confirmation or implementation evidence.

## 2026-12-12 planning record

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Preserve the original text and a strict, report-level export. Prepare DuckDB and search artifacts separately. | The assignment scores one record per ID. The original text remains available for evidence and search even when extraction is partial. Derived artifacts can be reproduced. | The assignment changes the export contract or a derived artifact uses a different source or version. |
| Use a validated LLM plan and deterministic dispatch, SQL, normalization, calculation, and formatting. | One planner can interpret paraphrases. The compiler accepts validated plans and binds filter values. LangGraph is proposed, with plain Python dispatch as the timebox fallback. | A pilot shows an orchestration blocker or recurring plan errors. |
| Filter before retrieval. Start with BM25 as the fallback, then add local embeddings and RRF if time permits. | Exact metadata reduces the eligible cohort. Ranked results can support qualitative claims while arithmetic uses the entire eligible structured cohort. | Retrieval evaluation shows missed relevant reports or embedding input limits require chunking. |
| Use a local coordinate grid and no external geographic services. | The map shows only supplied positions and complies with the source boundary. Without coordinates, the table remains the way to inspect a report. | The source restriction changes. |
| Use distinct model identities for the app, benchmark generation, and evaluation. | Independent audit helps identify unsupported labels. A frozen model-audited sample is silver-standard evidence and may still carry correlated errors. | A pilot shows throughput or free-model constraints, or the assessment timebox leaves evaluation incomplete. |
| Use the workspace-standard `tech-stack.md` and `ui-ux-wireframes.md` as the maintained files. | `techstack.md` and `wireframe.md` are entry points to the same documents, so the requested filenames work without duplicate specifications. | The project naming convention changes. |

## 2026-12-12 source and record contracts (issue #2)

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Fail the whole CSV load on the first invalid required field. Only coordinates degrade to null. | The export must cover every input ID, so a skipped row would hide a coverage gap. | The supplied CSV changes and has rows that cannot be repaired. |
| Store the three decimal measurements as JSON numbers (`float`) in `StormRecord`. | Pydantic serializes `Decimal` as a JSON string. Keep `Decimal` for normalization arithmetic and convert the final value when building the record. | D-05 sets an export precision. |
| Check sentence count with a small abbreviation list. | It needs no dependency. A summary whose first sentence ends in an abbreviation can pass as one sentence. An unlisted abbreviation before a capital or digit can be rejected. | The extraction pilot shows either error. |
| Accept repeated categories in `damaged`. | The assignment does not state whether two quotes for one category are allowed. Deduplication belongs to normalization. | The grader's expectation is confirmed. |

## 2026-12-12 extraction and normalization (issue #3)

| Decision | Rationale and trade-off | Revisit when |
| --- | --- | --- |
| Refuse Ollama models that run remotely, and any server address that is not loopback. | Ollama serves cloud models through the same local address. One would send supplied narratives to another host. | A hosted provider is approved under D-10. |
| Checkpoint raw replies and assess them again on every run. | A stored result cannot hide an edit, an interruption or an outdated rule. Rule changes after the pilot do not repeat slow inference. Assessment takes milliseconds. | Assessment becomes expensive. |
| Hash the prompt and response schema for their versions. | An edit cannot keep an old version by mistake. A wording change retires every checkpoint. | Cosmetic prompt edits become costly. |
| One invalid candidate leaves its field null, apart from `damaged`. | The rejected candidate could be the true maximum or a conflicting count. This lowers coverage when a model misquotes. | The pilot shows many fields lost this way. |
| Scan the narrative for stated values that the model did not list. | A missed value would otherwise be exported as absent, or a smaller one as the maximum. The scan uses fixed patterns and can cost an extra correction. | The pilot shows false alarms or misses. |
| Correct only the fields with open problems. | In a local trial with a synthetic report, a full correction lost an event type that was right the first time, and each reply took about 150 seconds. Passed fields are not reconsidered, even if a correction would improve them. | The pilot shows passed fields that need a second look. |
| Ask for review, and do not reject, when an event or asset quote lacks a direct keyword. | Keyword lists are incomplete, so a miss does not prove a wrong label. | The independent audit supplies better labels. |
| Replace an invalid summary with one verbatim source sentence, flagged as failed. | A long or ungrounded summary should not discard validated fields. The record fails if no source sentence meets the limit. | The pilot shows frequent fallbacks. |

These provisional rules settle details that the assignment leaves open. Confirm them with D-03 through D-06.

| ID | Case | Provisional rule |
| --- | --- | --- |
| D-12 | Lower bounds, such as `greater than 210 mph`, `at least 10 injuries` or `larger than a golf ball` | Export the stated number and note the bound. A value stated only as an upper limit, such as `below 10 mph`, is not exported. |
| D-13 | Several counts or dollar amounts | Use an amount whose quote says it is a total. Otherwise different amounts are ambiguous, and nothing is summed. Equal nonzero amounts in one sentence are also ambiguous. Equal amounts in different sentences count as one fact and ask for review. |
| D-14 | One casualty described without a number | `A man drowned` counts as 1. `The guide died` or `he was pronounced dead` has no count and stays ambiguous. Several supplied reports use such wording, so confirm the grader's expectation. |
| D-15 | Partial denials, such as `no serious injuries` | Ambiguous, not zero. |
| D-16 | Several EF ratings | Export the one rating whose nearby wording rates the tornado, such as `EF-4 tornado` or `rated EF-4`. Otherwise ambiguous. A single distinct rating is accepted from any wording. |
| D-17 | An unsupported hail size beside a known one | Null under D-04, even next to a clearly larger measurement, because the assignment gives no size for the descriptor. An explicit `largest` statement or an equivalent in parentheses settles it. An unsupported lower end of a range does not matter. The same rule covers wind in other units. |
| D-18 | Costs other than damage, such as firefighting or debris removal | Not property damage. Repair and replacement costs count as damage. `No damage` does not mean zero dollars. |
| D-19 | Hail fractions | `quarter inch` is 0.25. `quarter` without a unit is the coin, 1.00. |

## Open questions for discussion

| ID | Ambiguity or tension | Working interpretation and confirmation needed |
| --- | --- | --- |
| D-01 | The specification cites `ASSIGNMENT(1).pdf`, and the workspace contains only the specification and CSV among the source materials. | `TBD` direct PDF verification. Use the specification as the planning source and verify grader-sensitive details against the PDF when available. |
| D-02 | Hybrid answers are P1 in §§1.4 and 8.1, but §16.1 lists them in the definition of done. | Keep hybrid as proposed P1, test it for submission if enabled, and confirm whether it gates submission. Regardless of the decision, only offer enabled example questions and disclose unavailable capability. |
| D-03 | The assignment example gives an array for `damaged`. The grader's empty-array expectation is `TBD`. | Proposed `[]` when no supported asset category is identified. Keep explicit no damage, unknown, and failure distinguishable through internal status. Confirm grader interpretation. |
| D-04 | The specification requires the largest hail diameter and forbids invented conversions. A range can end in an unsupported descriptor. | Proposed `null` maximum when an unsupported candidate could be larger, with exact residual wording and validated smaller candidates retained internally. Confirm grader treatment. |
| D-05 | Storage should retain precision. The grader precision and display rounding policy are unspecified. | Use the wind factor `1.15` exactly in Python, preserve normalized precision, and treat up to two display decimal places with trailing zeros trimmed as provisional. `TBD` storage scale, display rounding mode, and grader tolerance. |
| D-06 | Some narratives include multiple event types, repeated casualty or damage amounts, lower-bound wind phrases, or multiple tornado ratings. | Prefer the primary reported event and explicit totals. Sum only clearly disjoint components under documented rules. Preserve qualifiers and flag any ambiguous required value. `TBD` representative multi-event, component-total, multiple-rating, and lower-bound policies before their fixtures are finalized. |
| D-07 | The response sketch does not fully define request shapes, matching ID semantics, status codes, or expanded evidence transport. | Use the [proposed API contract](api-specification.md). For table and map, matching IDs represent the exact filter cohort for analytics and relevant hits for retrieval. Carry contributors separately. `TBD` size and timeout limits, and any optional pagination service. |
| D-08 | Local hardware fit, backend quota, compatible dependency versions, and the free-tools rule for a paid coding subscription are unverified. | Prefer a local free pilot, with verified free inference as a fallback. `TBD` providers, versions, exact model identities, runtime limits, and any interpretation of the subscription rule. Select distinct A/B/C models or report independent evaluation as incomplete. |
| D-09 | The specification lists percentages without defining every denominator, and warns against dropping ties without specifying every ranking cutoff policy. | Require an explicit denominator. Assess known-value and eligible-cohort questions separately, exposing missing data. Return all tied extrema and use clarification for ambiguous metrics. `TBD` top-N cutoff tie policy and the final allowed operation/filter combinations. |
| D-10 | Repository sharing is required for the assessment. Public hosting, distribution regions, publisher/support contact, asset redistribution rights, and any hosted-provider data terms are unspecified. | Keep delivery at local assessment scope. Finish the [planning compliance review](system-architecture-document.md#release-compliance-planning-review) before distribution. `TBD` release and sharing details where applicable. |
| D-11 | Section 1.4 lists the LLM planner and regression evaluation at P1. Sections 8 and 15 use the planner in the proposed baseline, and §16.1 expects a deterministic suite and an independently audited benchmark smoke test. | Use one validated LLM planner as the proposed implementation for the required routes. Keep deterministic verification and plan to run the independent smoke test. Disclose any incomplete independent evaluation if distinct free models are unavailable. Confirm which evaluation evidence gates submission. |

Record confirmed outcomes here with the reasoning and the questions they supersede. Update the affected contracts and flow when decisions materially change.
