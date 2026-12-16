"""Export, preparation and publication with a scripted provider. All reports are synthetic."""

import csv
import datetime as dt
import json
import shutil
import subprocess
import sys
from decimal import Decimal

import duckdb
import pytest

from backend import store
from backend.ingestion import prepare as module
from backend.ingestion.extract import Run
from backend.ingestion.load import load_reports
from backend.ingestion.prepare import main, prepare, read_export
from backend.llm.openrouter import ProviderError
from backend.schemas.extraction import ExtractionResult
from backend.store import ArtifactError, open_prepared

IDS = [f"T-{n:03}" for n in range(1, 301)]
UNRATED = "T-002"  # two ratings, so the field is ambiguous and the record partial


def narrative(report_id):
    if report_id == UNRATED:
        return f"Storm {report_id}.  EF-1 and EF-2 damage was seen. A tornado hit a barn."
    return f"Storm {report_id}.\nA tornado with winds of 60 knots hit a barn."


class FakeProvider:
    """Answer from the report ID. Fail or reply badly for chosen reports."""

    identity = "fake/model@1"
    embedding_model = ""

    def __init__(self, offline=(), unusable=()):
        self.offline, self.unusable, self.calls = offline, unusable, 0

    def chat(self, messages, schema):
        self.calls += 1
        report_id = messages[1]["content"].split('"')[1]
        if report_id in self.offline:
            raise ProviderError("stopped")
        if report_id in self.unusable:
            return "not json"
        unrated = report_id == UNRATED
        wind = {
            "quote": "winds of 60 knots",
            "raw_value": "60",
            "raw_high": None,
            "raw_unit": "knots",
            "qualifier": None,
            "context": "observed",
        }
        ratings = [
            {"quote": "EF-1 and EF-2 damage", "raw_value": "EF-1"},
            {"quote": "EF-1 and EF-2 damage", "raw_value": "EF-2"},
        ]
        return json.dumps(
            {
                "id": report_id,
                "event_quote": "A tornado",
                "event_type": "Tornado",
                "wind": [] if unrated else [wind],
                "hail": [],
                "deaths": [],
                "injuries": [],
                "property_damage": [],
                "tornado_rating": ratings if unrated else [],
                "damaged": [{"quote": "hit a barn", "category": "farm buildings"}],
                "no_damage_quote": None,
                "remaining_spans": [],
                "summary": "A tornado hit a barn.",
            }
        )


class Work:
    """A 300-report corpus in one directory, and the command run against it."""

    def __init__(self, root):
        self.source = root / "source.csv"
        self.export = root / "records.jsonl"
        self.directory = root / "prepared"
        self.checkpoints = root / "checkpoints"

    def run(self, *options, provider=None):
        def from_env():
            assert provider, "inference must not be used"
            return provider

        paths = {
            "--source": self.source,
            "--export": self.export,
            "--prepared": self.directory,
            "--checkpoints": self.checkpoints,
        }
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(module, "from_env", from_env)
            patch.setattr(module, "for_extraction", from_env)
            return main([*options, *(str(part) for pair in paths.items() for part in pair)])

    def open(self):
        return open_prepared(self.directory, self.source, self.export)

    def prepare(self, results=None):
        prepare(results, source=self.source, export=self.export, directory=self.directory)

    def forget(self, report_id):
        [checkpoint] = self.checkpoints.glob(f"{report_id}.*")
        checkpoint.unlink()


@pytest.fixture(scope="module")
def original(tmp_path_factory):
    """One complete published run. Extraction writes 600 files, so tests copy this."""
    work = Work(tmp_path_factory.mktemp("original"))
    with work.source.open("w", encoding="utf-8", newline="") as file:
        rows = csv.writer(file)
        rows.writerow(["id", "state", "county", "date", "time", "lat", "lon", "text"])
        for i in IDS:
            lat, lon = ("", "") if i == UNRATED else ("40.5", "-90.25")
            rows.writerow([i, "Testland", "Example", "2025-01-02", "03:04", lat, lon, narrative(i)])
    provider = FakeProvider()
    assert work.run(provider=provider) == 0
    assert provider.calls == 600  # each report is read twice
    return work


