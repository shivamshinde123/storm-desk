"""Interpret one question as a validated plan, with at most one repair."""

import json
from pathlib import Path
from typing import get_args

import duckdb
from pydantic import ValidationError

from backend.analytics.engine import Query, resolve
from backend.ingestion.extract import Provider
from backend.ingestion.normalize import question_problem
from backend.schemas.plan import NUMERIC, Plan
from backend.schemas.storm import DamagedAsset, EventType

PROMPT = (Path(__file__).resolve().parents[2] / "prompts" / "planner.md").read_text("utf-8")
SCHEMA = Plan.model_json_schema()
MAX_ATTEMPTS = 2


class PlanError(RuntimeError):
    """The model returned no valid plan. This says nothing about the reports."""


def _prompt(connection: duckdb.DuckDBPyConnection) -> str:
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
    return prompt


def _check_values(plan: Plan, question: str) -> None:
    for item in (*plan.filters, *plan.percentage_of):
        if item.field in NUMERIC and item.value is not None:
            for raw in item.value if isinstance(item.value, list) else [item.value]:
                if problem := question_problem(item.field, str(raw), question):
                    raise ValueError(f"filter {item.field}: {problem}")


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
    messages = [
        {"role": "system", "content": _prompt(connection)},
        {"role": "user", "content": f"Question: {question}"},
    ]
    problem = ""
    for _ in range(MAX_ATTEMPTS):
        reply = provider.chat(messages, SCHEMA)
        try:
            plan = Plan.model_validate(json.loads(reply))
            _check_values(plan, question)
            return resolve(connection, plan)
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
