"""Source CSV contract. All rows are synthetic."""

import csv
import datetime as dt

import pytest

from backend.ingestion.load import COLUMNS, load_reports

ROW = {
    "id": "T-1",
    "state": "Testland",
    "county": "Example",
    "date": "2025-02-28",
    "time": "00:05",
    "lat": "10.5",
    "lon": "-20.25",
    "text": "Hail fell.",
}


@pytest.fixture
def load(tmp_path):
    def _load(*rows, columns=COLUMNS):
        path = tmp_path / "reports.csv"
        with path.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(ROW | row for row in rows)
        return load_reports(path)

    return _load


@pytest.fixture
def load_raw(tmp_path):
    def _load(content):
        path = tmp_path / "reports.csv"
        path.write_bytes(content.encode())
        return load_reports(path)

    return _load


def test_types_metadata_without_a_time_zone(load):
    [report] = load({})
    assert (report.id, report.state, report.county) == ("T-1", "Testland", "Example")
    assert report.date == dt.date(2025, 2, 28)
    assert report.time == dt.time(0, 5)
    assert report.time.tzinfo is None
    assert (report.lat, report.lon) == (10.5, -20.25)


def test_preserves_the_narrative_exactly(load):
    text = '  "Golf-ball" hail,  winds ~60 MPH…\r\n\nRoofs\tlost;\nno injuries.  \n'
    assert load({"text": text})[0].text == text


def test_keeps_order_and_similar_narratives(load):
    assert [r.id for r in load({"id": "T-2"}, {"id": "T-1"})] == ["T-2", "T-1"]


def test_accepts_a_byte_order_mark(load_raw):
    content = "﻿" + ",".join(COLUMNS) + "\n" + ",".join(ROW.values()) + "\n"
    assert load_raw(content)[0].id == "T-1"


@pytest.mark.parametrize(
    ("lat", "lon", "stored", "plottable"),
    [
        ("90", "-180", (90, -180), True),
        ("0", "0", (0, 0), True),
        ("", "", (None, None), False),
        ("10", "", (10, None), False),
        ("", "10", (None, 10), False),
        ("north", "10", (None, 10), False),
        ("nan", "10", (None, 10), False),
        ("10", "-inf", (10, None), False),
        ("90.01", "10", (90.01, 10), False),
        ("10", "180.01", (10, 180.01), False),
    ],
)
def test_coordinates_only_affect_plotting(load, lat, lon, stored, plottable):
    [report] = load({"lat": lat, "lon": lon})
    assert (report.lat, report.lon) == stored
    assert report.plottable is plottable


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"id": ""}, "id is blank"),
        ({"id": "T-1 "}, "surrounding whitespace"),
        ({"state": " "}, "state is blank"),
        ({"county": ""}, "county is blank"),
        ({"text": " \n"}, "text is blank"),
        ({"date": ""}, "does not match"),
        ({"date": "2025-02-30"}, "data row 2"),
        ({"date": "02/28/2025"}, "does not match"),
        ({"date": "2025-2-8"}, "date must use YYYY-MM-DD"),
        ({"time": "24:00"}, "data row 2"),
        ({"time": "0:5"}, "time must use HH:MM"),
        ({"time": "12:00Z"}, "unconverted data"),
        ({"id": "T-0"}, "duplicate id"),
    ],
)
def test_rejects_invalid_required_fields(load, change, message):
    with pytest.raises(ValueError, match=message):
        load({"id": "T-0"}, change)


@pytest.mark.parametrize("columns", [COLUMNS[:-1], (*COLUMNS, "extra"), (*COLUMNS, "id")])
def test_rejects_other_columns(load, columns):
    with pytest.raises(ValueError, match="expected columns"):
        load({"extra": ""}, columns=columns)


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ("T-1,Testland,Example", "expected 8 cells"),
        (",".join(ROW.values()) + ",surplus", "expected 8 cells"),
        ('T-1,Testland,Example,2025-02-28,00:05,,,"unterminated', "malformed CSV"),
    ],
)
def test_rejects_malformed_rows(load_raw, row, message):
    with pytest.raises(ValueError, match=message):
        load_raw(",".join(COLUMNS) + "\n" + row + "\n")


def test_rejects_an_empty_file(load_raw):
    with pytest.raises(ValueError, match="expected columns"):
        load_raw("")
