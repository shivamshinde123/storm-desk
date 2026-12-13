"""Start Storm Desk with one command:  uv run --env-file .env python -m backend

It prepares the data from the export if needed, builds the page, and serves both on one address.
"""

import os
import shutil
import subprocess
import sys
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

import uvicorn
from fastapi.staticfiles import StaticFiles

from backend import store
from backend.ingestion import prepare
from backend.main import app

FRONTEND = Path(__file__).parents[1] / "frontend"
PORT = 8000


def prepare_data() -> bool:
    """Rebuild missing or stale data. Extraction takes long and needs a model, so never start it."""
    try:
        with store.open_prepared():
            return True
    except store.ArtifactError:
        pass
    for path in (store.SOURCE, store.EXPORT):
        if not path.exists():
            print(f"error: {path} is missing. The README says how to get it.", file=sys.stderr)
            return False
    print("Preparing the data ...", flush=True)
    with redirect_stdout(StringIO()):  # a long summary, while errors go to stderr
        if prepare.main(["--from-export"]) == 0:
            return True
    if os.environ.get("EMBED_MODEL", "").strip():
        hint = "To start without the search by meaning, remove EMBED_MODEL from .env."
        print(hint, file=sys.stderr)
    return False


def build_page() -> bool:
    """Build the page on every start, which takes seconds and never shows an old version."""
    npm = shutil.which("npm")  # a .cmd file on Windows, which needs its full path
    if not npm:
        print("error: npm is missing. Install Node.js 22.12 or later.", file=sys.stderr)
        return False
    print("Building the page ...", flush=True)
    for command in (["install", "--no-audit", "--no-fund"], ["run", "build"]):
        done = subprocess.run([npm, *command], cwd=FRONTEND, capture_output=True)
        if done.returncode:
            print((done.stdout + done.stderr).decode(errors="replace"), file=sys.stderr)
            print(f"error: npm {' '.join(command)} failed", file=sys.stderr)
            return False
    return True


def main() -> int:
    if not prepare_data() or not build_page():
        return 1
    # Last, so that every path of the API comes first.
    app.mount("/", StaticFiles(directory=FRONTEND / "dist", html=True))
    print(f"Storm Desk: http://127.0.0.1:{PORT}  (Ctrl+C to stop)", flush=True)
    uvicorn.run(app, port=PORT, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
