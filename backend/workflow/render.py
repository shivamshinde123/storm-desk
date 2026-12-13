"""Plain-language templates for calculated results. No model writes these numbers."""

import datetime as dt
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from backend.analytics.engine import Cohort, Condition, Query, Result
from backend.schemas.answer import Group
from backend.schemas.plan import COUNTS, EXTRACTED

NAMES = {
    "id": "report ID",
    "event_type": "event type",
    "property_damage_usd": "property damage",
    "hail_size_in": "hail size",
    "wind_speed_mph": "wind speed",
    "tornado_rating": "tornado rating",
    "damaged": "damaged assets",
}
_OPERATORS = {
    "eq": "is",
    "ne": "is not",
    "gt": "is above",
    "gte": "is at least",
    "lt": "is below",
    "lte": "is at most",
    "in": "is",
}
_DATE_OPERATORS = {"gt": "is after", "gte": "is on or after", "lt": "is before"}
_ORDER = {"desc": ", highest first", "asc": ", lowest first", None: ""}
_MAX_LISTED = 20

UNSUPPORTED = {
    "not_in_reports": "The supplied storm reports do not contain this information.",
    "prediction": "The supplied reports describe past events only. They cannot support a "
    "prediction.",
    "distinct_storms": "The supplied data counts reports, and several reports can describe the "
    "same storm. The number of separate storms cannot be established from it.",
    "unmodeled_calculation": "The app cannot calculate with this detail. Some reports may "
    "mention it, so you can ask for a description instead.",
}


def name(field: str | None) -> str:
    return NAMES.get(field or "", field or "")


def show(value: Any, field: str | None = None) -> str:
    """Format a value with its unit. Rounding happens only here."""
    if value is None:
        return "not reported"
    if isinstance(value, dt.time):
        return value.strftime("%H:%M")
    if isinstance(value, Decimal):
        text = f"{value.quantize(Decimal('0.01'), ROUND_HALF_UP):,f}"
        value = text.removesuffix(".00")
        if field != "property_damage_usd" and "." in value:
            value = value.rstrip("0")
    elif isinstance(value, int):
        value = f"{value:,}"
    if field == "property_damage_usd":
        return f"${value}"
    unit = {"hail_size_in": " inches", "wind_speed_mph": " mph"}.get(field or "", "")
    return f"{value} inch" if (value, unit) == ("1", " inches") else f"{value}{unit}"


def reports(count: int) -> str:
    return f"{count:,} report{'' if count == 1 else 's'}"


def _ids(ids: Sequence[str]) -> str:
    more = len(ids) - _MAX_LISTED
    return ", ".join(ids[:_MAX_LISTED]) + (f" and {more} more in the table" if more > 0 else "")


def _condition(item: Condition) -> str:
    field = name(item.field)
    if item.op in ("known", "unknown"):
        verb = "have" if item.field in COUNTS | {"damaged"} else "has"
        return f"{field} {verb} {'a' if item.op == 'known' else 'no'} known value"
    values = item.value if item.op == "in" else [item.value]
    shown = " or ".join(show(value, item.field) for value in values)
    if item.field == "damaged":
        return f"{field} {'do not ' if item.op == 'ne' else ''}include {shown}"
    if item.field in ("date", "time") and item.op in _DATE_OPERATORS:
        return f"{field} {_DATE_OPERATORS[item.op]} {shown}"
    operator = _OPERATORS[item.op]
    if item.field in COUNTS:
        operator = operator.replace("is", "are", 1)
    return f"{field} {operator} {shown}"


def conditions(items: Sequence[Condition]) -> str:
    return " and ".join(map(_condition, items))


def scope(query: Query) -> str:
    """Show how the question was read, so that a wrong filter is visible."""
    shown = conditions(query.filters)
    return f"Filters: {shown}." if shown else "Covers all supplied reports."


def _list(query: Query, result: Result) -> str:
    shown, metric = result.computed.reports, query.plan.metric
    if not metric:
        matches = "matches" if len(shown) == 1 else "match"
        return f"{reports(len(shown))} {matches}: {_ids([row.report_id for row in shown])}"
    if not result.computed.known_reports:
        return f"The matching reports do not state {name(metric)}."
    lines = [f"- {row.report_id}: {show(row.value, metric)}" for row in shown[:_MAX_LISTED]]
    if len(shown) > _MAX_LISTED:
        lines.append(f"- {len(shown) - _MAX_LISTED} more in the table")
    title = f"{name(metric).capitalize()} by report{_ORDER[query.plan.sort]}:"
    return "\n".join([title, *lines])


