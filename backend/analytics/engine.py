"""Run a validated plan as parameterized SQL over every eligible report.

Identifiers come from the plan enums and the templates below. Every value is bound.

A condition on an extracted field is true, false or null. Null means that the stored data does
not establish the answer, so such a report is neither matched nor counted as a miss.
"""

import datetime as dt
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, NamedTuple, get_args

import duckdb

from backend.ingestion.normalize import question_value, stated, stated_for
from backend.schemas.answer import Computed, Group, ReportValue
from backend.schemas.plan import COUNTS, EXTRACTED, NUMERIC, Filter, Plan
from backend.schemas.storm import DamagedAsset, EventType, TornadoRating

UNITS = {
    "property_damage_usd": "USD",
    "hail_size_in": "inches",
    "wind_speed_mph": "mph",
    "deaths": "people",
    "injuries": "people",
}
_LABELS = {
    "event_type": get_args(EventType),
    "damaged": get_args(DamagedAsset),
    "tornado_rating": get_args(TornadoRating),
}
_COMPARISONS = {"eq": "=", "ne": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
_KEYS = {
    "month": "strftime(date, '%Y-%m')",
    # A report without a category keeps one row with a null key.
    "damaged": "unnest(CASE WHEN len(damaged) = 0 THEN [NULL] ELSE damaged END)",
}

STORED = Decimal("0.000001")  # the decimal columns in store.TABLE, which round half up

def stored(value: Decimal) -> Decimal:
    """Round as DuckDB does when it stores a value."""
    return value.quantize(STORED, ROUND_HALF_UP)


type Sql = tuple[str, list[Any]]


class NeedsClarification(Exception):
    """A value that the supplied rules cannot interpret. The text is a question to the user."""


class Condition(NamedTuple):
    """A filter whose value has the type of its column."""

    field: str
    op: str
    value: Any


@dataclass(frozen=True)
class Query:
    """A plan that fits this dataset."""

    plan: Plan
    filters: list[Condition]
    percentage_of: list[Condition]
    notes: list[str]  # places that no report has, or that several states share


@dataclass(frozen=True)
class Cohort:
    matching: list[str]
    undetermined: list[str]  # reports that a missing value keeps out of the match
    unresolved: int  # how many of those, at the start, had an incomplete extraction


@dataclass(frozen=True)
class Result:
    cohort: Cohort
    contributing: list[str]
    described: list[str]  # reports that an explanation of the result is about
    computed: Computed
    unresolved: int  # like Cohort.unresolved, for reports without a value for the metric
    ungrouped: int  # matching reports without a known group key
    tied: bool  # a tie at the limit returned more than was asked


# --- Filter values -----------------------------------------------------------------------


def _label(field: str, raw: str) -> str:
    text = raw.strip().casefold()
    if field == "tornado_rating":
        text = re.sub(r"^ef[\s-]*", "ef", text)
    for label in _LABELS[field]:
        if label.casefold() == text:
            return label
    raise ValueError(f"{raw!r} is not a value of {field}; use one of {', '.join(_LABELS[field])}")


# "With deaths" states no figure. These are the ways to write that a value is or is not zero.
_PRESENCE = {("gt", 0), ("ne", 0), ("eq", 0), ("lte", 0)}
_OTHER_UNITS = {
    "wind_speed_mph": frozenset({"km/h", "m/s"}),
    "hail_size_in": frozenset({"cm", "mm", "feet"}),
}
_COUNT_PRESENCE = _PRESENCE | {("gte", 1), ("lt", 1)}


def _checked(field: str, op: str, value: Decimal, question: str) -> str:
    """Return the operator that the question states for this value.

    Raise ValueError for a value or a direction that the model changed or invented. The limit
    itself follows the wording: "over 50" excludes 50 and "at least 50" includes it.
    """
    items = stated_for(field, question)
    same = [item for item in items if stored(item.value) == value]
    if not same:
        # A count can stand next to another figure, as in "winds over 60 and any deaths".
        named = [item for item in items if item.counts] if field in COUNTS else items
        presence = _COUNT_PRESENCE if field in COUNTS else _PRESENCE
        units = {item.unit for item in stated(question)}
        other = units & _OTHER_UNITS.get(field, frozenset())
        if not named and not other and (op, value) in presence:
            return op
        raise ValueError(
            f"{field} {op} {value.normalize():f} is not in the question; copy the value and unit "
            "as written"
        )
    asked = {item.op for item in same}
    if op == "in" or len(asked) != 1 or None in asked or op in asked:
        return op
    [wanted] = asked
    if {op, wanted} in ({"gt", "gte"}, {"lt", "lte"}):
        return wanted
    raise ValueError(f"the question asks for {field} {wanted}, not {op}")


def resolve(connection: duckdb.DuckDBPyConnection, plan: Plan, question: str) -> Query:
    """Type every filter value against the schema and the dataset.

    Raise ValueError for a value that the planner must correct.
    """
    places = connection.execute("SELECT DISTINCT state, county FROM storm_reports").fetchall()
    known = {
        "state": {state.casefold(): state for state, _ in places},
        "county": {county.casefold(): county for _, county in places},
    }
    notes: list[str] = []

    def typed(field: str, raw: str | int | float) -> Any:
        text = str(raw).strip()
        if field in _LABELS:
            return _label(field, text)
        if field in known:
            short = re.sub(r"\s+(?:county|parish)$", "", text.casefold())
            match = known[field].get(text.casefold()) or known[field].get(short)
            if match is None:
                notes.append(f"No supplied report has the {field} “{text}”.")
            return match or text
        if field == "date":
            return dt.date.fromisoformat(text)
        if field == "time":
            return dt.time.fromisoformat(text)
        if field == "id":
            return text.upper()
        value = question_value(field, text, question)
        if value is None:
            raise NeedsClarification(
                f"The supplied rules give no size for “{text}”. "
                "Which hail diameter in inches do you mean?"
                if field == "hail_size_in"
                else f"The supplied rules cannot convert “{text}”. What is it in mph or knots?"
            )
        return stored(value)

    def condition(item: Filter) -> Condition:
        if item.value is None:
            return Condition(item.field, item.op, None)
        if isinstance(item.value, list):
            values = [typed(item.field, raw) for raw in item.value]
            if item.field in NUMERIC:
                for value in values:
                    _checked(item.field, "in", value, question)
            return Condition(item.field, item.op, values)
        value, op = typed(item.field, item.value), item.op
        if item.field in NUMERIC:
            op = _checked(item.field, op, value, question)
        return Condition(item.field, op, value)

    filters = [condition(item) for item in plan.filters]
    query = Query(plan, filters, [condition(item) for item in plan.percentage_of], notes)
    if not any(item.field in ("state", "id") for item in query.filters):
        for item in query.filters:
            states = sorted(s for s, c in places if (item.field, c) == ("county", item.value))
            if item.op == "eq" and len(states) > 1:
                notes.append(f"The county name {item.value} covers reports in {', '.join(states)}.")
    return query


# --- Compiler ----------------------------------------------------------------------------


def _predicate(item: Condition) -> Sql:
    if item.field == "damaged":
        if item.op in ("known", "unknown"):
            if item.op == "known":
                return "len(damaged) > 0", []
            # A report that denies damage is not silent about it.
            status = "coalesce(json_extract_string(field_status, '$.damaged'), '')"
            return f"len(damaged) = 0 AND {status} <> 'explicit_none'", []
        sql = (
            "CASE WHEN list_has_any(damaged, ?::VARCHAR[]) THEN true"
            " WHEN json_extract_string(field_status, '$.damaged') IN ('known', 'explicit_none')"
            " THEN false END"
        )
        wanted = item.value if isinstance(item.value, list) else [item.value]
        return (f"NOT ({sql})" if item.op == "ne" else sql), [wanted]
    if item.op in ("known", "unknown"):
        return f"{item.field} IS {'NOT ' if item.op == 'known' else ''}NULL", []
    if item.op == "in":
        return f"{item.field} IN ({', '.join('?' * len(item.value))})", list(item.value)
    return f"{item.field} {_COMPARISONS[item.op]} ?", [item.value]


def _all(conditions: Sequence[Condition]) -> Sql:
    parts = [_predicate(item) for item in conditions]
    sql = " AND ".join(f"({part})" for part, _ in parts) or "true"
    return sql, [value for _, bound in parts for value in bound]


def _metric(query: Query) -> Sql:
    """Return the per-report value. It is null exactly when the report has none."""
    if query.plan.operation == "percentage":
        return _all(query.percentage_of)
    if query.plan.metric == "damaged":
        return "CASE WHEN len(damaged) > 0 THEN array_to_string(damaged, ', ') END", []
    return query.plan.metric or "id", []


_AGGREGATES = {
    "count_reports": "count(m)",
    "count_known": "count(m)",
    "sum": "sum(m)",
    "average": "sum(m)",  # divided in Python, because avg returns a binary float
    "minimum": "min(m)",
    "maximum": "max(m)",
    "percentage": "count(*) FILTER (WHERE m)",
}


class _Row(NamedTuple):
    key: tuple
    matching: list[str]
    known: list[str]
    raw: Any
    extremes: list[str]  # minimum and maximum only: every report tied for it


def _aggregate(
    connection: duckdb.DuckDBPyConnection, query: Query, keys: Sequence[str]
) -> list[_Row]:
    operation = query.plan.operation
    where, where_values = _all(query.filters)
    metric, metric_values = _metric(query)
    named = "".join(f", {_KEYS.get(key, key)} AS k{n}" for n, key in enumerate(keys))
    columns = ", ".join(f"k{n}" for n in range(len(keys)))
    extreme = "false"
    if operation in ("minimum", "maximum"):
        partition = f"PARTITION BY {columns}" if keys else ""
        extreme = f"m = {_AGGREGATES[operation]} OVER ({partition})"
    rows = connection.execute(
        f"""
        WITH cohort AS (SELECT id, {metric} AS m{named} FROM storm_reports WHERE {where}),
        marked AS (SELECT *, {extreme} AS is_extreme FROM cohort)
        SELECT
            coalesce(list(id ORDER BY id), []),
            coalesce(list(id ORDER BY id) FILTER (WHERE m IS NOT NULL), []),
            {_AGGREGATES[operation]},
            coalesce(list(id ORDER BY id) FILTER (WHERE is_extreme), [])
            {", " + columns if keys else ""}
        FROM marked {"GROUP BY " + columns if keys else ""}
        """,
        [*metric_values, *where_values],
    ).fetchall()
    return [_Row(row[4:], *row[:4]) for row in rows]


# --- Execution ---------------------------------------------------------------------------


def _unresolved(
    connection: duckdb.DuckDBPyConnection,
    ids: Collection[str],
    conditions: Sequence[Condition],
    metric: str | None = None,
) -> list[str]:
    """Return the reports whose text may still hold a value that extraction did not settle.

    Only a value that is missed here counts: that of the metric, or of a condition that cannot
    be decided.
    """
    tests, bound = [], []
    for item in conditions:
        if item.field in EXTRACTED:
            sql, values = _predicate(item)
            tests.append(f"(({sql}) IS NULL AND {_unsettled(item.field)})")
            bound += values
    if metric in EXTRACTED:
        tests.append(_unsettled(metric))
    if not ids or not tests:
        return []
    rows = connection.execute(
        "SELECT id FROM storm_reports"
        f" WHERE ({' OR '.join(tests)}) AND id IN (SELECT unnest(?::VARCHAR[])) ORDER BY id",
        [*bound, list(ids)],
    ).fetchall()
    return [report_id for report_id, in rows]


def _unsettled(field: str) -> str:
    return (
        f"coalesce(json_extract_string(field_status, '$.{field}'), '')"
        " NOT IN ('known', 'not_stated', 'explicit_none')"
    )


def select_cohort(
    connection: duckdb.DuckDBPyConnection, conditions: Sequence[Condition]
) -> Cohort:
    where, bound = _all(conditions)
    rows = connection.execute(
        f"SELECT id, matched FROM (SELECT id, ({where}) AS matched FROM storm_reports)"
        " WHERE matched IS DISTINCT FROM false ORDER BY id",
        bound,
    ).fetchall()
    undetermined = [report_id for report_id, matched in rows if matched is None]
    unresolved = _unresolved(connection, undetermined, conditions)
    return Cohort(
        matching=[report_id for report_id, matched in rows if matched],
        undetermined=[*unresolved, *(i for i in undetermined if i not in unresolved)],
        unresolved=len(unresolved),
    )


def _finish(operation: str, raw: Any, matching: int, known: int) -> Any:
    """Turn the SQL aggregate into the value. Without known inputs there is none, not zero."""
    if operation in ("count_reports", "count_known"):
        return raw
    if not known:
        return None
    if operation == "average":
        return Decimal(raw) / known
    if operation == "percentage":
        # Narratives rarely state that something did not happen, so a share of the known
        # reports alone would overstate it.
        return Decimal(100 * raw) / matching
    return raw


def _top(plan: Plan, items: list[Any]) -> tuple[list[Any], bool]:
    """Sort by value and keep every item tied with the last one inside the limit."""
    if not plan.sort:
        return items, False
    known = [item for item in items if item.value is not None]
    ranked = sorted(known, key=lambda item: item.value, reverse=plan.sort == "desc")
    if plan.limit is None:
        return ranked + [item for item in items if item.value is None], False
    if len(ranked) <= plan.limit:
        return ranked, False
    cutoff = ranked[plan.limit - 1].value
    kept = ranked[: plan.limit] + [i for i in ranked[plan.limit :] if i.value == cutoff]
    return kept, len(kept) > plan.limit


def group_keys(plan: Plan) -> list[str]:
    """Add the state to a county grouping, since counties in different states share names."""
    if "county" in plan.group_by and "state" not in plan.group_by:
        return ["state", *plan.group_by]
    return list(plan.group_by)


def _groups(
    connection: duckdb.DuckDBPyConnection, query: Query
) -> tuple[list[Group], dict[tuple, list[str]], int]:
    """Return the groups, the reports that each one is about, and how many have no key."""
    keys = group_keys(query.plan)
    groups, about, lost = [], {}, set()
    for row in _aggregate(connection, query, keys):
        if None in row.key:
            lost.update(row.matching)
            continue
        # "Which state had the highest" asks about the state. Without a limit, the question is
        # about the extreme of each group.
        about[row.key] = row.matching if query.plan.limit else row.extremes or row.matching
        groups.append(
            Group(
                key=dict(zip(keys, row.key, strict=True)),
                value=_finish(
                    query.plan.operation, row.raw, len(row.matching), len(row.known)
                ),
                matching_reports=len(row.matching),
                known_reports=len(row.known),
                satisfying_reports=row.raw if query.plan.operation == "percentage" else None,
                contributing_report_ids=row.extremes or row.known,
            )
        )
    groups.sort(key=lambda group: list(group.key.values()))
    return groups, about, len(lost)


def _list(connection: duckdb.DuckDBPyConnection, query: Query) -> list[ReportValue]:
    where, bound = _all(query.filters)
    metric, _ = _metric(query)
    rows = connection.execute(
        f"SELECT id, {metric} FROM storm_reports WHERE {where} ORDER BY id", bound
    ).fetchall()
    return [ReportValue(report_id=report_id, value=value) for report_id, value in rows]


def execute(connection: duckdb.DuckDBPyConnection, query: Query) -> Result:
    """Calculate over the full cohort, and keep coverage, ties and contributor IDs."""
    plan = query.plan
    cohort = select_cohort(connection, query.filters)
    value, satisfying, ungrouped, tied = None, None, 0, False
    groups: list[Group] = []
    reports: list[ReportValue] = []

    if plan.operation == "list_reports":
        reports = _list(connection, query)
        known = [row.report_id for row in reports if row.value is not None]
        reports, tied = _top(plan, reports)
        contributing = [row.report_id for row in reports if row.value is not None]
        described = contributing
    else:
        [total] = _aggregate(connection, query, [])
        known = total.known
        if plan.operation == "percentage":
            satisfying = total.raw
        if plan.group_by:
            groups, about, ungrouped = _groups(connection, query)
            groups, tied = _top(plan, groups)
            contributing = sorted({i for g in groups for i in g.contributing_report_ids})
            described = sorted({i for g in groups for i in about[tuple(g.key.values())]})
        else:
            value = _finish(plan.operation, total.raw, len(total.matching), len(known))
            contributing = total.extremes or known
            described = total.extremes or total.matching

    missing = sorted(set(cohort.matching) - set(known))
    return Result(
        cohort=cohort,
        contributing=contributing,
        described=described,
        computed=Computed(
            operation=plan.operation,
            metric=plan.metric,
            unit=_unit(plan),
            value=value,
            matching_reports=len(cohort.matching),
            known_reports=len(known),
            missing_reports=len(missing),
            undetermined_reports=len(cohort.undetermined),
            satisfying_reports=satisfying,
            groups=groups,
            reports=reports,
        ),
        unresolved=len(_unresolved(connection, missing, query.percentage_of, plan.metric)),
        ungrouped=ungrouped,
        tied=tied,
    )


def _unit(plan: Plan) -> str | None:
    if plan.operation in ("count_reports", "count_known"):
        return "reports"
    if plan.operation == "percentage":
        return "percent"
    return UNITS.get(plan.metric or "")
