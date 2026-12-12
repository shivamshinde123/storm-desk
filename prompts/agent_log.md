# Storm Desk coding-agent prompts

## GitHub issue #1 · Project scaffold

Claude Code Opus 5.5, High effort.

> Implement only Storm Desk GitHub issue #1 (https://github.com/shivamshinde123/storm-desk/issues/1) in the existing shared checkout on chore/scaffold-storm-desk. Read PLAN.md and the relevant docs first. Build the smallest runnable local scaffold: minimal FastAPI entry point and Python dependency definition, and a minimal React + TypeScript + Vite page and manifest. Add a README with working bootstrap commands and clearly state that this is a scaffold. Keep supplied data/storm_reports.csv, data/records.jsonl, generated artifacts and credentials out of Git through .gitignore. Add a lockfile if feasible, using only permitted packages. Keep the existing planning files intact. Do not build ingestion, query behavior, or the dashboard for later issues, do not use external weather information, and do not commit, push, open a PR, or change branches. Verify whatever can be run in your environment. Report files changed and exact verification outcomes. Parent will coordinate GitHub and code review.

GPT-6.2 Sol High reviewed the scaffold, verified the backend import and route, built the frontend, and checked the lockfiles and ignore rules. The assessment export remains a submission deliverable. Its public redistribution is deferred to the submission issue.

## GitHub issue #2 · Source CSV and scored records

Claude Code Opus 5.5, High effort.

> Implement only GitHub issue #2 (https://github.com/shivamshinde123/storm-desk/issues/2) in the shared checkout on feature/2-source-record-contracts. Read PLAN.md and the data extraction, database, coding and decision docs. Add a typed CSV loader for the eight supplied columns with unique IDs, typed dates/times without timezone invention, preserved original narrative whitespace and punctuation, and plot eligibility only for finite in-range coordinate pairs. Add strict Pydantic models for the assessed JSONL row, exact field and enum sets, scalar and damage evidence pairs, numeric types/bounds, and a grounded one-sentence summary of at most 30 words as far as deterministic validation can check. Provide report-aware validation for export ID and exact quote substrings. Do not conflate exact substring checks with contextual claim support. Add focused deterministic tests for both contracts and run a read-only compatibility check on the provided 300-row local CSV. Use synthetic fixtures only in tracked tests. Add direct dependencies and update the lock only as needed. Leave extraction, conversions, artifact generation, API, and UI for later issues. Do not commit, push, open PRs, change branches, send external messages, or create or change anything in Notion or other services. Keep the supplied CSV, generated data, and credentials local. Report the files, exact verification results, and any implementation decisions. Parent will record this prompt, review, commit, and merge.

GPT-6.2 Sol High reviewed the change and tightened date and time format checks and the summary punctuation heuristic. All 112 tests passed on Python 3.12 and 3.14. The loader preserved all 300 source narratives exactly. Quote attribution is deterministic. Support for the extracted value and the summary still needs contextual validation in the extraction pipeline.
