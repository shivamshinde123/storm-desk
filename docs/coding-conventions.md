# Storm Desk coding conventions

Planning status: proposed implementation conventions. Source: [Project specification, §§5, 9 and 13–16](PROJECT_SPEC.md#13-technology-stack-and-repository-structure). Prefer explicit typed boundaries and small modules that fit the timebox. Follow the [component map](component-map.md) and update [flow](flow.md) when an actual call path changes.

## Names and types

- Use snake_case for Python files, functions, locals, SQL columns and JSON keys. Use PascalCase for Python model or class names and React components. Use descriptive camelCase for TypeScript locals and props.
- Preserve source and export field names exactly in the scored contract. Keep `id`, `report_id`, and `trace_id` tied to their respective source record, API association and request roles.
- Use typed Pydantic contracts at extraction, query plan, and HTTP boundaries. Treat a value, its evidence, and its extraction status as distinct concepts. Avoid conversion to string until the display boundary unless parsing raw source output.
- Give fields explicit units, such as `wind_speed_mph`, `hail_size_in`, and `property_damage_usd`. Use exact intermediate arithmetic for assignment conversions and apply validated display formatting at the end.

## Responsibility and validation

- Keep original source text immutable. Quote validation uses the exact original string. Search preprocessing and prompt formatting must not change recorded evidence. Check meaning and report attribution as well as substring match.
- Keep model inference behind the model adapter. Prompt it for structured candidates, interpretation or claims. Perform normalization, ranking, counts and other arithmetic in deterministic code. Reuse validators and metric definitions across routes so SQL and output agree.
- Compile SQL from validated route/operation/field identifiers and bind values as parameters. Run runtime analytics on a read-only prepared connection. Keep ad hoc model-generated SQL outside the baseline.
- Map both unknown and failed values to explicit range and evidence rules. Preserve internal failure status and user-facing limitations so a null cannot be interpreted as zero or evidence of absence. Handle zero matches, all-null metrics, mixed coverage, and ties explicitly.
- Assemble coverage, contributors, and evidence before rendering a response. Keep report IDs stable through filtering, deduplication, map selection and quote presentation.
- Keep configuration and model identifiers outside request handlers. Use optional feature paths only when configured and tested. Expose a clear limitation for a disabled capability instead of simulating it.

## Failures, logging and testing

Surface typed boundary failures. Distinguish repairable model output, unsupported intent, missing source facts, stale artifacts and operational errors. Preserve a request trace ID in responses and safe diagnostics. The planned trace records route, relevant validation state, metrics or timings and version metadata as appropriate. Redact credentials and avoid unnecessary question or narrative logging. Checkpoint accepted extraction work by compatible source/model/prompt/schema identity and audit unresolved failures.

Use Pytest and fixed deterministic cases for conversions, supported units, unsupported candidates, evidence mismatch, explicit zero, allowed filters, date boundaries, ties, cohort and contributor checks, and response validation. Use small representative end-to-end queries to check source navigation and coordinate behavior. Free or local inference remains separately configurable so deterministic tests can run without paid keys. Use actual observed results and report incomplete independent evaluation honestly.

## Review and change workflow

When a Git repository is available, create a descriptive branch before material changes, verify the work, then commit, push and open a pull request into the default branch with the summary and verification evidence. Merge only when authorized. Keep commits focused and retain actual agent prompts and material review decisions for the assessment. Keep implementation code, output artifacts, and documentation aligned with the accepted decisions and the [product requirements](product-requirements-document.md#requirements-and-acceptance).

Track each planned change in a GitHub issue and link the implementation pull request to that issue. Use Claude Code Opus 5.5 at High effort for implementation and GPT-6.2 Sol at High effort for review. Use multiple commits when the change has distinct, reviewable steps. Record the actual implementation prompts in [`prompts/agent_log.md`](../prompts/agent_log.md).
