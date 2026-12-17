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
    if text in ("quarter inch", "quarter of an inch"):
        return Decimal("0.25")  # a fraction and not the coin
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


def values(labels: Labels, text: str) -> Row:
    """Turn the labels of one model into comparable values, with the assignment's rules.

    A value whose quote is not in the report has no evidence, so it is unsettled.
    """
    winds = [Decimal(str(w.value)) * (KNOT if w.unit == "knots" else 1) for w in labels.wind]
    wind: Any = max(winds, default=None)
    if any(item.unit == "other" for item in labels.wind):
        wind = UNSETTLED  # the rules convert only knots
    sizes = [_inches(hail.value) for hail in labels.hail]
    known = [size for size in sizes if size is not None]
    hail: Any = max(known, default=None)
    if known and len(known) < len(sizes):
        hail = UNSETTLED  # the larger size may be the one that no rule converts
    money = labels.property_damage_usd
    row = {
        "event_type": labels.event_type,
        "deaths": labels.deaths and labels.deaths.value,
        "injuries": labels.injuries and labels.injuries.value,
        "property_damage_usd": money and Decimal(str(money.value)),
        "hail_size_in": hail,
        "wind_speed_mph": wind,
        "tornado_rating": labels.tornado_rating and labels.tornado_rating.value,
        "damaged": {asset: any(d.value == asset for d in labels.damaged) for asset in ASSETS},
    }
    for name, _ in misquoted(labels, text):
        (row if name in row else row["damaged"])[name] = UNSETTLED
    return row


def misquoted(labels: Labels, text: str) -> list[tuple[str, str]]:
    """Return each field or asset with a quote that the report does not contain."""
    items = [
        (name, item)
        for name in ("deaths", "injuries", "property_damage_usd", "tornado_rating")
        if (item := getattr(labels, name))
    ]
    items += [("hail_size_in", item) for item in labels.hail]
    items += [("wind_speed_mph", item) for item in labels.wind]
    items += [(item.value, item) for item in labels.damaged]
    plain = " ".join(text.split())  # spacing may differ
    quotes = [(name, " ".join(item.quote.split())) for name, item in items]
    return [(name, quote) for name, quote in quotes if not quote or quote not in plain]


def agree(one: Row, two: Row) -> Row:
    """Keep what both models say. Everything else is unsettled."""
    result = {n: one[n] if one[n] == two[n] else UNSETTLED for n in SCALARS}
    result["damaged"] = {
        a: one["damaged"][a] if one["damaged"][a] == two["damaged"][a] else UNSETTLED
        for a in ASSETS
    }
    return result