@pytest.fixture
def work(original, tmp_path):
    """The published set without checkpoints."""
    shutil.copytree(
        original.source.parent,
        tmp_path,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("checkpoints"),
    )
    return Work(tmp_path)


@pytest.fixture
def resumable(original, work):
    """The published set with its checkpoints."""
    shutil.copytree(original.checkpoints, work.checkpoints)
    return work


def table(work):
    with work.open() as prepared:
        return prepared.connection.execute("SELECT * FROM storm_reports ORDER BY id").fetchall()


def files(work):
    return {path.name: path.read_bytes() for path in work.directory.iterdir()}


def test_publishes_300_records_then_rebuilds_them_without_inference(work, capsys):
    assert work.run("--check") == 0
    lines = work.export.read_text("utf-8").splitlines()
    assert [json.loads(line)["id"] for line in lines] == IDS
    assert "extraction_status" not in lines[0]

    summary = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert (summary["published"], summary["reports"]) == (True, 300)
    assert summary["statuses"] == {"validated": 299, "partial": 1}
    assert summary["not_validated"] == [UNRATED]
    assert summary["fields"]["tornado_rating"] == {"not_stated": 299, "ambiguous": 1}

    first, exported = table(work), work.export.read_bytes()
    assert work.run("--from-export") == 0
    assert (table(work), work.export.read_bytes()) == (first, exported)
    assert work.run("--check") == 0
    assert len(files(work)) == 5  # one build, the manifest, the audit and the lock


def test_table_is_typed_and_search_accepts_its_ids(work):
    with work.open() as prepared:
        row = prepared.connection.execute(
            "SELECT date, time, lat, original_text, deaths, wind_speed_mph, damaged,"
            " field_evidence, extraction_model FROM storm_reports WHERE id = 'T-001'"
        ).fetchone()
        assert row[:7] == (
            dt.date(2025, 1, 2),
            dt.time(3, 4),
            40.5,
            narrative("T-001"),
            None,
            Decimal("69"),
            ["farm buildings"],
        )
        evidence = json.loads(row[7])
        assert (evidence["wind_speed_mph"], evidence["deaths"]) == ("winds of 60 knots", None)
        assert evidence["damaged"] == [{"value": "farm buildings", "quote": "hit a barn"}]
        assert row[8] == "fake/model@1"

        eligible = prepared.connection.execute(
            "SELECT id FROM storm_reports WHERE lat IS NULL"
        ).fetchall()
        hits = prepared.index.search("EF2 tornado", [i for (i,) in eligible])
        assert [hit.report_id for hit in hits] == [UNRATED]
        with pytest.raises(Exception, match="read-only"):
            prepared.connection.execute("DELETE FROM storm_reports")


@pytest.mark.parametrize("kind", ["offline", "unusable"])
def test_an_incomplete_run_publishes_nothing_and_resumes(resumable, capsys, kind):
    work = resumable
    work.forget("T-007")
    work.export.unlink()
    shutil.rmtree(work.directory)
    assert work.run(provider=FakeProvider(**{kind: ["T-007"]})) == 1
    summary = json.loads(capsys.readouterr().out.splitlines()[-1])
    status = {"offline": "pending", "unusable": "failed"}[kind]
    assert summary["published"] is False
    assert (summary[status], summary["statuses"][status]) == (["T-007"], 1)
    assert not work.export.exists() and not work.directory.exists()

    again = FakeProvider()
    assert work.run(provider=again) == (0 if kind == "offline" else 1)
    assert again.calls == (2 if kind == "offline" else 0)  # only the pending report


def test_an_incomplete_run_keeps_the_published_set(resumable):
    work = resumable
    before = files(work), work.export.read_bytes()
    work.forget("T-300")
    assert work.run(provider=FakeProvider(offline=["T-300"])) == 1
    assert (files(work), work.export.read_bytes()) == before
    assert work.run("--check") == 0


# --- Export validation


