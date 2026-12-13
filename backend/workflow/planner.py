"""Interpret one question as a validated plan, with at most one repair."""

import datetime as dt
import json
from pathlib import Path
from typing import get_args

import duckdb
from pydantic import ValidationError

from backend.analytics.engine import Query, resolve
from backend.ingestion.extract import Provider
from backend.schemas.plan import Plan
from backend.schemas.storm import DamagedAsset, EventType
from backend.workflow.checks import check_conditions

PROMPT = (Path(__file__).resolve().parents[2] / "prompts" / "planner.md").read_text("utf-8")
SCHEMA = Plan.model_json_schema()
MAX_ATTEMPTS = 2


class PlanError(RuntimeError):
    """The model returned no valid plan. This says nothing about the reports."""


def _prompt(connection: duckdb.DuckDBPyConnection) -> tuple[str, dt.date, dt.date]:
    """Return the prompt for this dataset, and its first and last day."""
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
    return prompt, first, last


def describe_problem(error: Exception) -> str:
    if not isinstance(error, ValidationError):
        return str(error)
    return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()[:10])


def make_query(
    question: str, connection: duckdb.DuckDBPyConnection, provider: Provider
) -> Query:
    """Return a query that the engine can run, or raise PlanError.

    ProviderError and NeedsClarification pass through.
    """
    prompt, first, last = _prompt(connection)
    messages = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": f"Question: {question}"},
    ]
    problem = ""
    for _ in range(MAX_ATTEMPTS):
        reply = provider.chat(messages, SCHEMA)
        try:
            query = resolve(connection, Plan.model_validate(json.loads(reply)), question)
            check_conditions(query, question, first, last)
            return query
        except (ValueError, ArithmeticError) as error:  # a figure can be too large to store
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
