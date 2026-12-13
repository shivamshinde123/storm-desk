# Storm Desk

Source-grounded storm report search and deterministic analytics.

**Status: extraction, prepared local data and question answering from the command line.**
Reports can be extracted with a local model, exported, and loaded into DuckDB and a search
index. Questions are answered over that data. The full 300-report run has not been completed.
The backend still returns a placeholder response and the frontend is a static page. The
question API, the dashboard and one-command startup are not implemented yet. See
[PLAN.md](PLAN.md) and [docs/](docs/) for the planned design.

## Prerequisites

- [uv](https://docs.astral.sh/uv/) (Python 3.12 or later)
- Node.js 22.12 or later, with npm
- [Ollama](https://ollama.com/) with a local model, for extraction and questions

No API keys are needed.

## Run locally

From the repository root, start the backend:

```sh
uv sync --locked
uv run uvicorn backend.main:app --reload
```

It serves <http://127.0.0.1:8000>, with API docs at `/docs`.

In a second terminal, start the frontend:

```sh
cd frontend
npm ci
npm run dev
```

It serves <http://localhost:5173>. The two are not connected yet.

## Extract a few reports

Install a model once, then run the eight default pilot reports or name your own:

```sh
ollama pull qwen2.5:7b
APP_MODEL=qwen2.5:7b uv run python -m backend.ingestion.extract
APP_MODEL=qwen2.5:7b uv run python -m backend.ingestion.extract SD-0001 SD-0002
```

Keep Ollama running locally before invoking the extraction command. In PowerShell,
run `$env:APP_MODEL = "qwen2.5:7b"` before invoking `uv run`. Each report prints one line
with its status, attempts, time and field statuses. The records, evidence and raw model
replies are in `data/generated/extractions/`. Run the same command again to resume. The
command exits with 1 if a report failed or is still pending. Models that Ollama runs in
the cloud are refused, so narratives stay on this machine.

`validated` means that the deterministic checks passed. It does not prove that the model
read the report correctly, so compare the pilot records with their narratives.
See the [pilot results](docs/data-extraction-specification.md#local-extraction-pilot)
for observed coverage and timing.

## Export all reports and prepare the app data

```sh
APP_MODEL=qwen2.5:7b uv run python -m backend.ingestion.prepare
```

This extracts all 300 reports, which can take many hours on a CPU. It reuses finished
checkpoints, so stop it at any time and run it again. It publishes `data/records.jsonl` and
`data/generated/prepared/` only when every report has a valid record. Otherwise it lists the
failed and pending IDs and exits with 1. The last line also counts partial records and
unresolved fields.

If you already have the CSV and `data/records.jsonl`, no model is needed:

```sh
uv run python -m backend.ingestion.prepare --from-export
uv run python -m backend.ingestion.prepare --check
```

The first command validates the export and rebuilds the data. The second only checks what is
published. Run `--from-export` again after changing the CSV, the export, `backend/store.py` or
`backend/retrieval/lexical.py`. Older data is refused until then.

## Ask a question

With prepared data and Ollama running:

```sh
APP_MODEL=qwen2.5:7b uv run python -m backend.workflow.ask "Which state has the most tornado reports?"
```

It prints the answer, the calculated result, quotes and report IDs as JSON. The model only
interprets the question and quotes report text. SQL and Python calculate every number. Answers
are slow on a CPU. The command exits with 1 if processing failed, which does not mean that the
reports lack the fact.

## Check the setup

```sh
uv run pytest
uv run python -c "import backend.main"
npm --prefix frontend run build
```

## Data

Place the supplied assessment CSV at `data/storm_reports.csv`, creating `data/`
if needed. The extraction command reads it. The tests use synthetic rows.
Everything under `data/` is ignored by Git, including the CSV,
`records.jsonl` and generated artifacts. Keep
credentials in an untracked `.env` file.
