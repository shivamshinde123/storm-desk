# Storm Desk

Storm Desk answers questions about 300 storm reports for an insurance underwriter. Ask in plain
English, such as "Which state has the most tornado reports?", and get an answer that cites the reports
it comes from.

The CSV gives each report's state, county, date, time and text. A model reads the text, then reads it a second
time to check itself, and turns it into a record of checked values: event type, wind speed, hail size, tornado
rating, deaths, injuries, damage in dollars and what was damaged. When you ask a question, a model only
works out what you mean and picks quotes. SQL and Python calculate every number, so a count or a maximum
is always exact for the reports it used.

See [docs/](docs/) for the design, [docs/EVALUATION.md](docs/EVALUATION.md) for how well it works, and
[docs/submission.md](docs/submission.md) for the demo script and the known limits.

## Features

- **Questions in plain English.** Counts, totals, averages, percentages, highest and lowest values and lists
  of reports, filtered by any value. Calculations can also be grouped by state, county, month, event type,
  tornado rating or what was damaged.
- **Follow-ups.** "What about Texas?" builds on the earlier question. If a question or a follow-up can mean
  two things, the app can ask which one you meant. When the latest question was sent with the earlier ones and
  was rewritten or asked back, a button asks it again without them.
- **Exact numbers.** The model writes a typed plan, code checks it against the question, and DuckDB runs it.
  "How I read it", between the question and the answer, shows the filters that were used.
- **Sources you can check.** Answers list the reports they used, and quotes where the text matters. Opening
  a source shows the original report with the supporting words marked.
- **Honest gaps.** If the reports do not hold the fact, such as insurance payouts, the app says so instead of
  guessing. It also says how many matching reports did not state the value it needed.
- **Table and map.** The matching reports are shown in a sortable table, and those with usable coordinates on
  a map of countries and US states. Before the first question the table shows all 300. Reports that may
  match but lack a value the question needs are listed separately, so you can check them.
- **Search by words and by meaning.** Text search finds the words used. Search by meaning, if it is turned
  on, also finds reports that say the same thing in other words.
- **An API.** Everything the page does is also available over HTTP, with docs at `/docs`.
- **Evaluation.** 210 test questions, scored against records the project owner checked by hand.

## Models

