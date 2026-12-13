"""Interpret one question as a validated plan, with at most one repair."""

import json
import re
from pathlib import Path
from typing import get_args

import duckdb
from pydantic import ValidationError

from backend.analytics.engine import Query, resolve
from backend.ingestion.extract import Provider
from backend.ingestion.normalize import HAIL_NAMES, quantities
from backend.schemas.plan import NUMERIC, Plan
from backend.schemas.storm import DamagedAsset, EventType

PROMPT = (Path(__file__).resolve().parents[2] / "prompts" / "planner.md").read_text("utf-8")
SCHEMA = Plan.model_json_schema()
MAX_ATTEMPTS = 2


class PlanError(RuntimeError):
    """The model returned no valid plan. This says nothing about the reports."""


def _prompt(connection: duckdb.DuckDBPyConnection) -> tuple[str, list[str]]:
    """Return the prompt for this dataset, and the states that it names."""
    first, last, states = connection.execute(
        "SELECT min(date), max(date), list(DISTINCT state ORDER BY state) FROM storm_reports"
    ).fetchone()
    prompt = PROMPT
    for name, text in {
        "first_date": str(first),
        "last_date": str(last),
        "states": ", ".join(states),
        "event_types": ", ".join(get_args(EventType)),
        "assets": ", ".join(get_args(DamagedAsset)),
    }.items():
        prompt = prompt.replace(f"{{{name}}}", text)
    return prompt, states


# Only code may compare reports. The model sees a ranked sample, not all of them.
COMPARISON = re.compile(
    r"\b(?:how many|average|total|percentage|highest|largest|biggest|strongest|fastest|deadliest"
    r"|costliest|lowest|smallest|weakest)\b",
    re.I,
)
_MONTHS = "January February March April June July August September October November December"
_PERIOD = re.compile(rf"\b(?:{'|'.join(_MONTHS.split())}|[Ii]n May|May \d+|20\d\d)\b")


def _check_conditions(query: Query, question: str, states: list[str]) -> None:
    """Refuse a plan that ignores a condition which the question plainly states.

    Without this, a dropped filter gives a confident answer about the wrong reports.
    """
    plan = query.plan
    if plan.route not in ("analytical", "hybrid", "retrieval"):
        return
    if plan.route == "retrieval" and COMPARISON.search(question):
        raise ValueError(
            "a text search cannot count, total, average or find an extreme; use analytical, or "
            "hybrid to describe the result too, or unsupported if the detail is not a field"
        )
    items = [*query.filters, *query.percentage_of]
    fields = {item.field for item in items}
    named = " ".join(str(item.value) for item in items).casefold()
    missing = [
        state
        for state in states
        if re.search(rf"(?<!West )\b{re.escape(state)}\b", question, re.I)
        and state.casefold() not in named
    ]
    missing += [
        report_id
        for report_id in re.findall(r"\bSD-\d+\b", question, re.I)
        if report_id.casefold() not in named
    ]
    if (period := _PERIOD.search(question)) and "date" not in fields:
        missing.append(period[0])
    if plan.route != "retrieval" and not fields & NUMERIC:
        units = {"mph", "knots", "inches", "dollars"}
        missing += [f"{n} {unit}" for n, unit in quantities(question) if unit in units]
        missing += HAIL_NAMES.findall(question)
    if missing:
        raise ValueError(
            f"the question states {', '.join(missing)}, but no filter uses it; add the filter"
        )


def describe_problem(error: ValueError) -> str:
    if not isinstance(error, ValidationError):
        return str(error)
    return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()[:10])


def make_query(
    question: str, connection: duckdb.DuckDBPyConnection, provider: Provider
) -> Query:
    """Return a query that the engine can run, or raise PlanError.

    ProviderError and NeedsClarification pass through.
    """
    prompt, states = _prompt(connection)
    messages = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": f"Question: {question}"},
    ]
    problem = ""
    for _ in range(MAX_ATTEMPTS):
        reply = provider.chat(messages, SCHEMA)
        try:
            query = resolve(connection, Plan.model_validate(json.loads(reply)), question)
            _check_conditions(query, question, states)
            return query
        except ValueError as error:
            problem = describe_problem(error)
        messages += [
            {"role": "assistant", "content": reply},
            {
                "role": "user",
                "content": f"The plan is not valid: {problem}\n"
                "Return the complete corrected plan for the same question.",
            },
        ]
    raise PlanError(f"no valid plan: {problem}")
