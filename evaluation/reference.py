"""Agreement between two models, and reference results calculated from it.

This shares no code with the app's normalization or SQL, so one mistake cannot hide in both.
"""

import datetime as dt
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, get_args

from backend.schemas.storm import DamagedAsset, SourceReport, StormRecord
from evaluation.models import Condition, Intent, Labels

KNOT = Decimal("1.15")
HAIL = {"quarter": Decimal("1"), "golf ball": Decimal("1.75"), "baseball": Decimal("2.75")}
SCALARS = (
    "event_type", "deaths", "injuries", "property_damage_usd", "hail_size_in", "wind_speed_mph",
    "tornado_rating",
)  # fmt: skip
ASSETS = get_args(DamagedAsset)
NAMES = ("state", "county", "event_type", "tornado_rating", "damaged")


class Unsettled(Exception):
    """The reference models do not agree on something that the result depends on."""


UNSETTLED = object()
type Row = dict[str, Any]  # a value, None, or UNSETTLED; `damaged` maps each asset to one


# --- Labels ------------------------------------------------------------------------------


def _inches(size: str) -> Decimal | None:
    """Convert a size by the three allowed comparisons, or a plain number of inches."""
    text = size.lower().replace("-", " ").replace("golfball", "golf ball").strip()
    for word in ("sized", "size", "inches", "inch", "in", "diameter", '"'):
        text = text.removesuffix(word).strip()
    text = text.removesuffix("s")
    if text in HAIL:
        return HAIL[text]
    try:
        value = Decimal(text)
    except ArithmeticError:
        return None
    return value if 0 < value < 20 else None


def values(labels: Labels) -> Row:
    """Turn the labels of one model into comparable values, with the assignment's rules."""
    winds = [
        Decimal(str(wind.value)) * (KNOT if wind.unit == "knots" else 1)
        for wind in labels.wind
        if wind.unit != "other"
    ]
    sizes = [_inches(hail.value) for hail in labels.hail]
    known = [size for size in sizes if size is not None]
    hail: Any = max(known, default=None)
    if known and len(known) < len(sizes):
        hail = UNSETTLED  # the larger size may be the one that no rule converts
    money = labels.property_damage_usd
    return {
        "event_type": labels.event_type,
        "deaths": labels.deaths and labels.deaths.value,
        "injuries": labels.injuries and labels.injuries.value,
        "property_damage_usd": money and Decimal(str(money.value)),
        "hail_size_in": hail,
        "wind_speed_mph": max(winds, default=None),
        "tornado_rating": labels.tornado_rating and labels.tornado_rating.value,
        "damaged": {asset: any(d.value == asset for d in labels.damaged) for asset in ASSETS},
    }


def misquoted(labels: Labels, text: str) -> list[str]:
    """Return the quotes that the report does not contain, apart from spacing."""
    single = [labels.deaths, labels.injuries, labels.property_damage_usd, labels.tornado_rating]
    items = [item for item in single if item] + [*labels.hail, *labels.wind, *labels.damaged]
    plain = " ".join(text.split())
    return [item.quote for item in items if " ".join(item.quote.split()) not in plain]


def agree(one: Row, two: Row) -> Row:
    """Keep what both models say. Everything else is unsettled."""
    result = {n: one[n] if one[n] == two[n] else UNSETTLED for n in SCALARS}
    result["damaged"] = {
        a: one["damaged"][a] if one["damaged"][a] == two["damaged"][a] else UNSETTLED
        for a in ASSETS
    }
    return result


def disputed(row: Row) -> list[str]:
    fields = [name for name in SCALARS if row[name] is UNSETTLED]
    return fields + [f"damaged: {a}" for a in ASSETS if row["damaged"][a] is UNSETTLED]


def number(value: float) -> Decimal:
    return Decimal(str(value))


def metadata(report: SourceReport) -> Row:
    return {n: getattr(report, n) for n in ("id", "state", "county", "date", "time")}


def exported(record: StormRecord) -> Row:
    """The app's record in the form of a reference row."""
    row: Row = {name: getattr(record, name).value for name in SCALARS}
    for name in ("property_damage_usd", "hail_size_in", "wind_speed_mph"):
        row[name] = None if row[name] is None else Decimal(str(row[name]))
    found = {item.value for item in record.damaged}
    return row | {"damaged": {asset: asset in found for asset in ASSETS}}


# --- Calculation -------------------------------------------------------------------------


@dataclass
class Outcome:
    """`value` for one number, `groups` for a comparison, and the reports behind it."""

    matching: set[str]
    used: set[str] = field(default_factory=set)
    value: Any = None
    groups: dict[str, Any] = field(default_factory=dict)
    missing: int = 0


def _typed(name: str, raw: str | float) -> Any:
    if name in ("id", *NAMES):
        return str(raw).strip().casefold()
    if name == "date":
        return dt.date.fromisoformat(str(raw))
    if name == "time":
        return dt.time.fromisoformat(str(raw))
    if name == "hail_size_in" and (size := _inches(str(raw))):
        return size
    text = str(raw).lower().strip()
    if name == "wind_speed_mph" and "kn" in text:
        return Decimal(text.split()[0]) * KNOT
    return Decimal(text.removesuffix("mph").replace("$", "").replace(",", "").strip())


