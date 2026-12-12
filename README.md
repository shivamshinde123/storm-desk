# Storm Desk

Source-grounded storm report search and deterministic analytics.

**Status: scaffold and data contracts.** The source CSV loader and the
`records.jsonl` validation models exist. The backend still returns a placeholder
response and the frontend is a static page. Extraction, question answering, the
dashboard and one-command startup are not implemented yet. See [PLAN.md](PLAN.md) and
[docs/](docs/) for the planned design.

## Prerequisites

- [uv](https://docs.astral.sh/uv/) (Python 3.12 or later)
- Node.js 22.12 or later, with npm

No API keys or models are needed for the scaffold.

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

## Check the setup

```sh
uv run pytest
uv run python -c "import backend.main"
npm --prefix frontend run build
```

## Data

Place the supplied assessment CSV at `data/storm_reports.csv`, creating `data/`
if needed. The running app does not read it yet, and the tests use synthetic
rows. Everything under `data/` is ignored by
Git, including the CSV, the future `records.jsonl` and generated artifacts. Keep
credentials in an untracked `.env` file.