def repaired(first: Row, second: Row) -> Row:
    """Take the second agreement only for what was disputed at first."""
    result = {n: second[n] if first[n] is UNSETTLED else first[n] for n in SCALARS}
    result["damaged"] = {
        a: second["damaged"][a] if first["damaged"][a] is UNSETTLED else first["damaged"][a]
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


def exported(record: StormRecord, denied: bool = False) -> Row:
    """The app's record in the form of a reference row. `denied` means that it states no damage."""
    row: Row = {name: getattr(record, name).value for name in SCALARS}
    for name in ("property_damage_usd", "hail_size_in", "wind_speed_mph"):
        row[name] = None if row[name] is None else Decimal(str(row[name]))
    found = {item.value for item in record.damaged}
    return row | {"damaged": {asset: asset in found for asset in ASSETS}, "denied": denied}


def constraints(
    items: Iterable[tuple[str, str, Any]], dates: Iterable[dt.date], implied: Iterable[str] = ()
) -> set[tuple]:
    """Write filters in one form, so that "over 0" and "at least 1" count as the same.

    A bound that every date meets is left out, and so is "has a known value" for the `implied`
    fields: the app adds it for the value that it measures or groups by. On other fields it
    changes which reports count, so it stays, like "has no value".
    """
    implied = set(implied)
    first, last = min(dates := list(dates)), max(dates)
    whole = {"deaths": 1, "injuries": 1, "date": dt.timedelta(days=1)}
    result: set[tuple] = set()
    for name, op, raw in items:
        if op in ("known", "unknown"):
            if op == "unknown" or name not in implied:
                result.add((name, op))
            continue
        if isinstance(raw, list):
            values = frozenset(_typed(name, item) for item in raw)
            if len(values) > 1:
                result.add((name, "in", values))
                continue
            op, [value] = "eq", values
        else:
            value = _typed(name, raw if isinstance(raw, str) else str(raw))
        bounds = [(op, value)]
        if step := whole.get(name):
            if op == "eq" and name == "date":
                bounds = [("gte", value), ("lt", value + step)]
            elif op in ("gt", "lte"):
                bounds = [({"gt": "gte", "lte": "lt"}[op], value + step)]
        for op, value in bounds:
            if name != "date" or not (
                op == "gte" and value <= first or op == "lt" and value > last
            ):
                result.add((name, op, value))
    return result


def needs_denials(intent: Intent) -> bool:
    """Whether a result depends on reports that deny any damage, which the labels do not hold."""
    asked = [*intent.conditions, *(intent.share if intent.group_by else [])]
    return any(
        item.field == "damaged" and (item.op != "eq" or item in intent.share) for item in asked
    )


# --- Calculation -------------------------------------------------------------------------


@dataclass
class Outcome:
    """`value` for one number, `groups` for a comparison, and the reports behind it."""

    matching: set[str]
    used: set[str] = field(default_factory=set)
    value: Any = None
    groups: dict[str, Any] = field(default_factory=dict)
    missing: int = 0  # matching reports without the value
    undetermined: int = 0  # reports that an unknown fact keeps out, or out of the groups
    listed: dict[str, Any] = field(default_factory=dict)  # the value of each listed report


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
        if not found and not any(row["damaged"].values()) and not row.get("denied"):
            return None  # silence about damage does not deny it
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


def _meets(row: Row, conditions: Iterable[Condition]) -> bool | None:
    """Combine all conditions. One that fails decides, whatever the others would say."""
    verdicts = [_holds(row, item) for item in conditions]
    if any(verdict is False for verdict in verdicts):
        return False
    if any(verdict is UNSETTLED for verdict in verdicts):
        raise Unsettled(f"a condition for {row['id']}")
    return None if any(verdict is None for verdict in verdicts) else True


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
        if not intent.share:
            raise ValueError("a percentage needs a share")
        verdicts = {key: _meets(rows[key], intent.share) for key in ids}
        result.used = {key for key, verdict in verdicts.items() if verdict is not None}
        result.missing = len(ids) - len(result.used)
        if result.used:  # of all matching reports, like the app
            yes = sum(verdict is True for verdict in verdicts.values())
            result.value = Decimal(100 * yes) / len(ids)
        return result
    if not intent.field or intent.field == "damaged":
        raise ValueError(f"{intent.operation} needs another field")
    known = {key: value for key in ids if (value := _metric(rows[key], intent.field)) is not None}
    result.used, result.missing = set(known), len(ids) - len(known)
    if intent.operation == "count":
        result.value, result.missing = len(known), 0
    elif intent.operation == "list":
        result.value, result.listed = len(known) or None, known
    elif known and intent.operation in ("minimum", "maximum"):
        result.value = (min if intent.operation == "minimum" else max)(known.values())
        result.used = {key for key, value in known.items() if value == result.value}
    elif known:
        total = sum(Decimal(value) for value in known.values())
        result.value = total / len(known) if intent.operation == "average" else total
    return result


def _leading(intent: Intent, found: Mapping[str, Any]) -> dict[str, Any]:
    """Keep the asked number of names, and every tie with the last of them."""
    if not intent.rank or not intent.top:
        return dict(found)
    highest = intent.rank == "highest"
    cut = sorted(found.values(), reverse=highest)[: intent.top][-1] if found else None
    return {
        name: value
        for name, value in found.items()
        if value == cut or (value > cut if highest else value < cut)
    }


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


def simple(intent: Intent) -> Intent:
    """Read "the one report with the highest wind" as the question for the highest wind."""
    if intent.operation != "list" or not intent.rank or intent.top != 1 or intent.group_by:
        return intent
    operation = "maximum" if intent.rank == "highest" else "minimum"
    return intent.model_copy(update={"operation": operation})


def calculate(intent: Intent, rows: Mapping[str, Row]) -> Outcome:
    """Run one intent, or raise Unsettled or ValueError. Ties are always kept."""
    intent = simple(intent)
    verdicts = {key: _meets(row, intent.conditions) for key, row in rows.items()}
    ids = {key for key, verdict in verdicts.items() if verdict}
    undetermined = sum(verdict is None for verdict in verdicts.values())
    if not intent.group_by:
        result = _reduce(intent, rows, ids)
        if result.listed:
            result.listed = _leading(intent, result.listed)
            result.used = set(result.listed)
            result.value = len(result.used)
    else:
        members = defaultdict(set)
        for key in sorted(ids):  # a set has another order in each run, and a prompt shows it
            names = _keys(rows[key], intent.group_by)
            undetermined += not names
            for name in names:
                members[name].add(key)
        parts = {name: _reduce(intent, rows, group) for name, group in members.items()}
        known = {name: part.value for name, part in parts.items() if part.value is not None}
        groups = _leading(intent, known)
        result = Outcome(
            matching=ids,
            used={key for name in groups for key in parts[name].used},
            groups=groups,
            missing=sum(part.missing for part in parts.values()),
        )
    result.undetermined = undetermined
    return result


def same(one: Outcome, two: Outcome) -> bool:
    """Whether two readings of a question lead to the same answer."""
    return (one.value, one.groups, one.used) == (two.value, two.groups, two.used)
