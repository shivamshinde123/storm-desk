# Storm Desk coding-agent prompts

## GitHub issue #1 · Project scaffold

Claude Code Opus 5.5, High effort.

> Implement only Storm Desk GitHub issue #1 (https://github.com/shivamshinde123/storm-desk/issues/1) in the existing shared checkout on chore/scaffold-storm-desk. Read PLAN.md and the relevant docs first. Build the smallest runnable local scaffold: minimal FastAPI entry point and Python dependency definition, and a minimal React + TypeScript + Vite page and manifest. Add a README with working bootstrap commands and clearly state that this is a scaffold. Keep supplied data/storm_reports.csv, data/records.jsonl, generated artifacts and credentials out of Git through .gitignore. Add a lockfile if feasible, using only permitted packages. Keep the existing planning files intact. Do not build ingestion, query behavior, or the dashboard for later issues, do not use external weather information, and do not commit, push, open a PR, or change branches. Verify whatever can be run in your environment. Report files changed and exact verification outcomes. Parent will coordinate GitHub and code review.

GPT-6.2 Sol High reviewed the scaffold, verified the backend import and route, built the frontend, and checked the lockfiles and ignore rules. The assessment export remains a submission deliverable. Its public redistribution is deferred to the submission issue.

## GitHub issue #2 · Source CSV and scored records

Claude Code Opus 5.5, High effort.

> Implement only GitHub issue #2 (https://github.com/shivamshinde123/storm-desk/issues/2) in the shared checkout on feature/2-source-record-contracts. Read PLAN.md and the data extraction, database, coding and decision docs. Add a typed CSV loader for the eight supplied columns with unique IDs, typed dates/times without timezone invention, preserved original narrative whitespace and punctuation, and plot eligibility only for finite in-range coordinate pairs. Add strict Pydantic models for the assessed JSONL row, exact field and enum sets, scalar and damage evidence pairs, numeric types/bounds, and a grounded one-sentence summary of at most 30 words as far as deterministic validation can check. Provide report-aware validation for export ID and exact quote substrings. Do not conflate exact substring checks with contextual claim support. Add focused deterministic tests for both contracts and run a read-only compatibility check on the provided 300-row local CSV. Use synthetic fixtures only in tracked tests. Add direct dependencies and update the lock only as needed. Leave extraction, conversions, artifact generation, API, and UI for later issues. Do not commit, push, open PRs, change branches, send external messages, or create or change anything in Notion or other services. Keep the supplied CSV, generated data, and credentials local. Report the files, exact verification results, and any implementation decisions. Parent will record this prompt, review, commit, and merge.

GPT-6.2 Sol High reviewed the change and tightened date and time format checks and the summary punctuation heuristic. All 112 tests passed on Python 3.12 and 3.14. The loader preserved all 300 source narratives exactly. Quote attribution is deterministic. Support for the extracted value and the summary still needs contextual validation in the extraction pipeline.

## GitHub issue #3 · Evidence extraction and normalization

Claude Code Opus 5.5, High effort.

> Implement GitHub issue #3 (https://github.com/shivamshinde123/storm-desk/issues/3) in the existing shared checkout on feature/3-evidence-extraction. Read PLAN.md, docs/data-extraction-specification.md, PROJECT_SPEC.md sections 5–6, and docs/decision.md. Reuse the source and scored record contracts. Implement the per-report extraction runner, a configurable local Ollama adapter with no external tools, and a versioned source-only prompt specifying one report, raw evidence-bearing candidates, raw measurements and qualifiers, residual spans, and a short grounded summary. Validate the typed model response and report ID, check exact source attribution, and check that raw values/units and applicable context support their fields wherever deterministic checks can establish it. Do not present substring occurrence as proof of semantic support. Normalize wind, hail, casualties, property damage, ratings, and damaged assets deterministically under the assignment rules. Preserve explicit zero, unknown and ambiguous values, provenance, residual wording, and extraction or field status. Use exact Decimal arithmetic for normalization, compare maxima after conversion, and record unresolved policy details in the decision log. Bound repair to the initial attempt plus up to two corrections. Preserve unresolved outcomes honestly and keep local checkpoints compatible with report ID, text hash, model identity, prompt and schema. Ensure interrupted/invalid or stale checkpoints cannot masquerade as valid results. Add focused deterministic tests with synthetic reports and a fake provider covering normalization, evidence, repairs, and checkpoint reuse. Expose a small interface the parent can use to run a real 5–10 report pilot. The later issue #4 owns the full-corpus run, scored export, DuckDB and indexing. Update affected docs and describe the pilot interface. Do not touch external services or Notion, send messages, commit, push, open a PR, or change branches. Keep all supplied data and generated artifacts local. Parent will log the prompt, run the real pilot, review the change, commit, and merge.

During implementation, the parent verified that local Ollama model `qwen2.5:7b` (digest prefix `845dbda0ea48`) produced schema-constrained JSON for a synthetic prompt. The source pilot was planned for eight reports covering wind, hail, casualties, and a property damage estimate.

GPT-6.2 Sol High reviewed the implementation and tightened checkpoint writes, loopback inference, and evidence checks. All 258 tests passed on Python 3.12 and 3.14. The [eight-report pilot](../docs/data-extraction-specification.md#local-extraction-pilot) produced three validated and five partial records. Checkpoint replay matched all 13 targeted field checks. The provisional casualty and hail rules in D-14 and D-17 remain documented for grader confirmation.

## Issue #3 follow-up · Death counts and hail evidence

Claude Code Opus 5.5 High proposed counting one clearly described death and retaining the largest convertible hail size for review unless the narrative shows a larger unconvertible size. The project owner approved the two changes in the coding thread.

> I like your suggestions. Implement them

GPT-6.2 Sol High reviewed the follow-up, kept the new singular-person inference limited to deaths, and tested casualty denials and hail comparison context. All 282 tests passed on Python 3.12 and 3.14. Hand-written candidates against eight supplied narratives reproduced the expected outcomes. The grader's interpretation remains open pending the assignment PDF.
