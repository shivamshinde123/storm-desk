# Storm Desk system architecture

Planning status: proposed local assessment architecture. Source: [Project specification, §§3, 7–9 and 13–14](PROJECT_SPEC.md#3-architecture-and-scope). The deployment boundary is a browser, a local API, prepared artifacts, and a configured inference backend. The corpus contains 300 reports. No production user count, load target, or availability commitment is specified.

```mermaid
flowchart LR
    CSV[Supplied CSV] -->|offline| Ingest[Ingestion and validation]
    Rules[Assignment rules] -->|offline| Ingest
    Ingest <-->|extraction inference| Model[Application model backend]
    Ingest --> Export[Strict records.jsonl]
    CSV --> Prepare[Artifact preparation]
    Export --> Prepare
    Ingest -->|provenance and residual text| Prepare
    Prepare --> DB[(DuckDB)]
    Prepare --> Index[Local narrative index]
    UI[React dashboard and local map] <-->|synchronous HTTP| API[FastAPI]
    API <--> Flow[Question workflow]
    Flow -->|read-only queries| DB
    Flow -->|filtered search| Index
    Flow <-->|planning and optional synthesis| Model
    Flow --> Verify[Evidence and result validation]
    Verify --> API
    CSV -.-> Eval[Offline benchmark and evaluation]
    Rules -.-> Eval
    API -.->|application outputs| Eval
```

## Boundaries and data ownership

| Boundary | Owns | Operational behavior |
| --- | --- | --- |
| Supplied inputs | Source IDs, geographic and temporal metadata, unaltered narratives, and PDF-derived assignment rules | Read as supplied. Longitude, latitude, and geographic metadata must not be enriched from external sources. |
| Offline ingestion | Validated assignment export and optional audit/cache | Make bounded inference calls, checkpoint progress, and preserve failure reasons. Validate ID coverage before accepting the export. |
| Offline artifact preparation | DuckDB and local narrative indexes | Build from the same compatible inputs. Rebuild missing inexpensive indexes on startup where possible. Do not re-extract all reports during normal startup. |
| Runtime workflow | Per-request plan, exact cohort, contributors, result, and evidence | Read prepared data. Treat the question and source text as untrusted content. Run only allowlisted plan operations and validated evidence synthesis. |
| Browser | Question, current results, table and map presentation, selected report | Use public API responses. A map rendering problem leaves evidence and the table accessible. |
| Evaluation | Versioned reference cases, frozen labels, quarantine, metrics and traces | Use models B/C separately from application model A. No evaluation model has access to external storm facts or tools. |

The CSV, validated export and current artifacts must agree on report IDs and relevant source/schema versions. Query and contributor lookup use the same prepared dataset and constraints. Offline writes prepare the next artifact set. Serve reads from a coherent compatible set, and reject a stale or incomplete set in readiness. The browser uses complete matching ID sets for results and fetches report detail by ID. A question does not mutate the dataset. Recovery is a rebuild from supplied CSV, validated `records.jsonl`, and matching compatible artifacts. A production backup schedule and formal recovery objectives are outside assessment scope.

## Failure boundaries

| Failure | Planned behavior |
| --- | --- |
| Invalid CSV or unusable export | Fail preparation acceptance and surface the reason. Resume from matching checkpoints after correction. |
| Stale DuckDB or narrative index | Expose degraded data readiness. Rebuild missing inexpensive indexes from validated data when possible and avoid serving mismatched IDs or artifacts. |
| Embedding backend or model unavailable | Rank with BM25 alone and say so in the answer. Preparation fails with an error instead, and the published set stays. |
| Application inference unavailable | Distinguish provider availability from prepared-data readiness. A failed required planner produces an operational error. Report detail can remain available when prepared data is valid. |
| Invalid or unsupported plan | Use bounded repair for invalid output. Ask a focused clarification for ambiguity, or abstain for a supported determination of unavailable facts. |
| Invalid evidence | Use a validated deterministic fallback where available. Otherwise surface a limitation or operational error as appropriate. |
| Missing coordinates or map renderer failure | Keep the report table and source access available. |

The small fixed corpus allows an embedded single-table analytical store and local exhaustive vector scoring within the filtered set. There is no separate database server, vector service, production queue, or distributed runtime. The source identifies future expansion in schema coverage and benchmark breadth. Any larger deployment or public access changes the privacy, capacity, and release assumptions and requires a fresh review.

## Release compliance review

Updated on 2026-12-13 for the submission. The application processes supplied narratives and questions, produces records and a local log, and may use OpenRouter as a free inference provider. It then receives the prompts: one narrative per extraction call, all narratives if embeddings are enabled, the question, and the narratives read for an explanation. No accounts, purchases, advertising, tracking, marketing email, notification permissions, or installer are in the assessment scope. The app is for an underwriter and assessment reviewer. Hosting, regions and a support contact are open under [D-10](decision.md#open-questions-for-discussion).

With the default setting, inference connects to an installed local Ollama model over loopback, and cloud models and redirects are refused. With `LLM_PROVIDER=openrouter`, prompts go over HTTPS to OpenRouter and the model's provider, which may keep them or train on them. The key is sent only to OpenRouter and is never logged. The public repository excludes the supplied CSV, raw replies, and generated checkpoints under `data/`. Use Ollama for any report that may not be shared.

| Control | Classification | Evidence or action |
| --- | --- | --- |
| Privacy Policy and Terms of Service | not applicable for now | The app runs on the user's computer, without accounts or a hosted service. The README says what each model option sends out. Needed before any hosted version. |
| Refund and Cookie Policies | not applicable | The app takes no payment and sets no cookies. |
| Cookie banner and consent for optional processing | not applicable | No optional tracking or unrelated form collection is planned. The question input exists to provide the requested answer. |
| Data minimization and purpose limitation | pass, with a notice | Conversations are kept in the page only. The console shows paths, trace IDs, costs and errors. With OpenRouter, the question, earlier turns and the report texts that are read leave the computer. |
| Third-party SDK and dependency audit | pass | Checked on 2026-12-13: the packages that run have MIT, BSD, ISC, Apache-2.0 or PSF licenses. The font Inter has the OFL-1.1. The build also uses `lightningcss` (MPL-2.0), which is not part of the page. Also, `npm audit --omit=dev` finds 0 vulnerabilities. In a browser test, the page loaded nothing from another address. |
| Dark patterns, hidden charges, forced continuity, and obstructed cancellation/deletion | notice in the README | At the free limit, questions use the paid credit of the key's owner, and the page does not say so, as the project owner decided. The README says it in bold, the log shows each cost, every request has a price cap, and `PAID_MODEL=none` turns it off. Show it on the page before other people use the app with a key that they pay for. |
| Reviews, endorsements, and product claims | pass | Numbers come from [EVALUATION.md](EVALUATION.md), with sample sizes and limits. |
| Accessibility | pass for automated checks | On 2026-12-13, axe found no problems in the start, answer, report and error views at 1,440 and 390 pixels. No person has tested it with a screen reader. |
| Keyboard navigation | pass | A script asked questions, opened a source and closed the report by keyboard. Every pin is also a table row. |
| Publisher and support/privacy contact | open | The project owner names a contact with the submission. |
| Children's privacy and parental consent | not applicable | The project targets professional underwriting and assessment review. No child-directed use or age collection is proposed. |
| Marketing email preferences and unsubscribe | not applicable | No marketing email mechanism is planned. |
| License provenance and notices | open | The repository has no license, so others may read but not reuse it. Rights to publish the supplied reports are not confirmed, so they stay out of it. Map outlines come from Natural Earth and the US Census Bureau, both public domain. |
| Access, export, correction, retention, closure and deletion | pass | Everything is in `data/` and can be deleted there. Providers of free models may keep prompts, which the README says. |
| Installer, store, signing, permissions, auto-start and notification controls | not applicable | Local browser application and repository-based startup. No packaged installer, store listing, or privileged platform integration is proposed. |

Re-run this review before release and when relevant data collection, providers, SDKs, payments, marketing, audience, permissions, regions, or publisher details change. Jurisdiction-dependent publication and provider questions require qualified review when applicable. This AI-assisted review is not legal advice and does not replace review by qualified counsel for the product's jurisdictions and business model.
