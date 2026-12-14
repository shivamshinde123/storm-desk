# Submission

Public repository: <https://github.com/shivamshinde123/storm-desk>

## What to send

| Item | Where | State |
| --- | --- | --- |
| Repository link | above | ready |
| Start and extraction commands | [README](../README.md#run-locally) | ready. Checked in a fresh clone, and the extraction command gives the same 300 records again |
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

- **Some records are wrong.** In the evaluation, 95% of the event types agree with both labelling models, and the records
  hold 97% of the damage that they found. About one damage entry in twelve is not in the labels. Most wrong event types are
  neighbors such as Flash Flood and Flood.
- **Labels come from models.** No person checked the benchmark, so its scores show agreement between models.
- **Words with two meanings.** "Flood reports" is read sometimes as the type Flood only, and sometimes with flash and
  coastal floods. The answer shows the filter that was used.
- **Follow-ups.** A new question without the word "report" can still be read as a follow-up. The answer shows how it was
  understood, and a button asks it again on its own.
- **Free models.** OpenRouter allows 50 free requests a day, or 1,000 after buying $10 of credit once. After that the
  app uses paid Claude Haiku, about $0.0005 a question. Set `PAID_MODEL=none` to use only free tools. Ollama has no
  limit and sends nothing out, but is slower.
- **Paid records and evaluation.** The specification asks for free tools. The records come from Claude Haiku 5.5, for about $0.55, and
  the benchmark used about $4.70 of paid Claude models. The app can do everything with free models too. With the free model,
  the new prompt found 88% of the damage in 200 reports instead of 94%.
- **Local use only.** There are no accounts, and nothing protects a hosted copy.

## Next steps

1. Let a person check the records on the prepared page, see [the README](../README.md#evaluation).
2. If a record has no value, search the report text before leaving the report out.