def _holds(row: Row, item: Condition) -> bool | None:
    """Whether a report meets a condition, or None if the report does not say."""
    wanted = _typed(item.field, item.value)
    if item.field == "damaged":
        found = next((row["damaged"][a] for a in ASSETS if a.casefold() == wanted), None)
        if found is None:
            raise ValueError(f"no asset {item.value!r}")
        if found is UNSETTLED:
            return UNSETTLED
        return found if item.op == "eq" else not found
    actual = row[item.field]
    if actual is None or actual is UNSETTLED:
        return actual
    if item.field in ("id", *NAMES):
        actual = actual.casefold()
    return {
        "eq": actual == wanted,
        "ne": actual != wanted,
        "gt": actual > wanted,
        "gte": actual >= wanted,
        "lt": actual < wanted,
        "lte": actual <= wanted,
    }[item.op]


def _select(rows: Mapping[str, Row], conditions: Iterable[Condition]) -> set[str]:
    chosen = set()
    for key, row in rows.items():
        verdicts = [_holds(row, item) for item in conditions]
        if any(verdict is None or verdict is False for verdict in verdicts):
            continue  # out, whatever an unsettled label would say
        if any(verdict is UNSETTLED for verdict in verdicts):
            raise Unsettled(f"a condition for {key}")
        chosen.add(key)
    return chosen


def _metric(row: Row, name: str) -> Any:
    if row[name] is UNSETTLED:
        raise Unsettled(f"{name} of {row['id']}")
    return row[name]


def _reduce(intent: Intent, rows: Mapping[str, Row], ids: set[str]) -> Outcome:
    result = Outcome(matching=ids, used=ids)
    if intent.operation in ("count", "list") and not intent.field:
        result.value = len(ids)
        return result
    if intent.operation == "percentage":
        result.used = _select({key: rows[key] for key in ids}, intent.share)
        result.value = Decimal(100 * len(result.used)) / len(ids) if ids else None
        return result
    if not intent.field or intent.field == "damaged":
        raise ValueError(f"{intent.operation} needs another field")
    known = {key: value for key in ids if (value := _metric(rows[key], intent.field)) is not None}
    result.used, result.missing = set(known), len(ids) - len(known)
    if intent.operation in ("count", "list"):
        result.value = len(known)
    elif known and intent.operation in ("minimum", "maximum"):
        result.value = (min if intent.operation == "minimum" else max)(known.values())
        result.used = {key for key, value in known.items() if value == result.value}
    elif known:
        total = sum(Decimal(value) for value in known.values())
        result.value = total / len(known) if intent.operation == "average" else total
    return result


def _keys(row: Row, name: str) -> list[str]:
    if name == "month":
        return [row["date"].strftime("%Y-%m")]
    if name == "county":
        return [f"{row['state']}, {row['county']}"]
    if name == "damaged":
        if UNSETTLED in row["damaged"].values():
            raise Unsettled(f"damage of {row['id']}")
        return [asset for asset, found in row["damaged"].items() if found]
    value = _metric(row, name)
    return [] if value is None else [value]


def calculate(intent: Intent, rows: Mapping[str, Row]) -> Outcome:
    """Run one intent, or raise Unsettled or ValueError. Ties are always kept."""
    if intent.operation == "list" and intent.rank and intent.top == 1 and not intent.group_by:
        highest = intent.rank == "highest"  # the same question as for the highest value
        intent = intent.model_copy(update={"operation": "maximum" if highest else "minimum"})
    ids = _select(rows, intent.conditions)
    if not intent.group_by:
        result = _reduce(intent, rows, ids)
        if intent.operation == "list" and intent.rank and intent.top and intent.field:
            ranked = sorted(
                (rows[key][intent.field] for key in result.used), reverse=intent.rank == "highest"
            )
            if ranked:
                cut = ranked[: intent.top][-1]
                result.used = {
                    key
                    for key in result.used
                    if (rows[key][intent.field] >= cut) == (intent.rank == "highest")
                    or rows[key][intent.field] == cut
                }
        return result
    members = defaultdict(set)
    for key in ids:
        for name in _keys(rows[key], intent.group_by):
            members[name].add(key)
    parts = {name: _reduce(intent, rows, group) for name, group in members.items()}
    groups = {name: part.value for name, part in parts.items() if part.value is not None}
    if intent.rank and groups:
        ranked = sorted(groups.values(), reverse=intent.rank == "highest")
        cut = ranked[: intent.top or 1][-1]
        groups = {
            name: value
            for name, value in groups.items()
            if value == cut or (value > cut) == (intent.rank == "highest")
        }
    used = set().union(*(parts[name].used for name in groups)) if groups else set()
    return Outcome(matching=ids, used=used, groups=groups)


def same(one: Outcome, two: Outcome) -> bool:
    """Whether two readings of a question lead to the same answer."""
    return (one.value, one.groups, one.used) == (two.value, two.groups, two.used)
