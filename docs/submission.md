# Submission

Public repository: <https://github.com/shivamshinde123/storm-desk>

## What to send

| Item | Where | State |
| --- | --- | --- |
| Repository link | above | ready |
| Start and extraction commands | [README](../README.md#the-whole-pipeline) | ready. Checked in a fresh clone. A new extraction rebuilds all 300 records but can differ from the checked ones, so use the supplied `records.jsonl` to reproduce the scored run, and to repeat the 210-question evaluation, put its four frozen test files (not in the repository) in `data/evaluation/` and run only `evaluation.evaluate` |
| Scored records, 300 lines | `data/records.jsonl` on the project owner's computer | ready. Send it as a file, because it is not in the repository: it quotes the supplied reports |
| Prompts given to the coding agents | [agent_log.md](../prompts/agent_log.md) | ready |
| Evaluation | [EVALUATION.md](EVALUATION.md) | ready |
| Three-minute recording | script below | to be recorded by the project owner |

Never push with `--mirror` and never push `refs/t3/*`. The coding tool keeps local snapshots there, and one of them
holds the supplied CSV. No branch contains it, and GitHub does not have it.

## Recording

Start the app before recording. The answers below were seen on 2026-12-13. Ask each question once more on the day, because
a model can word an answer differently.

| Time | Show | Say |
| --- | --- | --- |
| 0:00 | The start page, then scroll down to the map and the table with all 300 reports | The app answers only from these 300 supplied reports |
| 0:20 | "What is the highest wind speed reported in Nebraska?" → 120 mph, SD-0263 | Code calculates the number, not the model. One of the nine Nebraska reports has no wind speed, and the answer says so |
| 0:55 | "Which state has the most tornado reports, and what damage do they describe?" → Illinois, 6, with quotes | One question can need a calculation and reading. The table and map show the same reports |
| 1:30 | Open a source of that answer | The quote is marked in the original text |
| 2:05 | "How much did insurers pay for the damage?" → not in the reports | It declines instead of guessing |
| 2:35 | "Which state has the most flood reports?" | The word is open: flash floods and coastal floods are separate types, and the app may count them or not. The answer shows the filter that it used, so you can ask again more exactly |

## Known limits

- **Records were checked once.** The project owner checked all 300 records by hand and marked 27 of 2,738 values
  wrong (99.0% right). After the text was read again, 14 fields were corrected; the other marks matched the text or a
  rule. A second check by another person was not done.
- **Some labels come from models.** The expected status of a test question and the relevant reports of text questions
  still come from two Claude models, not from a person. See [EVALUATION.md](EVALUATION.md).
- **Words with two meanings.** "Flood reports" is read sometimes as the type Flood only, and sometimes with flash and
  coastal floods. The answer shows the filter that was used.
- **Follow-ups.** A new question without the word "report" can still be read as a follow-up. The answer shows how it was
  understood, and a button asks it again on its own.
- **Paid credits instead of free tools.** The specification asks for free tools. The project owner checked with the
  company that paid credits are fine, so every question uses paid Claude Haiku 5.5 at OpenRouter, about $0.0005 each,
  and the app has no free or local option any more. The records come from Claude Haiku 5.5, for about $0.55, and
  the benchmark used about $4.70 of paid Claude models. With the earlier free model, the new prompt found 88% of the
  damage in 200 reports instead of 94%.
- **Local use only.** There are no accounts, and nothing protects a hosted copy.

## Next steps

1. Ask back on more unclear follow-ups; five were answered with a guess in the evaluation.
2. If a record has no value, search the report text before leaving the report out.