Every model runs at [OpenRouter](https://openrouter.ai/) and is paid from your credit. Only Claude Haiku
and Sonnet models are accepted for the steps that use Claude; other models are refused.

| Step | Setting in `.env` | Model | Cost |
| --- | --- | --- | --- |
| Extract the 300 reports into records | `EXTRACTION_MODEL`, else `APP_MODEL` | Claude Haiku 5.5 (`anthropic/claude-haiku-5.5`) | about $0.55 for all 300, once |
| Answer questions: rewrite follow-ups, write the plan, pick quotes | `APP_MODEL` | Claude Haiku 5.5, the default when not set | about $0.0005 a question |
| Search by meaning: embed the reports and each question | `EMBED_MODEL` | NVIDIA Nemotron 3.5 Embed 1B (`nvidia/nemotron-3.5-embed-1b`) | about $0.01 for all 300 |
| Evaluation B: label all reports and write the test questions | `BENCHMARK_MODEL` | Claude Sonnet 5.5 (`anthropic/claude-sonnet-5.5`) | with C, about $3.20 for the test set, once |
| Evaluation C: label all reports too, check the questions, and judge the answers | `EVALUATOR_MODEL` | Claude Haiku 4.5 (`anthropic/claude-haiku-4.5`) | about $0.56 for a run of 210 questions, with $0.13 of it for the app's answers |

The evaluation needs three different models so that no model grades its own work. B and C first label every
report without seeing each other's work. Where they disagree, each reads the report again with the other's
answer as a hint. The prompts are in
[prompts/](prompts/). The assignment asks for free tools; the project owner checked with the company that
paid credits are fine, and chose them for speed and quality, so the app has no free or local option.

## Before you start

You need:

- [uv](https://docs.astral.sh/uv/) (Python 3.12 or later)
- Node.js 22.18 or later, with npm (the page's tests run TypeScript directly)
- An OpenRouter account with credit, and an [API key](https://openrouter.ai/settings/keys)
- The supplied `storm_reports.csv`, and `records.jsonl` if you have the extracted records

1. Copy `.env.example` to `.env`, which Git ignores, and put your key in it. Commands shown with
   `--env-file .env` load it; the others need no key.
2. Create `data/` in the repository root and put `storm_reports.csv` in it. Put `records.jsonl` there too if
   you have it; without it, run the extraction first (see [the whole pipeline](#the-whole-pipeline)).

Report text and questions are sent to OpenRouter and the model's provider. Web search is turned off for every
request. Do not use an account that enforces the web plugin with "Prevent overrides", since that setting
wins over the request. You can set a spending limit for the key at OpenRouter.

## Run the app with one command

```sh
uv run --env-file .env python -m backend
```

Open <http://127.0.0.1:8000>. The command installs what is missing, prepares the data if needed, builds the
page and serves the page and the API on one address. The first start takes up to a minute, later ones a few
seconds. It never starts an extraction. If `EMBED_MODEL` is set, preparing the data sends all 300 report texts
to OpenRouter, for about $0.01. Stop it with Ctrl+C.

Without a `.env` file, leave out `--env-file .env`: the reports can be browsed, but questions need the key.

## Run each part on its own

### The API

```sh
uv run --env-file .env uvicorn backend.main:app
```

It serves <http://127.0.0.1:8000>, with its docs at `/docs`. It needs prepared data, see
[Prepare the data](#prepare-the-data).

| Request | Result |
| --- | --- |
| `GET /health` | Whether the data is ready, and whether the model worked when last used |
| `GET /dataset` | Report count, date range, coordinate coverage and extraction status |
| `GET /reports` | One short row for every report |
| `GET /reports/SD-0001` | One report with its original text, values and quotes |
| `POST /ask` with `{"question": "..."}` | The answer and its sources, the matching report IDs of a calculation, or for a text answer the search hits and the reports that supplied evidence, and map points |

To ask a follow-up over HTTP, [send the earlier turns](docs/api-specification.md#post-ask) as `history`.

### The page, for development

Start the API as above, then in another terminal:

```sh
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>. The page reloads when you change it. If PowerShell blocks `npm`, write `npm.cmd`.
`npm run build` writes the page that the one-command start serves.

### Ask from the command line

```sh
uv run --env-file .env python -m backend.workflow.ask "Which state has the most tornado reports?"
```

More questions on the same line are follow-ups: `"Which state has the most tornado reports?" "How many of
those had injuries?"`. It prints the answer, the calculated result, quotes and report IDs as JSON. The
`question` field shows how each one was understood. The command exits with 1 if processing failed, which does
not mean that the reports lack the fact.

### Extract a few reports

```sh
uv run --env-file .env python -m backend.ingestion.extract
uv run --env-file .env python -m backend.ingestion.extract SD-0001 SD-0002
```

The first command runs eight pilot reports, the second the ones you name. Each report prints its status,
attempts, time and field statuses. The records, evidence and raw replies go to `data/generated/extractions/`.
Run the same command again to resume. Each model keeps its own checkpoints, so changing the model starts
again. The command exits with 1 if a report failed or is still pending.

`validated` means that the deterministic checks passed. It does not prove that the model read the report
correctly, so compare a few records with their reports. See the
[pilot results](docs/data-extraction-specification.md#local-extraction-pilot).

### Extract all reports

```sh
uv run --env-file .env python -m backend.ingestion.prepare
```

**This spends your credit**, about $0.55 with Claude Haiku 5.5 (Sonnet costs about 20 times as much). Each
report is read twice, about 700 requests in under an hour. Finished reports are kept, so you can stop it and
run it again. It writes `data/records.jsonl` and the prepared data only when every report has a valid record;
otherwise it lists the failed and pending IDs and exits with 1.

Do not run it again over records that were checked by hand: a second extraction can give different values.

### Prepare the data

With the CSV and `data/records.jsonl` in place, no extraction is needed:

```sh
uv run --env-file .env python -m backend.ingestion.prepare --from-export
uv run python -m backend.ingestion.prepare --check
```

The first command validates the records and builds the DuckDB database and search index in
`data/generated/prepared/`. The second only checks what is there. Run `--from-export` again after changing the
CSV, the records, `backend/store.py` or `backend/retrieval/lexical.py`; older data is refused until then.

Search by meaning is on when `EMBED_MODEL` is set (it is in `.env.example`). After setting or changing it, run
`--from-export` again, which costs about $0.01. If prepared data already exists, the app works until then, or
when embedding a question fails, by picking reports by words alone, and says so where that can change the
answer. If embedding fails while the data is prepared for the first time, the start stops: remove
`EMBED_MODEL` from `.env` and start again to prepare the data for word search only. On four reworded test
queries, word search found 12 of 37 relevant reports and the combined search found 23.

### Evaluation

The data must be prepared first, see [Prepare the data](#prepare-the-data). Set `BENCHMARK_MODEL` and
`EVALUATOR_MODEL` in `.env` (see [Models](#models)), then say how much each command may spend:

```sh
uv run --env-file .env python -m evaluation.benchmark --credits 4
uv run --env-file .env python -m evaluation.evaluate --run mine --credits 0.75
```

The first command labels all reports with two models, writes the test questions and freezes them, for about
$3.20. With `--new-questions` it keeps the labels, sets the frozen questions aside in
`data/evaluation/set-<hash>/` and writes new ones until enough pass or its attempts run out, so a category can
end with fewer. The second asks the app every question and scores it, for
about $0.56 in all, $0.13 of it for the app's answers; a run that reuses its replies costs less. The report goes to
`data/evaluation/runs/<name>-<hash>/report.md`.

Both commands refuse to start without `--credits` above 0. Requests already running finish, so the limit can
be passed by a few cents. A stopped run continues where it left off.

Results of the final run, 210 questions scored against the hand-checked records:

| Measure | Result |
| --- | --- |
| Right kind of answer | 97.1% (204 of 210) |
| Right calculation results | 98.3% (118 of 120) |
| Right filters, precision and recall | 96.2% and 100% |
| Unanswerable questions declined | 97.5% (78 of 80) |
| Answerable questions declined | 1.0% (1 of 98) |
| Asked back when the question was unclear | 82.1% (23 of 28) |
| Quoted passages true to their report | 99.6% (246 of 247) |
| Median and 95th-percentile answer time | 1.6 s and 4.0 s |

The two wrong results came from reading the question, not from a calculation. Text answers are the weak part:
the judge found 13 of 30 complete. Read the [full results and their limits](docs/EVALUATION.md).

### Tests

```sh
uv run pytest
npm --prefix frontend install
npm --prefix frontend test
npm --prefix frontend run build
```

The tests use synthetic rows and make no paid requests.

## The whole pipeline

From the supplied CSV to a scored app, in order:

1. Put `storm_reports.csv` in `data/` and set up `.env`, see [Before you start](#before-you-start).
2. Extract all reports: `uv run --env-file .env python -m backend.ingestion.prepare`. This also prepares the
   data. Skip it if you have the supplied, hand-checked `data/records.jsonl`, and run `prepare --from-export`
   instead: a new extraction would replace the checked records, and its values can differ.
3. Start the app: `uv run --env-file .env python -m backend`, and open <http://127.0.0.1:8000>.
4. Optional: build a test set with `evaluation.benchmark`, then score the app with `evaluation.evaluate`. The
   questions of the published 210-question run are not distributed, so a new run writes and scores its own.

## Data and privacy

Everything under `data/` is ignored by Git: the CSV, `records.jsonl`, the prepared data and the evaluation
files, since they quote the supplied reports. Keep the key in the untracked `.env` file. There are no
accounts, so run the app only on your own computer.

## Future scope

Storm Desk is built to run locally for one person. A version that a team relies on would also need:

- **PII handling and other output guardrails:** check answers for personal data and other content that must not
  be shown before they are returned.
- **A way to flag wrong answers:** let a user mark an answer as wrong, and keep it with its question, plan and
  sources for review.
- **Feedback loop:** thumbs up or down from people, used to find weak question types and to grow the test set.
- **Reindex and backup plan for DuckDB and the vectors:** rebuild the search data on a schedule or after a
  change, and keep backups to restore from.
- **Budget caps:** a total spending limit for the app. Today each request has a price cap, and only the
  evaluation has an overall limit.
- **Rate limiting and cost control:** limit questions per user and time, and report the cost per user and day.
- **Monitoring and logs:** of ingestion, extraction, chunking, search, answers, failures and their cost.
- **Data governance:** a retention policy for the underlying reports, saying how long to keep them and when to
  delete them.
- **Session data saving:** keep conversations between visits. Today the page holds them, and the server keeps
  nothing.
- **Incident response plan:** if data leaks through an answer, who is notified, and how the index and records
  are corrected.
- **Periodic review of document permissions:** check who may see which reports when their permissions change.
- **Accessibility:** follow the WCAG guidelines, even for an internal app.
- **Very thorough testing and evaluation:** questions written and checked by people, more follow-ups and text
  questions, and an evaluation run on every change.
