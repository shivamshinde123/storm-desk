# Storm Desk implementation plan

1. **15 min · Human + AI planning assistant.** Review scope and acceptance checks, and flag grader-sensitive choices in [the decision log](docs/decision.md#open-questions-for-discussion).
2. **20 min · AI coding agent, human review.** Set up the project, inspect the CSV, define typed contracts, and pilot free inference on 5–10 reports.
3. **45 min · AI coding agent.** Build evidence-bearing extraction, Python normalization, exact quote checks, bounded repair, and checkpoints. Test explicit zero, unknown values, and ambiguous maxima.
4. **25 min · AI coding agent, human review.** Run or resume extraction, validate all 300 IDs in `records.jsonl`, and prepare DuckDB and the original-text search index.
5. **40 min · AI coding agent, human review.** Build the validated planner, exact SQL analytics, filtered text search, and evidence-backed answers with coverage, clarification, and abstention.
6. **40 min · AI coding agent, human usability check.** Build the FastAPI endpoints and single-page dashboard with sources, matching reports, and a local map. Keep reports without coordinates in the table.
7. **35 min · AI coding agent + benchmark and evaluator models.** Run deterministic tests, generate and independently audit benchmark cases with distinct models, and report observed accuracy and abstention precision and recall.
8. **20 min · Human + AI coding agent.** Verify one-command startup, finish the README and actual prompt log, prepare the repository link and JSONL, recheck release readiness, and record the three-minute demo.

- Use the supplied CSV for event facts and assignment rules for normalization. Keep calculation in Python and DuckDB, use permitted free tools, and exclude credentials.
- Prioritize required paths. Use BM25 if vector retrieval is deferred. Hybrid answers and follow-up questions are required. Defer dynamic analytics until the core routes work.
- Target **240 minutes** and stop at **360 minutes**. If unfinished, report actual limitations and three brief next steps.
