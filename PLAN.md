# Plan

Tasks in order. "AI agent" means Claude Code (Opus 5.5) writes the code and GPT-6.2 Sol High and I review it; I approve and merge every change. I read every line of the plan and of the design documents the agent writes, so that it does not stray in a random direction.

| # | Task | Time | Who |
| --- | --- | --- | --- |
| 1 | Write the project specification and design documents | 75 min | Me, with AI help |
| 2 | Split the work into GitHub issues; set up the repository, FastAPI and React | 12 min | AI agent |
| 3 | Load the CSV; define the record with exact quotes for extracted values, empty when the report is silent | 20 min | AI agent |
| 4 | Extract all 300 reports with a model; check each quote word for word; convert hail sizes and knots in code | 40 min | AI agent extracts and validates; I review subset of 300 reports |
| 5 | Save `records.jsonl`; load it into DuckDB and a text search index | 15 min | AI agent |
| 6 | API: the model interprets questions and picks quotes; SQL does counts, totals and maximums; text search for "show me"; each answer lists report ids and quotes, or says it is not in the data | 45 min | AI agent |
| 7 | Web page: question box, answer with sources, table of matching reports, map with no pin where coordinates are missing | 35 min | AI agent; I check if it is easy for a non-technical user and for any obvious UI bugs |
| 8 | Tests and evaluation: a generated test set of questions with expected answers, scored against checked records; later, real questions from underwriters | 70 min | AI agent wrote the evaluation code; I give the list of evaluation metrics to calculate and review the results at the end |
| 9 | One-command start, README, prompt log, 3-minute recording | 25 min | AI agent; I record the video |
