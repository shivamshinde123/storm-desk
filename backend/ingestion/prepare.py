"""Export the scored records and prepare the local data that the app reads.

Extract or resume, then export and prepare:  uv run python -m backend.ingestion.prepare
Prepare from an existing export,            ... prepare --from-export
Check what is published, changing nothing:   ... prepare --check
"""

import argparse
import json
import os
import sqlite3
import sys
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

import duckdb
from pydantic import BaseModel, ValidationError

from backend import store
from backend.ingestion.extract import CHECKPOINTS, Provider, describe, run_reports, write_atomic
from backend.ingestion.load import load_reports
from backend.llm.openrouter import ProviderError
from backend.llm.provider import for_extraction, from_env
from backend.schemas.extraction import ExtractionResult
from backend.schemas.storm import SourceReport, StormRecord, validate_against_source

CORPUS_SIZE = 300  # reports in the assessment CSV
AUDIT = "extraction_audit.jsonl"
LOCK = "prepare.lock"
LOCK_SECONDS = 60.0  # how long to wait for another preparation, which takes seconds
MAX_SHOWN = 10  # problems listed in one error


@contextmanager
def write_lock(directory: Path) -> Iterator[None]:
    """Let one process at a time write to the directory. Raise TimeoutError if it stays busy.

    This is SQLite's own file lock on an empty database: the same code on every platform, and
    the OS releases it when a process dies. The file stays, since deleting it could let two
    writers lock different files.
    """
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / LOCK
    with closing(sqlite3.connect(path, timeout=LOCK_SECONDS, isolation_level=None)) as lock:
        try:
            lock.execute("PRAGMA journal_mode = OFF")  # nothing is stored, so leave no journal
            lock.execute("BEGIN EXCLUSIVE")
        except sqlite3.Error as error:
            raise TimeoutError(
                f"cannot lock {path}; another preparation may be running: {error}"
            ) from error
        yield


def load_corpus(source: Path, expected: int) -> list[SourceReport]:
    if expected < 1:
        raise ValueError(f"the expected report count must be at least 1, got {expected}")
    reports = load_reports(source)  # rejects a duplicate ID
    if len(reports) != expected:
        raise ValueError(f"{source}: expected {expected} reports, got {len(reports)}")
    return reports


def _jsonl(items: Iterable[BaseModel]) -> bytes:
    return "".join(f"{item.model_dump_json()}\n" for item in items).encode()


def _lines(data: bytes) -> list[str]:
    # Only "\n" ends a line. str.splitlines would also split inside a narrative quote.
    return data.decode("utf-8").removesuffix("\n").split("\n") if data else []


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len(data := dict(pairs)) != len(pairs):
        raise ValueError("repeated JSON key")
    return data


def read_export(data: bytes, reports: Sequence[SourceReport]) -> dict[str, StormRecord]:
    """Parse scored JSONL, or raise ValueError unless it holds one valid record per report.

    Every quote must be an exact substring of that report's own narrative. This does not show
    that a quote supports its value, which the extraction checks assess.
    """
    by_id = {report.id: report for report in reports}
    records: dict[str, StormRecord] = {}
    problems: list[str] = []
    for number, line in enumerate(_lines(data), start=1):
        try:
            record = StormRecord.model_validate(json.loads(line, object_pairs_hook=_unique_keys))
            if record.id in records:
                raise ValueError(f"duplicate id {record.id!r}")
            if record.id not in by_id:
                raise ValueError(f"unknown id {record.id!r}")
            validate_against_source(record, by_id[record.id])
        except ValueError as error:  # includes invalid JSON and pydantic's ValidationError
            problems.append(f"line {number}: {error}")
        else:
            records[record.id] = record
    if missing := [report_id for report_id in by_id if report_id not in records]:
        shown = ", ".join(missing[:MAX_SHOWN])
        problems.append(f"no valid record for {len(missing)} report(s): {shown}")
    if problems:
        raise ValueError("invalid export:\n" + "\n".join(problems[:MAX_SHOWN]))
    return records


def _read_audit(
    data: bytes, reports: Sequence[SourceReport], records: dict[str, StormRecord]
) -> dict[str, ExtractionResult]:
    """Return the audit entries that describe exactly these narratives and records.

    Raise ValueError for a failed or pending entry, even if it holds a record.
    """
    hashes = {report.id: store.bytes_hash(report.text.encode()) for report in reports}
    audits = {}
    for number, line in enumerate(_lines(data), start=1):
        try:
            entry = ExtractionResult.model_validate_json(line)
        except ValidationError as error:
            raise ValueError(
                f"{AUDIT} line {number} is unreadable; move the file away to prepare without "
                f"extraction status: {error}"
            ) from error
        report_id = entry.identity.report_id
        if entry.record is None or entry.status in ("failed", "pending"):
            raise ValueError(
                f"{AUDIT} line {number}: {report_id} is {entry.status} and cannot be published"
            )
        if (
            entry.record == records.get(report_id)
            and entry.identity.source_hash == hashes[report_id]
        ):
            audits[report_id] = entry
    return audits