def test_rejects_an_invalid_export(work):
    reports = load_reports(work.source)
    good = work.export.read_bytes()
    lines = good.decode().splitlines()
    assert list(read_export(good, reports)) == IDS

    first = json.loads(lines[0])
    foreign = first | {"event_type": {"value": "Tornado", "quote": "Storm T-003."}}
    for bad, message in (
        (lines[:-1], "no valid record for 1 report.*T-300"),
        ([*lines, lines[0]], "line 301: duplicate id 'T-001'"),
        ([json.dumps(first | {"id": "T-999"}), *lines[1:]], "unknown id 'T-999'"),
        ([json.dumps(foreign), *lines[1:]], "quote not found"),
        ([json.dumps(first | {"status": "validated"}), *lines[1:]], "Extra inputs"),
        ([lines[0].replace('"id"', '"id":"T-001","id"', 1), *lines[1:]], "repeated JSON key"),
        ([lines[0].replace("69.0", "NaN"), *lines[1:]], "finite"),
        ([lines[0], "", *lines[1:]], "line 2"),
        ([lines[0] + lines[1], *lines[2:]], "line 1: Extra data"),
        ([], "no valid record for 300"),
    ):
        with pytest.raises(ValueError, match=message):
            read_export("\n".join(bad).encode(), reports)


def test_an_invalid_export_leaves_the_prepared_files_alone(work, capsys):
    before = files(work)
    work.export.write_bytes(work.export.read_bytes().split(b"\n", 1)[1])
    assert work.run("--from-export") == 1
    assert "T-001" in capsys.readouterr().err
    assert files(work) == before
    with pytest.raises(ArtifactError, match="records.jsonl does not match"):
        work.open()


def test_requires_the_whole_corpus(work, capsys):
    work.source.write_bytes(work.source.read_bytes() + b"T-301,S,C,2025-01-02,03:04,,,Hail.\n")
    assert work.run(provider=FakeProvider()) == 1
    assert "expected 300 reports, got 301" in capsys.readouterr().err


@pytest.mark.parametrize("count", ["0", "-1"])
def test_requires_a_positive_expected_count(work, capsys, count):
    before = files(work)
    work.source.write_bytes(work.source.read_bytes().split(b"\n", 1)[0] + b"\n")  # header only
    work.export.write_bytes(b"")
    for mode in ([], ["--from-export"]):
        assert work.run(*mode, "--expected-reports", count, provider=FakeProvider()) == 1
        assert "must be at least 1" in capsys.readouterr().err
    assert work.run("--check", "--expected-reports", count) == 1
    assert files(work) == before


@pytest.mark.parametrize("status", ["failed", "pending"])
def test_an_unfinished_result_with_a_record_is_not_published(work, monkeypatch, capsys, status):
    before = files(work), work.export.read_bytes()
    audit = work.directory / module.AUDIT
    lines = audit.read_text("utf-8").split("\n")[:-1]
    results = [ExtractionResult.model_validate_json(line) for line in lines]
    results[6] = results[6].model_copy(update={"status": status})
    assert results[6].record
    with pytest.raises(ValueError, match=f"T-007 is {status}"):
        work.prepare(results)

    runs = [Run(r.identity.report_id, 0.0, r, None) for r in results]
    with monkeypatch.context() as patch:
        patch.setattr(module, "run_reports", lambda *args: runs)
        assert work.run(provider=FakeProvider()) == 1
    assert json.loads(capsys.readouterr().out.splitlines()[-1])[status] == ["T-007"]
    assert (files(work), work.export.read_bytes()) == before

    audit.write_text("".join(f"{r.model_dump_json()}\n" for r in results), "utf-8")
    with pytest.raises(ValueError, match=f"T-007 is {status}"):
        work.prepare()


def test_results_for_another_narrative_are_not_published(resumable):
    work = resumable
    work.export.unlink()
    results = [
        run.result
        for run in module.run_reports(
            load_reports(work.source), FakeProvider(), work.checkpoints
        )
    ]
    work.source.write_bytes(work.source.read_bytes().replace(b"Storm T-001.", b"Storm T-001!"))
    with pytest.raises(ValueError, match="changed during extraction"):
        work.prepare(results)
    assert not work.export.exists()


