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
| 2:35 | "Which reports describe damage to mobile homes?" → 2 reports | This is wrong: the text of about ten more describes it. The extraction missed it, and the answer admits that it could not check 298 reports. Next step: extract again with a better model |

## Known limits

- **The records miss facts.** This causes most wrong results. In the evaluation, the records found 59% of the damage
  types that both labelling models found. For 21 of the 300 reports, no event type could be read.
- **Labels come from models.** No person checked the benchmark, so its scores show agreement between models.
- **Words with two meanings.** "Flood reports" is read sometimes as the type Flood only, and sometimes with flash and
  coastal floods. The answer shows the filter that was used.
- **Follow-ups.** A complete new question after another one is sometimes asked back without need.
- **Free models.** OpenRouter allows 50 free requests a day, or 1,000 after buying $10 of credit once. After that the
  app uses paid Claude Haiku, about $0.0005 a question. Set `PAID_MODEL=none` to use only free tools. Ollama has no
  limit and sends nothing out, but is slower.
- **Paid evaluation.** The specification asks for free tools. The records come from a free model, but the benchmark used
  about $3.85 of paid Claude models, because the free requests of the day were used up.
- **Local use only.** There are no accounts, and nothing protects a hosted copy.

## Next steps

1. Extract the 300 reports again with a stronger model, and compare the new records with the same benchmark.
2. If a record has no value, search the report text before leaving the report out.
3. Let a person check a sample of the labels.
