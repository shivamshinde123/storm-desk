# Storm Desk

Source-grounded storm report search and deterministic analytics.

**Status: extraction, prepared local data, question answering, the HTTP API, the web page and the evaluation.**
Reports can be extracted with a hosted or local model, exported, and loaded into DuckDB and a search
index. Questions, including follow-ups, are answered over that data. All 300 reports have been extracted with Claude Haiku 5.5.
See [PLAN.md](PLAN.md) for the plan, [docs/](docs/) for the design, and
[docs/submission.md](docs/submission.md) for the demo and the known limits.

## Prerequisites

- [uv](https://docs.astral.sh/uv/) (Python 3.12 or later)
- Node.js 22.12 or later, with npm
- A model for extraction and questions, either a free one on [OpenRouter](https://openrouter.ai/)
  or a local one in [Ollama](https://ollama.com/)

## Choose a model

Copy `.env.example` to `.env`, which Git ignores, and fill in one of the two options. The
commands below read it with `uv run --env-file .env`.

| | OpenRouter free model | Local Ollama (default) |
| --- | --- | --- |
| Setup | An [API key](https://openrouter.ai/settings/keys) | `ollama pull qwen2.5:7b`, and Ollama running |
| One report, on a 16 GB laptop | About 4 seconds | About a minute or more |
| One question | 3 to 14 seconds, or 1 to 6 with Claude Haiku | 15 to 130 seconds |
| Report text and questions | Sent to OpenRouter and the model's provider, which may keep them or train on them | Stay on this machine |
| Limits | 20 requests a minute, and 50 a day, or 1,000 a day after buying $10 of credit once | None |

`APP_MODEL` must be a free OpenRouter model, with an ID ending in `:free` and support for structured
outputs. Free models need the free-model training option in your
[privacy settings](https://openrouter.ai/settings/privacy). Free requests set a maximum price of zero.

**When the free limit is reached, questions switch to paid Claude Haiku 5.5 by themselves.** This
spends the credit of your OpenRouter account, and the page does not show it. A test question cost
about $0.0005, and the server log or the command line shows the cost of each one. Set `PAID_MODEL=none` in `.env` to
never pay, or name another Claude Haiku or Sonnet model. Other models are refused. You can also set
a spending limit for the key at OpenRouter. Extracting reports uses credits only if
you set `EXTRACTION_MODEL`, see [below](#export-all-reports-and-prepare-the-app-data).

Web search is turned off for every request, which costs extra if an account enables it by default.
Do not use an account that enforces the web plugin with "Prevent overrides", since that setting wins
over the request.
Models that Ollama runs in the cloud are refused.

## Run locally

Put the supplied `storm_reports.csv` and `records.jsonl` into `data/`. Then run one command from the repository root:

```sh
uv run --env-file .env python -m backend
```

Open <http://127.0.0.1:8000>. The command installs what is missing, prepares the data if needed and builds the
page. The first start takes up to a minute, and later ones a few seconds. It never starts an extraction. If
`EMBED_MODEL` names an OpenRouter model, preparing the data sends all report texts there. Without a `.env` file,
leave out `--env-file .env`: the reports can be read, but questions need a model.

To use only free tools, set `PAID_MODEL=none` in `.env`, or use Ollama.

- Ask a question, or pick one of the examples. Then ask follow-ups, such as "What about Texas?".
- The table and map show every report that matches the latest question. Before the first
  question they show all 300.
- A source, a report ID, a table row and a pin all open the same report, with the words that
  support the answer marked in its original text.
- The map shows countries and US states, and the whole Earth when zoomed out. The outlines are
  installed with the page, so nothing is loaded from a map service.

### The API, and work on the page

The same address serves the API, with its docs at `/docs`:

| Request | Result |
| --- | --- |
| `GET /health` | Whether the data is ready, and whether the model worked when last used |
| `GET /dataset` | Report count, date range, coordinate coverage and extraction status |
| `GET /reports` | One short row for every report |
| `GET /reports/SD-0001` | One report with its original text, values and quotes |
| `POST /ask` with `{"question": "..."}` | The answer, its sources, every matching report ID and map points |

To change the page, run the API in one terminal:

```sh
uv run --env-file .env uvicorn backend.main:app
```

Run a development server in another, and open <http://localhost:5173>. If PowerShell blocks `npm`, write `npm.cmd`:

```sh
cd frontend
npm install
npm run dev
```

## Extract a few reports

Run the eight default pilot reports or name your own:

```sh
uv run --env-file .env python -m backend.ingestion.extract
uv run --env-file .env python -m backend.ingestion.extract SD-0001 SD-0002
```

Each report prints one line with its status, attempts, time and field statuses. The records, evidence and raw model
replies are in `data/generated/extractions/`. Run the same command again to resume. The
command exits with 1 if a report failed or is still pending. Each model keeps its own
checkpoints, so changing the model starts again.

`validated` means that the deterministic checks passed. It does not prove that the model
read the report correctly, so compare the pilot records with their narratives.
See the [pilot results](docs/data-extraction-specification.md#local-extraction-pilot)
for observed coverage and timing.

## Export all reports and prepare the app data

```sh
uv run --env-file .env python -m backend.ingestion.prepare
```

This extracts all 300 reports with `APP_MODEL`. Each report is read twice, which takes about 700
requests: under an hour with OpenRouter, many hours with Ollama on a CPU, and two weeks
within the free limit of 50 a day without credit.

The records of this project come from a better model. To use it, set this in `.env`:

```sh
EXTRACTION_MODEL=anthropic/claude-haiku-5.5
```

**This spends your OpenRouter credit**, about $0.55 for all reports, without a limit in the app. The last lines show the
cost. Only Claude Haiku and Sonnet models are accepted, or a free model. Sonnet costs about 20 times as much.

The command reuses finished
checkpoints, so stop it at any time and run it again. It publishes `data/records.jsonl` and
`data/generated/prepared/` only when every report has a valid record. Otherwise it lists the
failed and pending IDs and exits with 1. The last line also counts partial records and
unresolved fields.

If you already have the CSV and `data/records.jsonl`, no extraction is needed:

```sh
uv run python -m backend.ingestion.prepare --from-export
uv run python -m backend.ingestion.prepare --check
```

The first command validates the export and rebuilds the data. The second only checks what is
published. Run `--from-export` again after changing the CSV, the export, `backend/store.py` or
`backend/retrieval/lexical.py`. Older data is refused until then.

### Search by meaning (optional)

Text search matches words. Set `EMBED_MODEL` in `.env` to also find reports that say the same
thing in other words, then rebuild the data. 300 reports take about 5
seconds with OpenRouter and a minute with Ollama.

```sh
uv run --env-file .env python -m backend.ingestion.prepare --from-export
```

- OpenRouter: `nvidia/nemotron-3.5-embed-1b:free`
- Ollama: `nomic-embed-text`, after `ollama pull nomic-embed-text`

Questions need the same `EMBED_MODEL`. Without it, or if it fails, the app picks reports by
words alone and says so in the answer, unless it read every eligible report anyway. On four reworded test queries, word search found 12 of 37
relevant reports and the combined search found 23.

## Ask a question

With prepared data:

```sh
uv run --env-file .env python -m backend.workflow.ask "Which state has the most tornado reports?"
```

More questions on the same line can be follow-ups: `"Which state has the most tornado reports?"
"How many of those had injuries?"`. The `question` field shows how each one was understood. Over HTTP,
[send the earlier turns](docs/api-specification.md#post-ask) as `history`.

It prints the answer, the calculated result, quotes and report IDs as JSON. The model only
interprets the question and quotes report text. SQL and Python calculate every number. The
command exits with 1 if processing failed, which does not mean that the
reports lack the fact.

## Evaluation

Two other models label all reports and write questions, code calculates the expected answers, and the app is
scored on them. Read the [results and their limits](docs/EVALUATION.md). To run it again, set two different
models in `.env` and say how much it may cost:

```sh
# BENCHMARK_MODEL=anthropic/claude-sonnet-5.5 and EVALUATOR_MODEL=anthropic/claude-haiku-4.5
uv run --env-file .env python -m evaluation.benchmark --credits 4
uv run --env-file .env python -m evaluation.evaluate --run mine --credits 0.75
```

The first command makes and freezes the test set, which cost about $3.20. The second one cost about $0.50 for the
first run or after new records, and less than $0.10 for later ones. Requests that already run
finish, so the limit can be passed by a few cents. Without `--credits` nothing is paid, and only models that end
in `:free` work. Everything stays in `data/evaluation/`, and a stopped run continues.

To check records yourself, run `uv run python -m evaluation.hand_check`. It writes
`data/evaluation/hand-check.html`, a page that shows each report next to its record. It keeps your marks in the
browser, and saves and loads them as a CSV file.

## Check the setup

```sh
uv run pytest
uv run python -c "import backend.main"
npm --prefix frontend test
npm --prefix frontend run build
```

## Data

Place the supplied assessment CSV at `data/storm_reports.csv`, creating `data/`
if needed. The extraction command reads it. The tests use synthetic rows.
Everything under `data/` is ignored by Git, including the CSV,
`records.jsonl` and generated artifacts. Keep
credentials in an untracked `.env` file.
