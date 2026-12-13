# Storm Desk product requirements

Planning status: proposed. Source: [Project specification, §§1, 11–12 and 15–17](PROJECT_SPEC.md#1-project-overview-and-assignment-requirements). The supplied CSV is present. The assignment PDF cited by the specification was unavailable in the workspace during this documentation pass, so PDF-specific requirements are attributed to the specification. See [the decision log](decision.md#open-questions-for-discussion) for questions to resolve before implementation or submission.

## User and goal

An insurance underwriter needs to ask natural-language questions about the 300 supplied US storm reports, get a trustworthy answer, and inspect the original text. An assessment reviewer needs to run the app locally and check the same behavior with unseen questions. This is a local assessment application for a fixed corpus. The project does not specify production traffic, availability commitments, or public distribution.

| User need | Observable outcome |
| --- | --- |
| Compare reports by state, date, event type, or a supported metric | The answer uses the eligible records and deterministic arithmetic, with the unit and denominator visible where relevant |
| Continue from an earlier answer | The user can ask a short follow-up or answer a clarification, and sees the complete question that was answered |
| Find descriptions of an impact | The user can distinguish relevance-ranked hits from exhaustive matches and see the supporting report text |
| Verify a claim | A source opens the original report and highlights the exact quoted words, or identifies source metadata as the basis for the claim |
| Understand incomplete evidence | The user can distinguish zero matching reports, an unknown value, partial coverage, ambiguity, and a processing error |
| See where matching reports were recorded | The map plots supplied valid coordinates, and the same results remain inspectable in the table even when coordinates are missing |

## Requirements and acceptance

| ID | Priority | Planned behavior | Acceptance evidence |
| --- | --- | --- | --- |
| SD-01 | P0 | Export one `records.jsonl` object per report in the prescribed field set. Preserve exact quotes and deterministic normalization. | Exactly 300 unique source IDs, all fields and types validated, verbatim evidence checked, and unresolved extraction failures disclosed |
| SD-02 | P0 | Answer supported counts, comparisons, and aggregates using DuckDB and Python over the full structured cohort. | Fixtures cover zero matches, all unknown, explicit zero, partial coverage, ties, report-level deduplication, and correct contributors |
| SD-03 | P0 | Search the original narratives for qualitative questions and return evidence-backed findings. | Representative questions return relevant source text, respect validated filters, and label ranked results as non-exhaustive |
| SD-08 | P0 | Answer questions that need a calculation and a description of the same reports. | The calculation runs first, the description comes only from the reports that the result is about, ties are kept, and a failed description leaves the calculated part with a limitation |
| SD-09 | P0 | Answer follow-up questions that refer to earlier questions and answers, including short replies to a clarification. | A follow-up becomes one complete question that is shown with the answer. It keeps the states, reports, dates and measurements of the follow-up and adds none that the conversation lacks. An unrelated new question is answered on its own. |
| SD-10 | P0 | Ask one short question if a follow-up is unclear. | The app asks before it drops the event type, state or period of the last question, if a reference has several meanings, and if a follow-up is not understood. It does not ask about a complete question, and accepts a short reply. |
| SD-11 | P1 | Switch to a paid Claude Haiku or Sonnet model by itself if the free requests are used up. | The page asks nothing and shows nothing about it. Free requests come first, every paid request has a price cap, and the server log holds the cost. `PAID_MODEL=none` turns it off. No Opus or Fable model is accepted |
| SD-04 | P0 | Give report IDs and exact supporting words for factual claims. Identify metadata-based claims as such. Return an explicit limitation or ask for clarification when warranted. | Verify claim-to-source attribution, distinguish four answerability states and operational failure, and provide all applicable contributor IDs |
| SD-05 | P0 | Provide a small API and a single page with question input, answer, sources, matching-report table, and map. | The user can open a report from the sources, a table row, or a map pin. Missing values display as `Not reported`, and results without valid coordinates remain in the table with no pin. |
| SD-06 | P0 | Keep the application, benchmark, and evaluator within the source and tool constraints. | Event facts come from the CSV, and domain definitions and conversions come from the supplied materials. Use free/open-source tools or verified free inference tiers and keep credentials out of the repository. |
| SD-07 | P0 | Deliver planning, reproducibility, assessment, and demonstration materials. | Separate `PLAN.md` written before coding, one-command README with prerequisites, `records.jsonl`, actual coding-agent prompts, a repository link, evaluation results with limitations, and a three-minute recording |

The proposed design uses one LLM planner with a validated structured plan. The specification lists additional quality work at P1, including vector and lexical fusion, internal `remaining_information`, and regression evaluation. BM25 with validated filters is the timeboxed text-search baseline. Dynamic extraction and analytics for unmodeled fields is P2 and disabled for the planned baseline. Wider retrieval ablations and a richer evaluation dashboard are also stretch work.

## Product boundaries

- The unit is a report. Separate IDs can describe the same meteorological event. A count or damage sum is scoped to reports, and damage sums may contain overlapping reports.
- The application does not estimate insured losses, rank claim payouts, predict storms, automate underwriting decisions, or infer population-level risk from the sample.
- The map shows the supplied coordinates over bundled outlines of countries and US states. The outlines are only drawn, and no answer uses them. The map uses no external tiles and no geocoding.
- The existing specification profiles 44 states, a date range from 2025-01-05 through 2025-12-31, and 197 reports with coordinates out of 300. Runtime dataset summaries will derive coverage from prepared data.

## Evaluation and delivery

Record quality is worth 35 points, answers 25, usability 20, and planning and AI collaboration 20. Prioritize record coverage, schema and quote validity, supported conversions, exact analytics, and transparent limitations. Evaluate extraction, planning, retrieval, arithmetic, source support, and abstention independently. Measure abstention recall and precision together. The source proposes targets of at least 95% recall and 90% precision, and measuring p50 and p95 latency. These are evaluation goals. No scores or latency targets have been achieved or confirmed in this planning phase. The [technical design](technical-design-document.md#evaluation-and-verification) defines verification scope and reference generation.

The assessment targets four hours of implementation with a six-hour stop. If incomplete, submit the implemented work with three brief next steps. The final 10–20-line `PLAN.md` must precede coding and include ordered work, time estimates, and AI-agent delegation. The specification calls for submission within seven days and a 15-minute live review covering startup, three new questions, and a small AI-assisted change. The assessed timebox and submission artifacts are tracked separately from this planning documentation.