def _single(query: Query, result: Result) -> str:
    plan, computed = query.plan, result.computed
    matching, known = reports(computed.matching_reports), reports(computed.known_reports)
    metric = name(plan.metric)
    if plan.operation == "count_reports":
        return f"{matching} {'matches' if computed.matching_reports == 1 else 'match'}."
    if plan.operation == "count_known":
        return f"{computed.known_reports:,} of {matching} state {metric}."
    if computed.value is None:
        what = metric or f"whether {conditions(query.percentage_of)}"
        return f"The matching reports do not state {what}."
    value = show(computed.value, plan.metric)
    if plan.operation == "percentage":
        return (
            f"{value}%: {computed.satisfying_reports:,} of {matching} "
            f"{'is' if computed.satisfying_reports == 1 else 'are'} known to meet the condition "
            f"({conditions(query.percentage_of)})."
        )
    if plan.operation == "sum":
        what = "in property damage" if plan.metric == "property_damage_usd" else metric
        return f"The stated total is {value} {what}, from {computed.known_reports:,} of {matching}."
    if plan.operation == "average":
        what = f"number of {metric}" if plan.metric in COUNTS else metric
        verb = "states" if computed.known_reports == 1 else "state"
        return f"The average {what} is {value}, over the {known} that {verb} it."
    words = ("latest", "earliest") if plan.metric in ("date", "time") else ("highest", "lowest")
    extreme = words[plan.operation == "minimum"]
    winners = result.contributing
    where = f"in {winners[0]}" if len(winners) == 1 else f"tied in {_ids(winners)}"
    return f"The {extreme} reported {metric} is {value}, {where}."


def _grouped(query: Query, result: Result) -> str:
    plan = query.plan
    metric = name(plan.metric)
    counted = plan.operation in ("count_reports", "count_known")
    measure = {
        "count_reports": "Number of reports",
        "count_known": f"Number of reports that state {metric}",
        "sum": f"Stated total of {metric}",
        "average": f"Average {metric}",
        "minimum": f"Lowest {metric}",
        "maximum": f"Highest {metric}",
        "percentage": f"Percentage of reports where {conditions(query.percentage_of)}",
    }[plan.operation]

    def line(group: Group) -> str:
        value = show(group.value, None if counted else plan.metric)
        text = f"- {', '.join(group.key.values())}: {value}"
        if counted:
            return text
        known = f"{group.known_reports} of {reports(group.matching_reports)} known"
        if plan.operation != "percentage" or group.value is None:
            return f"{text} ({known})"
        yes = f"{group.satisfying_reports} of {reports(group.matching_reports)}"
        return f"{text}% ({yes}, {group.known_reports} could be checked)"

    title = f"{measure} by {' and '.join(map(name, plan.group_by))}{_ORDER[plan.sort]}:"
    return "\n".join([title, *map(line, result.computed.groups)])


def answer(query: Query, result: Result) -> str:
    if not result.cohort.matching:
        headline = "No supplied reports are known to match."
    elif query.plan.operation == "list_reports":
        headline = _list(query, result)
    elif not query.plan.group_by:
        headline = _single(query, result)
    elif result.computed.groups:
        headline = _grouped(query, result)
    else:
        headline = "The matching reports do not state enough to compare these groups."
    return f"{headline}\n{scope(query)}"


def _incomplete(count: int) -> str:
    if not count:
        return ""
    return (
        f" For {count:,} of them, extraction was incomplete or its status is unknown, so the text "
        "may still hold a value."
    )


def undetermined(query: Query, cohort: Cohort, searched: bool = False) -> list[str]:
    """Disclose reports that a filter cannot decide, because a value is missing."""
    if not cohort.undetermined:
        return []
    fields = dict.fromkeys(name(i.field) for i in query.filters if i.field in EXTRACTED)
    if searched:
        return [
            f"{reports(len(cohort.undetermined))} without a known {' or '.join(fields)} were "
            "searched too, so check that the cited ones fit the question."
        ]
    return [
        f"{reports(len(cohort.undetermined))} could not be checked and were left out, because no "
        f"usable {' or '.join(fields)} was found.{_incomplete(cohort.unresolved)}"
    ]


def limitations(query: Query, result: Result) -> list[str]:
    """Explain what a calculated result leaves out."""
    plan, computed = query.plan, result.computed
    notes = undetermined(query, result.cohort)
    if missing := computed.missing_reports:
        missed = f"{missing:,} of {reports(computed.matching_reports)}"
        if plan.operation == "percentage" and plan.group_by:
            notes.append(
                f"{missed} could not be checked for the condition, so the true shares can be "
                f"higher.{_incomplete(result.unresolved)}"
            )
        elif plan.operation == "percentage":
            among = ""
            if known := computed.known_reports:
                share = show(Decimal(100 * computed.satisfying_reports) / known)
                among = f" Among the {known:,} that could be checked, the share is {share}%."
            notes.append(
                f"{missed} could not be checked for the condition, so the true share can be "
                f"higher.{among}{_incomplete(result.unresolved)}"
            )
        else:
            notes.append(
                f"No usable value for {name(plan.metric)} was found in {missed}. Missing does not "
                f"mean zero.{_incomplete(result.unresolved)}"
            )
    if result.ungrouped:
        notes.append(f"{reports(result.ungrouped)} without a known group are not shown.")
    if "damaged" in plan.group_by:
        notes.append("A report with several damaged assets is counted once for each of them.")
    if result.tied:
        notes.append("Entries tied with the last place are included, so there are more than asked.")
    if plan.operation == "sum" and computed.known_reports:
        notes.append("Several reports can describe one storm, so a total can count it twice.")
    if plan.operation == "average" and plan.metric in ("wind_speed_mph", "hail_size_in"):
        notes.append("The average uses the highest stated value in each report.")
    return notes
