"""Read the supplied storm report CSV."""

import csv
import datetime as dt
import math
from pathlib import Path

from backend.schemas.storm import SourceReport

COLUMNS = ("id", "state", "county", "date", "time", "lat", "lon", "text")


def load_reports(path: Path) -> list[SourceReport]:
    """Return every report in file order, or raise ValueError for the first invalid row."""
    reports: dict[str, SourceReport] = {}
    # newline="" keeps line breaks inside narratives exactly as supplied.
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = csv.DictReader(file, strict=True)
        try:
            if sorted(rows.fieldnames or ()) != sorted(COLUMNS):
                raise ValueError(f"expected columns {COLUMNS}, got {rows.fieldnames}")
            for number, row in enumerate(rows, start=1):
                try:
                    report = _parse(row)
                    if report.id in reports:
                        raise ValueError("duplicate id")
                except ValueError as error:
                    raise ValueError(f"data row {number} (id {row['id']!r}): {error}") from error
                reports[report.id] = report
        except csv.Error as error:
            raise ValueError(f"malformed CSV near line {rows.line_num}: {error}") from error
    return list(reports.values())


def _parse(row: dict[str, str]) -> SourceReport:
    # DictReader files surplus cells under None and fills absent cells with None.
    if None in row or None in row.values():
        raise ValueError(f"expected {len(COLUMNS)} cells")
    for column in ("id", "state", "county", "text"):
        if not row[column].strip():
            raise ValueError(f"{column} is blank")
    if row["id"] != row["id"].strip():
        raise ValueError("id has surrounding whitespace")
    date = dt.datetime.strptime(row["date"], "%Y-%m-%d").date()
    time = dt.datetime.strptime(row["time"], "%H:%M").time()
    if date.isoformat() != row["date"]:
        raise ValueError("date must use YYYY-MM-DD")
    if time.isoformat(timespec="minutes") != row["time"]:
        raise ValueError("time must use HH:MM")
    return SourceReport(
        id=row["id"],
        state=row["state"],
        county=row["county"],
        date=date,
        time=time,
        lat=_coordinate(row["lat"]),
        lon=_coordinate(row["lon"]),
        text=row["text"],
    )


def _coordinate(raw: str) -> float | None:
    """Return a finite number as supplied, even out of range, or None if unusable."""
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if math.isfinite(value) else None
