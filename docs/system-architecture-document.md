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
| Embedding backend or model unavailable | Use the configured BM25-only implementation when selected for the baseline. Disclose an execution failure if an enabled retrieval path cannot run or be safely serviced. |
| Application inference unavailable | Distinguish provider availability from prepared-data readiness. A failed required planner produces an operational error. Report detail can remain available when prepared data is valid. |
| Invalid or unsupported plan | Use bounded repair for invalid output. Ask a focused clarification for ambiguity, or abstain for a supported determination of unavailable facts. |
| Invalid evidence | Use a validated deterministic fallback where available. Otherwise surface a limitation or operational error as appropriate. |
| Missing coordinates or map renderer failure | Keep the report table and source access available. |

The small fixed corpus allows an embedded single-table analytical store and local exhaustive vector scoring within the filtered set. There is no separate database server, vector service, production queue, or distributed runtime. The source identifies future expansion in schema coverage and benchmark breadth. Any larger deployment or public access changes the privacy, capacity, and release assumptions and requires a fresh review.

## Release compliance planning review

Evidence comes from the source design and the files present at planning. The application will process supplied narratives and questions, produce records and local traces, and may use OpenRouter as a free inference provider. It then receives the prompts: one narrative per extraction call, the question, and the narratives read for an explanation. No accounts, purchases, advertising, tracking, marketing email, notification permissions, or installer are in the assessment scope. The app is for an underwriter and assessment reviewer. Public distribution, regions, and publisher and support contact are `TBD` under [D-10](decision.md#open-questions-for-discussion).

With the default setting, inference connects to an installed local Ollama model over loopback, and cloud models and redirects are refused. With `LLM_PROVIDER=openrouter`, prompts go over HTTPS to OpenRouter and the model's provider, which may keep them or train on them. The key is sent only to OpenRouter and is never logged. The public repository excludes the supplied CSV, raw replies, and generated checkpoints under `data/`. Use Ollama for any report that may not be shared.

| Control | Planning classification | Evidence or action |
| --- | --- | --- |
| Privacy Policy and Terms of Service | action required | Document actual local processing, trace handling, and any hosted inference. Check applicable publication and terms if distribution expands. |
| Refund and Cookie Policies | not applicable | The assessment design accepts no payment and specifies no cookies. Reassess if runtime behavior changes. |
| Cookie banner and consent for optional processing | not applicable | No optional tracking or unrelated form collection is planned. The question input exists to provide the requested answer. |
| Data minimization and purpose limitation | action required | Keep prompts scoped to their purpose. Verify questions, narratives, and traces are sent or retained only as required by each workflow. |
| Third-party SDK and dependency audit | action required | Verify actual SDK data flows, licenses, free-tier terms, and external network behavior after dependencies and models are chosen. |
| Dark patterns, hidden charges, forced continuity, and obstructed cancellation/deletion | not applicable | No checkout, subscription, account closure, or cancellation workflow is planned. |
| Reviews, endorsements, and product claims | action required | Keep demo and submission claims within measured results and recorded limitations. No testimonials or endorsements are planned. |
| Accessibility | action required | Verify labels, alternatives, contrast, error announcements, zoom, focus, screen-reader use, and reduced-motion behavior in the completed page. |
| Keyboard navigation | action required | Verify question submission and evidence access by keyboard, including when map interaction is unavailable. |
| Publisher and support/privacy contact | action required | Assessment submission owner, any public publisher, and support/privacy contact are `TBD` for the planned distribution. |
| Children's privacy and parental consent | not applicable | The project targets professional underwriting and assessment review. No child-directed use or age collection is proposed. |
| Marketing email preferences and unsubscribe | not applicable | No marketing email mechanism is planned. |
| License provenance and notices | action required | Verify model weights, dataset redistribution, software, fonts, icons, and any recording assets before sharing. |
| Access, export, correction, retention, closure and deletion | action required | Document what stays local, whether hosted inference retains data, and how any local question traces are handled. Account-specific controls are outside scope. |
| Installer, store, signing, permissions, auto-start and notification controls | not applicable | Local browser application and repository-based startup. No packaged installer, store listing, or privileged platform integration is proposed. |

Re-run this review before release and when relevant data collection, providers, SDKs, payments, marketing, audience, permissions, regions, or publisher details change. Jurisdiction-dependent publication and provider questions require qualified review when applicable. This AI-assisted review is not legal advice and does not replace review by qualified counsel for the product's jurisdictions and business model.