def prepare(
    results: Sequence[ExtractionResult] | None = None,
    *,
    source: Path = store.SOURCE,
    export: Path = store.EXPORT,
    directory: Path = store.PREPARED,
    expected: int = CORPUS_SIZE,
    provider: Provider | None = None,
) -> dict[str, Any]:
    """Validate everything, build new files, publish them and return their summary.

    A provider with an embedding model also adds vectors for the search by meaning.

    With `results`, publish the export and its audit too. Without, read the existing ones.
    Nothing published changes until all checks pass and the new files are complete. The
    manifest is written last, so stopping in between leaves either the old set or one that
    `open_prepared` refuses, and a rerun repairs it. Invalid input raises ValueError.
    """
    with write_lock(directory):  # held from reading the inputs until old builds are gone
        return _prepare(results, source, export, directory, expected, provider)


def _prepare(
    results: Sequence[ExtractionResult] | None,
    source: Path,
    export: Path,
    directory: Path,
    expected: int,
    provider: Provider | None,
) -> dict[str, Any]:
    source_sha256 = store.file_hash(source)  # first, so that a later edit makes the set stale
    reports = load_corpus(source, expected)
    audit = directory / AUDIT
    if results is None:
        export_data = export.read_bytes()
        audit_data = audit.read_bytes() if audit.exists() else b""
    else:
        export_data = _jsonl(result.record for result in results if result.record)
        audit_data = _jsonl(results)

    records = read_export(export_data, reports)  # the exact bytes that get published
    audits = _read_audit(audit_data, reports, records)
    if results is not None and len(audits) != len(reports):
        raise ValueError("the source CSV changed during extraction; run again")

    # Raises if the configured model cannot be used, before anything is written.
    embeds = provider is not None and bool(provider.embedding_model)
    vectors = provider.embed([report.text for report in reports]) if embeds else ()
    manifest = store.build(
        directory,
        reports,
        records,
        audits,
        source_sha256,
        store.bytes_hash(export_data),
        provider.embedding if embeds else None,
        vectors,
    )
    if results is not None:
        write_atomic(audit, audit_data)
        write_atomic(export, export_data)
    write_atomic(directory / store.MANIFEST, manifest.model_dump_json(indent=1).encode())
    with store.open_prepared(directory, source, export) as prepared:
        summary = summarize(prepared)
    store.remove_other_builds(directory, manifest)
    return summary


def summarize(prepared: store.Prepared) -> dict[str, Any]:
    """Disclose what the published set holds, including unresolved fields."""
    rows = prepared.connection.execute(
        "SELECT id, extraction_status, field_status FROM storm_reports ORDER BY id"
    ).fetchall()
    fields: dict[str, Counter[str]] = {}
    for _, _, field_status in rows:
        for name, status in json.loads(field_status or "{}").items():
            fields.setdefault(name, Counter())[status] += 1
    return {
        "reports": len(rows),
        "statuses": Counter(status or "unknown" for _, status, _ in rows),
        "fields": fields,
        "not_validated": [report_id for report_id, status, _ in rows if status != "validated"],
        "manifest": prepared.manifest.model_dump(),
    }


def _extract(
    source: Path, checkpoints: Path, expected: int, provider: Provider
) -> list[ExtractionResult] | None:
    """Extract every report, or disclose what is unfinished and return None."""
    reports = load_corpus(source, expected)
    results: list[ExtractionResult] = []
    unfinished: dict[str, list[str]] = {"failed": [], "pending": []}
    statuses: Counter[str] = Counter()
    for run in run_reports(reports, provider, checkpoints):
        line = describe(run)
        print(json.dumps(line), flush=True)
        statuses[line["status"]] += 1
        if run.result is None or line["status"] in unfinished:
            unfinished[line["status"]].append(run.report_id)
        else:
            results.append(run.result)
    print(json.dumps({"spent": round(getattr(provider, "spent", 0.0), 4)}), flush=True)
    if len(results) == len(reports):
        return results
    print(json.dumps({"published": False, "statuses": statuses, **unfinished}))
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export records and prepare local data.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--from-export", action="store_true", help="validate the existing export; no extraction"
    )
    mode.add_argument("--check", action="store_true", help="check the published set; no changes")
    parser.add_argument("--source", type=Path, default=store.SOURCE)
    parser.add_argument("--export", type=Path, default=store.EXPORT)
    parser.add_argument("--prepared", type=Path, default=store.PREPARED)
    parser.add_argument("--checkpoints", type=Path, default=CHECKPOINTS)
    parser.add_argument("--expected-reports", type=int, default=CORPUS_SIZE)
    args = parser.parse_args(argv)

    try:
        if args.check:
            with store.open_prepared(args.prepared, args.source, args.export) as prepared:
                summary = summarize(prepared)
            if summary["reports"] != args.expected_reports:
                raise ValueError(f"the published set does not hold {args.expected_reports} reports")
        else:
            results = provider = None
            if not args.from_export:
                provider = for_extraction()
            elif os.environ.get("EMBED_MODEL", "").strip():
                provider = from_env()
            if not args.from_export:
                results = _extract(args.source, args.checkpoints, args.expected_reports, provider)
                if results is None:
                    return 1
            summary = prepare(
                results,
                source=args.source,
                export=args.export,
                directory=args.prepared,
                expected=args.expected_reports,
                provider=provider,
            )
        print(json.dumps({"published": True, **summary}))
    except (OSError, ValueError, ProviderError, duckdb.Error, store.ArtifactError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
