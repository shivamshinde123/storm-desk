import datetime as dt

import pytest

from backend.ingestion.correct import correct
from backend.schemas.extraction import ExtractionResult, FieldResult, Identity
from backend.schemas.storm import SourceReport, StormRecord

TEXT = "A shed lost its roof near a home. A man was hurt. Two people died."
NONE = {"value": None, "quote": None}


def setup():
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
              "deaths": FieldResult(status="not_stated")}
    audit = ExtractionResult(
        identity=Identity(report_id="SD-1", source_hash="h", model="m", prompt_version="p",
                          schema_version="s"),
        status="partial", record=record, fields=fields, remaining_information=None, attempts=1,
        errors=[],
    )
    return {"SD-1": report}, {"SD-1": record}, {"SD-1": audit}


def test_corrects_the_record_and_its_audit_entry():
    reports, records, audits = setup()
    correct(
        [
            {"id": "SD-1", "field": "injuries", "value": 1, "quote": "A man was hurt."},
            {"id": "SD-1", "field": "damaged",
             "value": [{"value": "farm buildings", "quote": "A shed lost its roof"}]},
        ],
        reports, records, audits,
    )
    record = records["SD-1"]
    assert record.injuries.value == 1 and record.injuries.quote == "A man was hurt."
    assert [item.value for item in record.damaged] == ["farm buildings"]
    assert audits["SD-1"].record == record
    assert audits["SD-1"].fields["injuries"].status == "known"
    assert audits["SD-1"].status == "validated"  # the ambiguous field is settled


@pytest.mark.parametrize(
    "item",
    [
        {"id": "SD-1", "field": "deaths", "value": 2, "quote": "Three people died."},  # not in text
        {"id": "SD-1", "field": "summary", "value": "x", "quote": "x"},
        {"id": "SD-9", "field": "deaths", "value": 2, "quote": "Two people died."},
        {"id": "SD-1", "field": "tornado_rating", "value": "EF9", "quote": "Two people died."},
    ],
)
def test_refuses_a_correction_that_the_report_does_not_support(item):
    reports, records, audits = setup()
    with pytest.raises(ValueError):
        correct([item], reports, records, audits)
    assert records["SD-1"].deaths.value is None
