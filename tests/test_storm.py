"""Scored record contract. All reports are synthetic."""

import datetime as dt
import json
from typing import get_args

import pytest
from pydantic import ValidationError

from backend.schemas.storm import (
    DamagedAsset,
    EventType,
    SourceReport,
    StormRecord,
    TornadoRating,
    validate_against_source,
)

TEXT = 'An EF-1 tornado, with "115 mph" winds,\nhit a barn.  No injuries. Hail was 1.75 inches.'
REPORT = SourceReport(
    id="T-1",
    state="Testland",
    county="Example",
    date=dt.date(2025, 1, 2),
    time=dt.time(3, 4),
    lat=None,
    lon=None,
    text=TEXT,
)
UNKNOWN = {"value": None, "quote": None}


def data(**changes):
    return {
        "id": "T-1",
        "event_type": {"value": "Tornado", "quote": "An EF-1 tornado"},
        "deaths": UNKNOWN,
        "injuries": {"value": 0, "quote": "No injuries"},
        "property_damage_usd": UNKNOWN,
        "hail_size_in": {"value": 1.75, "quote": "1.75 inches"},
        "wind_speed_mph": {"value": 115, "quote": '"115 mph" winds,\nhit'},
        "tornado_rating": {"value": "EF1", "quote": "EF-1"},
        "damaged": [{"value": "farm buildings", "quote": "hit a barn"}],
        "summary": "An EF1 tornado hit a barn.",
    } | changes


def parse(**changes):
    return StormRecord.model_validate_json(json.dumps(data(**changes)))


def test_round_trips_as_one_json_line_with_exact_fields():
    line = parse().model_dump_json()
    assert "\n" not in line
    assert json.loads(line) == data()
    assert list(json.loads(line)) == list(data())


def test_python_and_json_input_agree():
    assert StormRecord.model_validate(data()) == parse()


def test_accepts_an_empty_damaged_array():
    assert parse(damaged=[]).damaged == []


def test_enum_sets_match_the_specification():
    assert set(get_args(EventType)) == set(
        "Avalanche, Blizzard, Coastal Flood, Debris Flow, Drought, Dust Storm, Excessive Heat, "
        "Extreme Cold/Wind Chill, Flash Flood, Flood, Hail, Heat, Heavy Rain, Heavy Snow, "
        "High Wind, Ice Storm, Lightning, Rip Current, Strong Wind, Thunderstorm Wind, Tornado, "
        "Wildfire, Winter Storm".split(", ")
    )
    assert get_args(TornadoRating) == ("EF0", "EF1", "EF2", "EF3", "EF4", "EF5")
    assert set(get_args(DamagedAsset)) == set(
        "homes, mobile homes, businesses, schools, churches, farm buildings, vehicles, trees, "
        "power lines, roads, bridges, crops, boats, other".split(", ")
    )


@pytest.mark.parametrize("field", data())
def test_every_field_is_required(field):
    record = data()
    del record[field]
    with pytest.raises(ValidationError, match="Field required"):
        StormRecord.model_validate(record)


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "validated"},
        {"deaths": UNKNOWN | {"status": "unknown"}},
        {"damaged": [{"value": "trees", "quote": "x", "count": 1}]},
    ],
)
def test_rejects_extra_fields(changes):
    with pytest.raises(ValidationError, match="Extra inputs"):
        parse(**changes)


