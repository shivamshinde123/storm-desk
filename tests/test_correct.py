import datetime as dt
import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend import store
from backend.ingestion import correct as module
from backend.ingestion.correct import Correction, correct, read_corrections
from backend.schemas.extraction import ExtractionResult, FieldResult, Identity
from backend.schemas.storm import SourceReport, StormRecord

TEXT = "A shed lost its roof near a home. A man was hurt. Two people died. Gusts of 70.5 mph."
NONE = {"value": None, "quote": None}


def setup(damaged=None, source_hash=None, status="partial"):
    report = SourceReport(id="SD-1", state="Texas", county="Red River", date=dt.date(2025, 5, 1),
                          time=dt.time(12), lat=None, lon=None, text=TEXT)
    record = StormRecord.model_validate({
        "id": "SD-1", "event_type": {"value": "Tornado", "quote": "A shed lost its roof"},
        "deaths": NONE, "injuries": NONE, "property_damage_usd": NONE, "hail_size_in": NONE,
        "wind_speed_mph": NONE, "tornado_rating": NONE,
        "damaged": [{"value": "homes", "quote": "A shed lost its roof near a home"},
                    {"value": "farm buildings", "quote": "A shed lost its roof"}],
        "summary": "A shed lost its roof.",
    })
    fields = {"injuries": FieldResult(status="ambiguous"),
              "deaths": FieldResult(status="not_stated"),
              "damaged": damaged or FieldResult(status="known")}
    audit = ExtractionResult(
        identity=Identity(report_id="SD-1", source_hash=source_hash or store.bytes_hash(
            TEXT.encode()), model="m", prompt_version="p", schema_version="s"),
        status=status, record=record, fields=fields, remaining_information=None, attempts=1,
        errors=[],
    )
    return {"SD-1": report}, {"SD-1": record}, {"SD-1": audit}


def fix(**item):
    return Correction(id="SD-1", **item)


def test_corrects_the_record_and_its_audit_entry():
    reports, records, audits = setup()
    correct(
        [
            fix(field="injuries", value=1, quote="A man was hurt."),
            fix(field="wind_speed_mph", value=70.5, quote="Gusts of 70.5 mph."),
            fix(field="damaged",
                value=[{"value": "farm buildings", "quote": "A shed lost its roof"}]),
        ],
        reports, records, audits,
    )
    record = records["SD-1"]
    assert record.injuries.value == 1 and record.wind_speed_mph.value == 70.5
    assert [item.value for item in record.damaged] == ["farm buildings"]
    audit = audits["SD-1"]
    assert audit.record == record
    assert audit.fields["injuries"].status == "known"
    assert audit.fields["wind_speed_mph"].value == Decimal("70.5")
    assert audit.status == "validated"  # the ambiguous field is settled


def test_an_empty_damage_list_keeps_a_verified_denial():
    denial = FieldResult(status="explicit_none", quote="No damage.")
    reports, records, audits = setup(damaged=denial)
    correct([fix(field="damaged", value=[])], reports, records, audits)
    assert records["SD-1"].damaged == []
    assert audits["SD-1"].fields["damaged"] == denial


@pytest.mark.parametrize(
    "item",
    [
        {"field": "deaths", "value": 2, "quote": "Three people died."},  # not in the text
        {"field": "deaths", "value": 2},  # a value without its quote
        {"field": "summary", "value": "x", "quote": "x"},
        {"field": "tornado_rating", "value": "EF9", "quote": "Two people died."},
        {"field": "damaged", "value": [], "quote": "A man was hurt."},
    ],
)
def test_refuses_a_correction_that_the_report_does_not_support(item):
    reports, records, audits = setup()
    before = audits["SD-1"]
    with pytest.raises(ValueError):
        correct([fix(**item)], reports, records, audits)
    assert records["SD-1"].deaths.value is None and audits["SD-1"] == before


def test_refuses_an_unknown_report_or_an_audit_entry_of_another_narrative():
    reports, records, audits = setup()
    with pytest.raises(ValueError):
        correct([Correction(id="SD-9", field="deaths", value=2, quote="Two people died.")],
                reports, records, audits)
    reports, records, audits = setup(source_hash="stale")
    with pytest.raises(ValueError, match="does not match"):
        correct([fix(field="deaths", value=2, quote="Two people died.")], reports, records, audits)


def test_refuses_two_corrections_of_one_field():
    reports, records, audits = setup()
    with pytest.raises(ValueError, match="twice"):
        correct([fix(field="deaths", value=2, quote="Two people died."),
                 fix(field="deaths", value=None)], reports, records, audits)
    assert records["SD-1"].deaths.value is None


@pytest.mark.parametrize("status", ["failed", "pending"])
def test_refuses_to_publish_an_unfinished_report(status):
    reports, records, audits = setup(status=status)
    with pytest.raises(ValueError, match=status):
        correct([fix(field="deaths", value=2, quote="Two people died.")], reports, records, audits)


def test_refuses_an_audit_that_lists_a_report_twice():
    _, _, audits = setup()
    line = audits["SD-1"].model_dump_json().encode()
    assert module.read_audit(line + b"\n") == audits
    with pytest.raises(ValueError, match="twice"):
        module.read_audit(line + b"\n" + line + b"\n")


@pytest.mark.parametrize(
    "text",
    ["{}", "[]", '[{"id": ["SD-1"], "field": "deaths", "value": 2}]',
     '[{"id": "SD-1", "id": "SD-2", "field": "deaths", "value": 2}]',
     '[{"id": "SD-1", "field": "deaths", "value": 2, "extra": 1}]'],
)
def test_refuses_a_malformed_correction_file(text):
    with pytest.raises((ValueError, ValidationError)):
        read_corrections(text)


def test_replaces_only_the_corrected_lines():
    _, records, _ = setup()
    other = '{"id": "SD-2",  "spacing": "kept"}\r'
    data = f'{other}\n{records["SD-1"].model_dump_json()}\r\n'.encode()
    changed = records["SD-1"].model_copy(update={"summary": "New."})
    result = module._replace_lines(data, lambda row: row["id"], {"SD-1": changed})
    assert result.split(b"\n")[0] == other.encode()
    assert json.loads(result.split(b"\n")[1])["summary"] == "New."
    assert result.endswith(b"\r\n")


def test_puts_back_the_first_file_if_the_second_cannot_be_replaced(tmp_path, monkeypatch):
    first, second = tmp_path / "a", tmp_path / "b"
    first.write_bytes(b"old a")
    second.write_bytes(b"old b")
    write = module.write_atomic

    def failing(path, data):
        if path == second:
            raise OSError("disk full")
        write(path, data)

    monkeypatch.setattr(module, "write_atomic", failing)
    with pytest.raises(OSError):
        module._replace_both([(first, b"new a"), (second, b"new b")])
    assert first.read_bytes() == b"old a" and second.read_bytes() == b"old b"


def test_names_the_backups_if_putting_back_fails_too(tmp_path, monkeypatch):
    first, second = tmp_path / "a", tmp_path / "b"
    first.write_bytes(b"old a")
    second.write_bytes(b"old b")
    write, calls = module.write_atomic, []

    def failing(path, data):
        calls.append(path)
        if path == second or (path == first and calls.count(first) > 1):
            raise OSError("locked")
        write(path, data)

    monkeypatch.setattr(module, "write_atomic", failing)
    with pytest.raises(OSError, match="before-correction"):
        module._replace_both([(first, b"new a"), (second, b"new b")])
    assert module.backup(first).read_bytes() == b"old a"
    assert module.backup(second).read_bytes() == b"old b"