# --- Status and provenance


def test_status_is_unknown_without_a_matching_audit(work):
    lines = work.export.read_text("utf-8").splitlines()
    lines[0] = lines[0].replace("A tornado hit a barn.", "A tornado struck a barn.")
    work.export.write_text("\n".join(lines), "utf-8")
    work.prepare()
    query = "SELECT count(*) FROM storm_reports WHERE extraction_status IS NULL"
    with work.open() as prepared:
        assert prepared.connection.execute(query).fetchone() == (1,)
    (work.directory / module.AUDIT).unlink()
    work.prepare()
    with work.open() as prepared:
        assert prepared.connection.execute(query).fetchone() == (300,)


# --- Publication


@pytest.mark.parametrize("stop_at", ["records.jsonl", store.MANIFEST])
def test_an_interrupted_publication_is_never_served_as_current(resumable, monkeypatch, stop_at):
    work = resumable
    old = table(work)
    work.forget("T-001")
    other = FakeProvider()
    chat = other.chat
    other.chat = lambda *args: chat(*args).replace("A tornado hit a barn.", "A barn was hit.")
    write = module.write_atomic

    def interrupted(path, data):
        if path.name == stop_at:
            raise KeyboardInterrupt
        write(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(module, "write_atomic", interrupted)
        with pytest.raises(KeyboardInterrupt):
            work.run(provider=other)

    if stop_at == store.MANIFEST:  # the new export is out, so the old table is stale
        with pytest.raises(ArtifactError, match="does not match"):
            work.open()
        assert work.run("--check") == 1
    else:
        assert table(work) == old
    idle = FakeProvider()
    assert work.run(provider=idle) == 0
    assert idle.calls == 0
    assert table(work) != old
    assert len(files(work)) == 5  # the abandoned build is gone


@pytest.mark.parametrize("part", ["source", "export", "duckdb", "bm25", "manifest", "code"])
def test_refuses_changed_or_missing_parts(work, monkeypatch, part):
    if part == "code":
        monkeypatch.setattr(store, "BUILD_VERSION", "other")
        with pytest.raises(ArtifactError, match="other code"):
            work.open()
        return
    if part in ("source", "export"):
        path = getattr(work, part)
    else:
        [path] = work.directory.glob(f"*{part}*")
    path.write_bytes(path.read_bytes() + b" x")
    with pytest.raises(ArtifactError, match="--from-export"):
        work.open()
    path.unlink()
    with pytest.raises(ArtifactError, match="--from-export"):
        work.open()


def test_prepares_again_while_a_reader_is_open(work):
    with work.open() as reader:
        assert work.run("--from-export") == 0
        count = reader.connection.execute("SELECT count(*) FROM storm_reports").fetchone()
        assert count == (300,)
    assert len(table(work)) == 300


def edit_manifest(work, **changes):
    path = work.directory / store.MANIFEST
    path.write_text(json.dumps(json.loads(path.read_bytes()) | changes), "utf-8")


@pytest.mark.parametrize("change", ["../{}", "{}/../{}", "./{}", "{}\n", "", "A" * 32, "a" * 31])
def test_refuses_an_unsafe_build_name(work, monkeypatch, change):
    build = json.loads((work.directory / store.MANIFEST).read_bytes())["build"]
    edit_manifest(work, build=change.replace("{}", build))
    monkeypatch.setattr(store, "_files", lambda *args: pytest.fail("used as a path"))
    with pytest.raises(ArtifactError, match="no usable prepared data"):
        work.open()


@pytest.mark.parametrize("kind", ["index", "database", "no table", "other reports"])
def test_unreadable_content_with_matching_hashes_is_refused(work, monkeypatch, kind):
    """The hashes only show that the files are the ones the manifest names."""
    [database] = work.directory.glob("*.duckdb")
    [index] = work.directory.glob("*.bm25.json")
    if kind == "index":
        index.write_bytes(b"[]")
    elif kind == "database":
        database.write_bytes(b"not a database")
    else:
        statement = "DROP TABLE storm_reports"
        if kind == "other reports":
            statement = "UPDATE storm_reports SET id = 'T-999' WHERE id = 'T-001'"
        with duckdb.connect(str(database)) as connection:
            connection.execute(statement)
    edit_manifest(
        work, database_sha256=store.file_hash(database), index_sha256=store.file_hash(index)
    )

    opened, connect = [], duckdb.connect

    def recorded(*args, **options):
        opened.append(connect(*args, **options))
        return opened[-1]

    monkeypatch.setattr(store.duckdb, "connect", recorded)
    with pytest.raises(ArtifactError, match="--from-export"):
        work.open()
    assert len(opened) == (1 if kind in ("no table", "other reports") else 0)
    for connection in opened:
        with pytest.raises(duckdb.ConnectionException, match="closed"):
            connection.execute("SELECT 1")


# --- Concurrent writers


def start(*arguments):
    return subprocess.Popen(
        [sys.executable, *map(str, arguments)],
        cwd=store.ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )


def test_a_held_lock_blocks_writers_but_not_checks_until_its_process_dies(
    work, monkeypatch, capsys
):
    monkeypatch.setattr(module, "LOCK_SECONDS", 0.1)
    hold = (
        "import sys; from pathlib import Path; from backend.ingestion.prepare import write_lock\n"
        "with write_lock(Path(sys.argv[1])): print('held', flush=True); sys.stdin.read()"
    )
    with start("-c", hold, work.directory) as holder:
        try:
            assert holder.stdout.readline() == "held\n"
            manifest = (work.directory / store.MANIFEST).read_bytes()
            assert work.run("--from-export") == 1
            assert "another preparation may be running" in capsys.readouterr().err
            assert (work.directory / store.MANIFEST).read_bytes() == manifest
            assert len(list(work.directory.iterdir())) == 5
            assert work.run("--check") == 0
        finally:
            holder.kill()
    assert work.run("--from-export") == 0


def test_concurrent_preparations_all_publish_a_whole_set(work):
    command = ["-m", module.__name__, "--from-export", "--source", work.source]
    command += ["--export", work.export, "--prepared", work.directory]
    writers = [start(*command) for _ in range(3)]
    output = [json.loads(writer.communicate()[0]) for writer in writers]
    assert [writer.returncode for writer in writers] == [0, 0, 0]
    builds = {summary["manifest"]["build"] for summary in output}
    with work.open() as prepared:
        assert len(builds) == 3 and prepared.manifest.build in builds
    assert len(files(work)) == 5


def test_cleanup_removes_only_files_that_a_build_wrote(work):
    old = "0" * 32
    ours = [f"{old}.duckdb", f"{old}.duckdb.wal", f"{old}.bm25.json"]
    others = ["notes.duckdb", "notes.duckdb.wal", "notes.bm25.json", f"{old}.duckdb.bak"]
    others += [f"copy-{old}.duckdb", f"{old}.json"]
    for name in ours + others:
        (work.directory / name).write_bytes(b"x")
    work.prepare()
    left = files(work).keys()
    assert not left & set(ours)
    assert left >= set(others)


def test_adds_vectors_only_when_an_embedding_model_is_configured(original, work, monkeypatch):
    class Embedder(FakeProvider):
        embedding_model, embedding = "embed", "fake/embed"

        def embed(self, texts):
            return [[float(len(text)), 1.0] for text in texts]

    monkeypatch.setenv("EMBED_MODEL", "embed")
    assert work.run("--from-export", provider=Embedder()) == 0
    with work.open() as prepared:
        assert prepared.manifest.embedding_model == "fake/embed"
        [count] = prepared.connection.execute("SELECT count(*) FROM report_embeddings").fetchone()
        assert count == len(IDS)

    class Unusable(Embedder):
        def embed(self, texts):
            raise ProviderError("not installed")

    assert work.run("--from-export", provider=Unusable()) == 1  # and the published set stays
    with work.open() as prepared:
        assert prepared.manifest.embedding_model == "fake/embed"
    monkeypatch.delenv("EMBED_MODEL")
    assert work.run("--from-export") == 0
    with work.open() as prepared:
        assert prepared.manifest.embedding_model is None