@pytest.mark.parametrize(
    "pair",
    [
        {"value": 0, "quote": None},
        {"value": None, "quote": "No injuries"},
        {"value": 0, "quote": ""},
        {"value": 0, "quote": " \n"},
        {"value": None},
        {"quote": None},
        {},
        None,
        0,
    ],
)
def test_rejects_inconsistent_scalar_pairs(pair):
    with pytest.raises(ValidationError):
        parse(injuries=pair)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("deaths", -1),
        ("injuries", 1.0),
        ("injuries", 1.5),
        ("injuries", "1"),
        ("deaths", False),
        ("property_damage_usd", -0.01),
        ("property_damage_usd", "5000"),
        ("hail_size_in", 0),
        ("hail_size_in", -1),
        ("hail_size_in", True),
        ("wind_speed_mph", -1),
        ("wind_speed_mph", "65 mph"),
        ("wind_speed_mph", float("nan")),
        ("property_damage_usd", float("inf")),
        ("tornado_rating", "EF-1"),
        ("tornado_rating", "EF6"),
        ("event_type", "tornado"),
        ("event_type", "Hurricane"),
    ],
)
def test_rejects_invalid_values_in_json_and_python(field, value):
    changes = {field: {"value": value, "quote": "x"}}
    with pytest.raises(ValidationError):
        parse(**changes)
    with pytest.raises(ValidationError):
        StormRecord.model_validate(data(**changes))


@pytest.mark.parametrize("field", ["property_damage_usd", "wind_speed_mph", "deaths"])
def test_zero_is_a_known_value(field):
    record = parse(**{field: {"value": 0, "quote": "zero"}})
    assert getattr(record, field).value == 0


@pytest.mark.parametrize(
    "damaged",
    [
        None,
        {"value": "trees", "quote": "x"},
        [UNKNOWN],
        [{"value": "trees", "quote": None}],
        [{"value": "trees", "quote": " "}],
        [{"value": "barn", "quote": "a barn"}],
    ],
)
def test_rejects_invalid_damaged_evidence(damaged):
    with pytest.raises(ValidationError):
        parse(damaged=damaged)


@pytest.mark.parametrize(
    "summary",
    [
        " ".join(["word"] * 29 + ["end."]),
        "Winds near 57.5 mph hit St. Example in the U.S. Midwest at 5 p.m. Monday.",
        "Hail covered approx. 3 acres near J. Smith Rd. and Hwy. 9.",
        "A spotter reported “large hail.”",
        "  Hail fell.  ",
    ],
)
def test_accepts_one_sentence_summaries(summary):
    assert parse(summary=summary).summary == summary


@pytest.mark.parametrize(
    ("summary", "message"),
    [
        (" ".join(["word"] * 30 + ["end."]), "at most 30 words"),
        ("Hail fell. Trees fell.", "single sentence"),
        ("Hail fell. trees fell.", "single sentence"),
        ("Hail fell. 12 trees fell.", "single sentence"),
        ('Hail "fell." Trees fell.', "single sentence"),
        ("Hail fell! trees fell.", "single sentence"),
        ("Hail fell\nand trees fell.", "single sentence"),
        ("Hail fell", "sentence punctuation"),
        ("…!", "must contain a word"),
        (" ", "blank"),
    ],
)
def test_rejects_other_summaries(summary, message):
    with pytest.raises(ValidationError, match=message):
        parse(summary=summary)


def test_source_check_accepts_exact_quotes():
    validate_against_source(parse(), REPORT)


def test_source_check_rejects_another_report():
    with pytest.raises(ValueError, match="does not belong"):
        validate_against_source(parse(id="T-2"), REPORT)


@pytest.mark.parametrize(
    "quote",
    ["no injuries", "barn. No injuries", "No injuries ", "“115 mph”", "winds, hit", "two injuries"],
)
def test_source_check_rejects_altered_quotes(quote):
    with pytest.raises(ValueError, match="for injuries$"):
        validate_against_source(parse(injuries={"value": 0, "quote": quote}), REPORT)


def test_source_check_names_every_failed_field():
    record = parse(
        event_type={"value": "Tornado", "quote": "a twister"},
        damaged=[{"value": "farm buildings", "quote": "a barn"}, {"value": "trees", "quote": "oaks"}],
    )
    with pytest.raises(ValueError, match=r"for event_type, damaged\[1\]$"):
        validate_against_source(record, REPORT)


def test_source_check_does_not_judge_support():
    """A real excerpt attached to the wrong claim passes, so semantic review stays separate."""
    record = parse(deaths={"value": 2, "quote": "hit a barn"})
    validate_against_source(record, REPORT)
