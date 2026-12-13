"""The one-command start, without npm, a model or an open port."""

import socket
import subprocess
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import __main__ as start
from backend import store


def test_names_a_missing_file_and_never_extracts(tmp_path, monkeypatch, capsys):
    def stale():
        raise store.ArtifactError("stale")

    monkeypatch.setattr(store, "open_prepared", stale)
    monkeypatch.setattr(store, "SOURCE", tmp_path / "storm_reports.csv")
    monkeypatch.setattr(store, "EXPORT", tmp_path / "records.jsonl")
    calls = []
    monkeypatch.setattr(start.prepare, "main", lambda options: calls.append(options) or 0)
    assert not start.prepare_data()
    assert "storm_reports.csv is missing" in capsys.readouterr().err and not calls
    store.SOURCE.touch(), store.EXPORT.touch()
    assert start.prepare_data() and calls == [["--from-export"]]


def test_stops_if_the_page_cannot_be_built(monkeypatch, capsys):
    monkeypatch.setattr(start.shutil, "which", lambda name: "npm")
    ran = []

    def run(command, **options):
        ran.append(command[1])  # the install works and the build fails
        return SimpleNamespace(returncode=len(ran) - 1, stdout=b"why", stderr=b"")

    monkeypatch.setattr(subprocess, "run", run)
    assert not start.build_page()
    assert ran == ["install", "run"] and "npm run build failed" in capsys.readouterr().err


def test_the_page_changes_no_other_path(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "page.js").write_text("js")
    (tmp_path / "index.html").write_text("page")
    api = FastAPI()
    api.get("/reports")(lambda: [])
    api.post("/ask")(lambda: {})
    start.add_page(api, tmp_path)
    client = TestClient(api, follow_redirects=False)
    assert client.get("/").text == "page" and client.get("/assets/page.js").text == "js"
    assert client.get("/reports/").status_code == 307
    assert client.get("/ask").status_code == 405
    assert client.post("/unknown").status_code == 404


def test_a_busy_port_stops_before_the_build(monkeypatch, capsys):
    with socket.create_server(("127.0.0.1", 0)) as other:
        monkeypatch.setattr(start, "PORT", other.getsockname()[1])
        monkeypatch.setattr(start, "prepare_data", lambda: 1 / 0)  # must not be reached
        assert start.main() == 1
    assert "is not free" in capsys.readouterr().err
