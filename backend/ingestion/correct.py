"""Correct single fields of the export and its audit by hand, without asking a model again.

A new extraction run could change values that a person already checked. The correction file is a
JSON list of {"id", "field", "value", "quote"}. For "damaged", "value" is the complete new list of
{"value", "quote"} entries and there is no "quote". Every quote must stand in the report. Run
`python -m backend.ingestion.prepare --from-export` afterwards to rebuild the app data.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from backend import store
from backend.ingestion.extract import _status, write_atomic
from backend.ingestion.prepare import (
    AUDIT,
    CORPUS_SIZE,
    _jsonl,
    load_corpus,
    read_export,
    write_lock,
)
from backend.schemas.extraction import ExtractionResult, FieldResult
from backend.schemas.storm import SourceReport, StormRecord, validate_against_source

NOTE = "corrected by hand after the owner's check"
FIXED = {"id", "summary"}  # fields that a correction cannot change


def correct(
    corrections: list[dict[str, Any]],
    reports: dict[str, SourceReport],
    records: dict[str, StormRecord],
    audits: dict[str, ExtractionResult],
) -> None:
    """Change the records and their audit entries in place. Raise ValueError on a bad entry."""
    for item in corrections:
        report_id, field, value = item["id"], item["field"], item["value"]
        if report_id not in audits or field not in StormRecord.model_fields.keys() - FIXED:
            raise ValueError(f"cannot correct {field!r} of {report_id!r}")
        quote = None if field == "damaged" else item["quote"]
        data = records[report_id].model_dump(mode="json")
        data[field] = value if field == "damaged" else {"value": value, "quote": quote}
        record = StormRecord.model_validate(data)
        validate_against_source(record, reports[report_id])
        records[report_id] = record

        audit = audits[report_id]
        stated = bool(value) if field == "damaged" else value is not None
        result = FieldResult(
            status="known" if stated else "not_stated",
            value=None if field == "damaged" else value,
            quote=quote,
            notes=[NOTE],
        )
        fields = {**audit.fields, field: result}
        audit = audit.model_copy(update={"record": record, "fields": fields})
        audits[report_id] = audit.model_copy(update={"status": _status(audit)})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("corrections", type=Path)
    parser.add_argument("--source", type=Path, default=store.SOURCE)
    parser.add_argument("--export", type=Path, default=store.EXPORT)
    parser.add_argument("--prepared", type=Path, default=store.PREPARED)
    args = parser.parse_args(argv)
    try:
        corrections = json.loads(args.corrections.read_text(encoding="utf-8"))
        reports = load_corpus(args.source, CORPUS_SIZE)
        with write_lock(args.prepared):
            records = read_export(args.export.read_bytes(), reports)
            audit_path = args.prepared / AUDIT
            audits = {
                entry.identity.report_id: entry
                for line in audit_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
                for entry in [ExtractionResult.model_validate_json(line)]
            }
            correct(corrections, {report.id: report for report in reports}, records, audits)
            write_atomic(audit_path, _jsonl(audits.values()))
            write_atomic(args.export, _jsonl(records.values()))
    except (OSError, ValueError, ValidationError, KeyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"corrected {len(corrections)} field(s); now run prepare --from-export")
    return 0


if __name__ == "__main__":
    sys.exit(main())
