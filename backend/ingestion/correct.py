"""Correct single fields of the export and its audit by hand, without asking a model again.

A new extraction run could change values that a person already checked. The correction file is a
JSON list of {"id", "field", "value", "quote"}. For "damaged", "value" is the complete new list of
{"value", "quote"} entries and there is no "quote". A null value with a null quote makes a field
not stated. Every quote must stand in the report. Run
`python -m backend.ingestion.prepare --from-export` afterwards to rebuild the app data.
"""

import argparse
import json
import sys
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, JsonValue, TypeAdapter, ValidationError

from backend import store
from backend.ingestion.extract import _status, write_atomic
from backend.ingestion.prepare import AUDIT, CORPUS_SIZE, load_corpus, read_export, write_lock
from backend.schemas.extraction import ExtractionResult, FieldResult
from backend.schemas.storm import SourceReport, StormRecord, validate_against_source

NOTE = "corrected by hand after the owner's check"
FIXED = {"id", "summary"}  # fields that a correction cannot change


class Correction(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    id: str
    field: str
    value: JsonValue
    quote: str | None = None


CORRECTIONS = TypeAdapter(list[Correction])


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError(f"a correction repeats a key: {keys}")
    return dict(pairs)


def read_corrections(text: str) -> list[Correction]:
    corrections = CORRECTIONS.validate_python(json.loads(text, object_pairs_hook=_unique_keys))
    if not corrections:
        raise ValueError("the correction file lists no correction")
    return corrections


def correct(
    corrections: list[Correction],
    reports: dict[str, SourceReport],
    records: dict[str, StormRecord],
    audits: dict[str, ExtractionResult],
) -> None:
    """Change the records and their audit entries in place. Raise ValueError on a bad entry.

    An audit entry must describe the exported record and the current narrative, as the
    preparation requires, or a correction would make its other fields look current.
    """
    for report_id in {item.id for item in corrections}:
        audit = audits.get(report_id)
        report = reports.get(report_id)
        if audit is None or report is None or report_id not in records:
            raise ValueError(f"{report_id!r} has no record and audit entry to correct")
        if audit.record != records[report_id] or audit.identity.source_hash != store.bytes_hash(
            report.text.encode()
        ):
            raise ValueError(f"the audit entry of {report_id} does not match its record")

    for item in corrections:
        field, value = item.field, item.value
        if field not in StormRecord.model_fields.keys() - FIXED:
            raise ValueError(f"cannot correct {field!r} of {item.id!r}")
        damaged = field == "damaged"
        if damaged and item.quote is not None:
            raise ValueError(f"{item.id}: damaged takes its quotes inside the list")
        data = records[item.id].model_dump(mode="json")
        data[field] = value if damaged else {"value": value, "quote": item.quote}
        record = StormRecord.model_validate(data)
        validate_against_source(record, reports[item.id])

        audit = audits[item.id]
        fields = dict(audit.fields)
        denial = fields.get(field)
        if not (damaged and not value and denial and denial.status == "explicit_none"):
            fields[field] = FieldResult(  # an empty list above keeps a verified denial
                status="known" if value not in (None, []) else "not_stated",
                value=None if damaged else _exact(value),
                quote=item.quote,
                notes=[NOTE],
            )
        audit = audit.model_copy(update={"record": record, "fields": fields})
        records[item.id] = record
        audits[item.id] = audit.model_copy(update={"status": _status(audit)})


def _exact(value: JsonValue) -> JsonValue | Decimal:
    return Decimal(str(value)) if isinstance(value, float) else value  # the audit keeps Decimals


def _lines(data: bytes) -> list[bytes]:
    return [line for line in data.split(b"\n") if line.strip()]


def _replace_lines(data: bytes, key: Callable[[dict], str], new: dict[str, BaseModel]) -> bytes:
    """Replace the lines of these IDs and keep every other byte."""
    lines = data.split(b"\n")
    for number, line in enumerate(lines):
        if line.strip() and (report_id := key(json.loads(line))) in new:
            end = b"\r" if line.endswith(b"\r") else b""
            lines[number] = new[report_id].model_dump_json().encode() + end
    return b"\n".join(lines)


def _replace_both(files: list[tuple[Path, bytes]]) -> None:
    """Replace every file, or put back the ones replaced if a later one fails.

    ponytail: a crash between two replacements still leaves them out of step. The preparation
    then treats those reports' status as unknown instead of mixing data. Restore a backup and
    run again.
    """
    old = [(path, path.read_bytes()) for path, _ in files]
    done = 0
    try:
        for path, data in files:
            write_atomic(path, data)
            done += 1
    except OSError:
        for path, data in old[:done]:
            write_atomic(path, data)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("corrections", type=Path)
    parser.add_argument("--source", type=Path, default=store.SOURCE)
    parser.add_argument("--export", type=Path, default=store.EXPORT)
    parser.add_argument("--prepared", type=Path, default=store.PREPARED)
    args = parser.parse_args(argv)
    try:
        corrections = read_corrections(args.corrections.read_text(encoding="utf-8"))
        reports = load_corpus(args.source, CORPUS_SIZE)
        # ponytail: the lock covers one prepared folder; the export has no lock of its own.
        with write_lock(args.prepared):
            audit_path = args.prepared / AUDIT
            export_data, audit_data = args.export.read_bytes(), audit_path.read_bytes()
            records = read_export(export_data, reports)
            audits = {}
            for line in _lines(audit_data):
                entry = ExtractionResult.model_validate_json(line)
                audits[entry.identity.report_id] = entry
            correct(corrections, {report.id: report for report in reports}, records, audits)
            changed = {item.id for item in corrections}
            _replace_both([
                (args.export, _replace_lines(
                    export_data, lambda row: row["id"],
                    {i: records[i] for i in changed})),
                (audit_path, _replace_lines(
                    audit_data, lambda row: row["identity"]["report_id"],
                    {i: audits[i] for i in changed})),
            ])
    except (OSError, ValueError, ValidationError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"corrected {len(corrections)} field(s); now run prepare --from-export")
    return 0


if __name__ == "__main__":
    sys.exit(main())
