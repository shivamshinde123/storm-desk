"""Answer one question from the prepared data.

Try it: uv run python -m backend.workflow.ask "How many reports are from Texas?" "And Ohio?"
"""

import argparse
import json
import logging
import re
import sys
import time
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any, NamedTuple

import duckdb

from backend import store
from backend.analytics import engine
from backend.analytics.engine import NeedsClarification, Query, Result
from backend.ingestion.extract import Provider
from backend.ingestion.normalize import quote_problem
from backend.llm.ollama import ProviderError
from backend.llm.provider import from_env
from backend.retrieval import semantic
from backend.schemas.answer import Answer, Evidence, MapPoint
from backend.schemas.api import MAX_TURNS, Turn
from backend.schemas.plan import EXTRACTED, Claim, Claims
from backend.workflow import render
from backend.workflow.followup import standalone
from backend.workflow.planner import PlanError, describe_problem, make_query

PROMPT = (Path(__file__).resolve().parents[2] / "prompts" / "synthesis.md").read_text("utf-8")
SCHEMA = Claims.model_json_schema()
TOP_K = 10
PLOTTABLE = "lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180"
# About 2,000 tokens, so that the reports, one repair and both replies fit the model context.
# The longest supplied narrative has 4,495 characters.
MAX_CHARACTERS = 8000
MAX_MISSING = 150  # characters of the part of the question that the passages leave open

# These need no model, and a search for them would say that the reports lack something.
_SMALL_TALK = re.compile(
    r"(?:(?:thanks?|thank you|thx|ok|okay|great|cool|nice|good|perfect|got it|hi|hello|hey|bye"
    r"|goodbye|so much|a lot|very much)[\s,.!]*)+",
    re.I,
)
HINT = (
    "Ask a question about the storm reports, for example: Which state has the most tornado reports?"
)

log = logging.getLogger(__name__)


class EvidenceError(RuntimeError):
    """A result or an explanation has no valid evidence, so it must not be shown."""


# --- Evidence for calculated results -----------------------------------------------------


def _fields(query: Query) -> dict[str, set[str] | None]:
    """Return the fields that a result rests on. For `damaged`, also the assets in question."""
    asked = [*query.filters, *query.percentage_of]
    key_fields = ["date" if key == "month" else key for key in engine.group_keys(query.plan)]
    shown = [*key_fields, *([query.plan.metric] if query.plan.metric else [])]
    fields = dict.fromkeys([*(i.field for i in asked if i.op != "unknown"), *shown])
    named = [item for item in asked if item.field == "damaged"]
    if "damaged" not in shown and named and all(item.op in ("eq", "in") for item in named):
        fields["damaged"] = {
            asset
            for item in named
            for asset in (item.value if item.op == "in" else [item.value])
        }
    return fields or {"id": None}


def _evidence(
    connection: duckdb.DuckDBPyConnection, query: Query, ids: Sequence[str]
) -> list[Evidence]:
    """Cite every contributor for each field that the result rests on."""
    fields = _fields(query)
    sources = []
    for report_id, text, stored in connection.execute(
        "SELECT id, original_text, field_evidence FROM storm_reports"
        " WHERE id IN (SELECT unnest(?::VARCHAR[])) ORDER BY id",
        [list(ids)],
    ).fetchall():
        evidence = json.loads(stored)
        for field, assets in fields.items():
            if field not in EXTRACTED:
                sources.append(
                    Evidence(
                        report_id=report_id,
                        field_or_claim=field,
                        quote=None,
                        evidence_kind="metadata",
                    )
                )
                continue
            if field == "damaged":
                items = evidence["damaged"]
                quotes = [i["quote"] for i in items if assets is None or i["value"] in assets]
                if not quotes and "no_damage" in evidence:
                    quotes = [evidence["no_damage"]]
            else:
                quotes = [evidence[field]] if evidence[field] else []
            # One false condition settles a percentage, so its other fields can be unknown.
            required = not query.percentage_of
            if (required and not quotes) or any(quote not in text for quote in quotes):
                raise EvidenceError(f"{report_id}: no exact quote supports {field}")
            sources += [
                Evidence(
                    report_id=report_id,
                    field_or_claim=field,
                    quote=quote,
                    evidence_kind="narrative",
                )
                for quote in dict.fromkeys(quotes)
            ]
    return sources


def _map_points(connection: duckdb.DuckDBPyConnection, ids: Sequence[str]) -> list[MapPoint]:
    rows = connection.execute(
        "SELECT id, lat, lon FROM storm_reports WHERE id IN (SELECT unnest(?::VARCHAR[]))"
        f" AND {PLOTTABLE} ORDER BY id",
        [list(ids)],
    ).fetchall()
    return [MapPoint(report_id=i, lat=lat, lon=lon) for i, lat, lon in rows]


# --- Reading narratives ------------------------------------------------------------------


class Reading(NamedTuple):
    read: list[str]  # the reports that the model was given, best first
    claims: list[Claim]
    dropped: int  # claims that failed the checks
    failure: RuntimeError | None  # why there is no checked reply
    missing: str | None = None  # words of the question that no passage answers


# A period after one of these does not end the sentence.
_SENTENCE_END = re.compile(
    r"(?<=[.!?])(?<!\b[A-Z]\.)(?<!\b(?:St|Mt|Ft|Dr|Mr|Rd|Co|No|Jr)\.)(?<!\b(?:Mrs|Ave|Hwy)\.)"
    r"[\"”')]*\s+(?=[A-Z0-9\"“'(])|\n\s*\n"
)


def passage(claim: Claim, narratives: dict[str, str]) -> str:
    """Return the full sentences around the quote, or raise ValueError if it is not in the report.

    The answer shows these sentences and no words of the model, only words of the question. Text
    checks cannot prove that a paraphrase keeps the meaning, and a part of a sentence can lose its
    "no".
    """
    if claim.report_id not in narratives:
        raise ValueError(f"{claim.report_id!r} is not one of the given reports")
    text = narratives[claim.report_id]
    if problem := quote_problem(text, claim.quote):
        raise ValueError(f"{claim.report_id} {claim.quote!r}: {problem}")
    quote = claim.quote.strip()
    start = text.index(quote)
    ends = [0, *(match.end() for match in _SENTENCE_END.finditer(text)), len(text)]
    first = max(end for end in ends if end <= start)
    last = min(end for end in ends if end >= start + len(quote))
    return text[first:last].strip()


def _checked(claims: Sequence[Claim], narratives: dict[str, str]) -> tuple[list[Claim], list[str]]:
    """Return the passages without repeats, and the problems of the quotes that failed."""
    valid, problems = {}, []
    for claim in claims:
        try:
            text = passage(claim, narratives)
        except ValueError as error:
            problems.append(str(error))
        else:
            valid[claim.report_id, text] = Claim(report_id=claim.report_id, quote=text)
    return list(valid.values()), problems


def _read(
    question: str, ids: Sequence[str], connection: duckdb.DuckDBPyConnection, provider: Provider
) -> Reading:
    """Ask the model which passages answer the question, in the first of these reports that fit."""
    rows = connection.execute(
        "SELECT id, original_text, state, county, date FROM storm_reports"
        " WHERE id IN (SELECT unnest(?::VARCHAR[]))",
        [list(ids)],
    ).fetchall()
    reports = {row[0]: row for row in rows}
    narratives: dict[str, str] = {}
    opened = []
    for report_id in ids:
        _, text, state, county, date = reports[report_id]
        if sum(map(len, narratives.values())) + len(text) > MAX_CHARACTERS:
            break
        narratives[report_id] = text
        opened.append(
            f'<report id="{report_id}" state="{state}" county="{county}" date="{date}">\n'
            f"{text}\n</report>"
        )
    read = list(narratives)
    messages = [
        {"role": "system", "content": PROMPT},
        {"role": "user", "content": "\n".join(opened) + f"\n\nQuestion: {question}"},
    ]
    dropped = 0
    for _ in range(2):  # the first call and at most one repair
        try:
            reply = provider.chat(messages, SCHEMA)
        except ProviderError as error:
            log.warning("the explanation failed: %s", error)
            return Reading(read, [], dropped, error)
        try:
            data = json.loads(reply)
            if isinstance(data, dict) and not isinstance(data.get("missing"), str):
                data["missing"] = None  # the quotes are still good without it
            parsed = Claims.model_validate(data)
        except ValueError as error:
            found = [describe_problem(error)]
        else:
            valid, found = _checked(parsed.claims, narratives)
            # An empty list means "not described" only at first. After a failed check it may
            # just be the model giving up on its quotes, which is not evidence of absence.
            if valid or not (found or dropped):
                return Reading(read, valid, len(found), None, parsed.missing)
            dropped = len(found)
        messages += [
            {"role": "assistant", "content": reply},
            {
                "role": "user",
                "content": "These checks failed:\n"
                + "".join(f"- {problem}\n" for problem in found[:10])
                + "Return the complete corrected JSON object.",
            },
        ]
    return Reading(read, [], dropped, EvidenceError("no quote passed the evidence checks"))


def _gap(missing: str | None, typed: str) -> str | None:
    """Return the whole words that the user typed and the passages leave open, or None.

    Anything else would be words of the model, or of a rewritten follow-up, which can state a
    fact that no quote shows.
    """
    words = " ".join((missing or "").split()).strip(" .,;:!?\"'“”")
    plain = " ".join(typed.split())
    if not words or len(words) > MAX_MISSING or len(words) >= len(plain.rstrip("?.! ")):
        return None
    # "t the bridge" is not a whole word of "didn't the bridge", nor "flooding" of "non-flooding".
    pattern = r"(?<![\w'’\u2010\u2011-])" + r"\s+".join(map(re.escape, words.split()))
    pattern += r"(?![\w'’\u2010\u2011-])"
    match = re.search(pattern, plain, re.I)
    return match[0] if match else None


def _passages(claims: Sequence[Claim], gap: str | None = None) -> str:
    """Return the quoted passages, and the words of the question that they leave open."""
    text = "\n".join(f"- {claim.report_id}: “{' '.join(claim.quote.split())}”" for claim in claims)
    return f"{text}\nThe passages above do not answer: “{gap}”." if gap else text


def _claim_evidence(claims: Sequence[Claim]) -> list[Evidence]:
    return [
        Evidence(
            report_id=claim.report_id,
            field_or_claim="description",
            quote=claim.quote,
            evidence_kind="narrative",
        )
        for claim in claims
    ]


def _dropped_note(reading: Reading) -> list[str]:
    if not reading.claims or not reading.dropped:
        return []
    return [f"{reading.dropped} quotes were left out because the reports do not contain them."]


def _rank(
    prepared: store.Prepared,
    connection: duckdb.DuckDBPyConnection,
    provider: Provider,
    query: str,
    eligible: Sequence[str],
) -> tuple[list[str], list[str], list[str]]:
    """Return the search hits, the reports to read, and notes for the user.

    A search can miss a relevant report. So a small cohort is read whole, and a search
    without any hit still reads some reports.
    """
    notes = []
    hits = [hit.report_id for hit in prepared.index.search(query, eligible, TOP_K)]
    model = prepared.manifest.embedding_model
    if model or provider.embedding_model:
        try:
            near = semantic.search(connection, provider, model, query, eligible, TOP_K)
        except ProviderError as error:
            log.warning("the search by meaning failed: %s", error)
            notes = [
                "The search by meaning was unavailable, so reports were matched by words."
            ]
        else:
            hits = semantic.fuse(hits, near)[:TOP_K]
    if hits and len(eligible) > TOP_K:
        return hits, hits, notes
    return hits, [*hits, *(i for i in eligible if i not in set(hits))][:TOP_K], notes


# --- Routes ------------------------------------------------------------------------------


def _retrieve(
    question: str,
    query: Query,
    connection: duckdb.DuckDBPyConnection,
    prepared: store.Prepared,
    provider: Provider,
    typed: str,
) -> dict[str, Any]:
    """`typed` is what the user wrote, which differs from `question` for a follow-up."""
    cohort = engine.select_cohort(connection, query.filters)
    # Reading the text can settle what extraction left open, so keep those reports in.
    eligible = sorted([*cohort.matching, *cohort.undetermined])
    notes = render.undetermined(query, cohort, searched=True)
    if not eligible:
        return {
            "status": "unanswerable",
            "answer": f"No supplied reports are known to match.\n{render.scope(query)}",
            "match_scope": "ranked",
            "limitations": notes,
        }
    text = query.plan.retrieval_query or question
    hits, candidates, search_notes = _rank(prepared, connection, provider, text, eligible)
    reading = _read(question, candidates, connection, provider)
    if reading.failure:
        raise reading.failure  # a ranked list alone does not answer the question
    contributing = list(dict.fromkeys(claim.report_id for claim in reading.claims))
    read_all = len(reading.read) == len(eligible)
    if not read_all:
        notes += search_notes
        notes.append(
            f"This uses {len(reading.read)} of {render.reports(len(eligible))}, chosen by a "
            "ranked search. Other relevant reports may exist."
        )
    if reading.claims:
        gap = _gap(reading.missing, typed)
        status = "partially_answerable" if gap else "answerable"
        answer = f"The reports say:\n{_passages(reading.claims, gap)}"
        notes += _dropped_note(reading)
    else:
        status = "unanswerable"
        which = "eligible reports" if read_all else "reports that were read"
        answer = f"The {which} do not describe this."
    return {
        "status": status,
        "answer": f"{answer}\n{render.scope(query)}",
        "sources": _claim_evidence(reading.claims),
        "eligible_report_ids": eligible,
        "matching_report_ids": list(dict.fromkeys([*hits, *contributing])),
        "contributing_report_ids": contributing,
        "match_scope": "ranked",
        "limitations": notes,
    }


def _status(query: Query, result: Result) -> str:
    plan, computed = query.plan, result.computed
    if not computed.matching_reports:
        # Zero is a valid count and an empty list is a valid list. Other values need a report.
        if plan.operation not in ("count_reports", "count_known", "list_reports"):
            return "unanswerable"
        # With unchecked reports, zero known matches does not show that there are none.
        return "partially_answerable" if computed.undetermined_reports else "answerable"
    if plan.group_by and not computed.groups:
        return "unanswerable"
    if plan.operation != "count_known" and not computed.known_reports:
        return "unanswerable"
    missing = 0 if plan.operation == "count_known" else computed.missing_reports
    incomplete = missing or computed.undetermined_reports or result.ungrouped
    return "partially_answerable" if plan.complete and incomplete else "answerable"


def _analyze(
    question: str,
    query: Query,
    connection: duckdb.DuckDBPyConnection,
    prepared: store.Prepared,
    provider: Provider,
) -> dict[str, Any]:
    result = engine.execute(connection, query)
    matching, contributing = result.cohort.matching, result.contributing
    if not set(contributing) <= set(matching):
        raise EvidenceError("a contributing report is outside the matching reports")
    status = _status(query, result)
    answer = render.answer(query, result)
    notes = render.limitations(query, result)
    sources = _evidence(connection, query, contributing)

    if query.plan.route == "hybrid" and contributing:
        # Read only the reports that the result is about, never the whole dataset. For a
        # winning state, these include its reports without a value for the metric.
        described = result.described
        text = query.plan.retrieval_query or question
        _, candidates, search_notes = _rank(prepared, connection, provider, text, described)
        if query.plan.operation in ("minimum", "maximum"):
            # The report that holds the result comes first, whatever the search ranks higher.
            candidates = list(dict.fromkeys([*result.contributing, *candidates]))[:TOP_K]
        # Otherwise a small model quotes the calculated value again and skips the description.
        task = (
            f"{question}\nThe number is already calculated. Quote the passages that describe the "
            "rest, such as what happened or what was damaged."
        )
        reading = _read(task, candidates, connection, provider)
        if len(reading.read) < len(described):
            notes += search_notes
            notes.append(
                f"The description uses {len(reading.read)} of the "
                f"{render.reports(len(described))} that the result is about."
            )
        if reading.claims:
            # The model sees no result, so what it misses can be the calculated part.
            answer += f"\n\nThe reports say:\n{_passages(reading.claims)}"
            sources += _claim_evidence(reading.claims)
            contributing = sorted({*contributing, *(c.report_id for c in reading.claims)})
            notes += _dropped_note(reading)
        else:
            status = "partially_answerable"
            notes.append(
                "The description step failed, so only the calculated part is shown."
                if reading.failure
                else "The reports that were read do not describe what was asked."
            )
    return {
        "status": status,
        "answer": answer,
        "computed": result.computed,
        "sources": sources,
        "eligible_report_ids": matching,
        "matching_report_ids": matching,
        "contributing_report_ids": contributing,
        "undetermined_report_ids": result.cohort.undetermined,
        "match_scope": "exact",
        "limitations": notes,
    }


def _run(
    question: str,
    connection: duckdb.DuckDBPyConnection,
    prepared: store.Prepared,
    provider: Provider,
    typed: str,
) -> dict[str, Any]:
    query = make_query(question, connection, provider)
    plan = query.plan
    if plan.route == "clarification":
        outcome = {"status": "needs_clarification", "answer": plan.clarification}
    elif plan.route == "unsupported":
        outcome = {
            "status": "unanswerable",
            "answer": render.UNSUPPORTED[plan.unsupported_reason],
        }
    else:
        if plan.route == "retrieval":
            outcome = _retrieve(question, query, connection, prepared, provider, typed)
        else:
            outcome = _analyze(question, query, connection, prepared, provider)
        outcome["limitations"] = [*query.notes, *outcome["limitations"]]
    return {"route": plan.route} | outcome


def ask(
    question: str,
    prepared: store.Prepared,
    provider: Provider,
    trace_id: str | None = None,
    history: Sequence[Turn] = (),
) -> Answer:
    """Answer one question, or raise ProviderError, PlanError or EvidenceError.

    With earlier turns, oldest first, the question can be a follow-up to them.
    Those mean that processing failed. They never mean that the reports lack the fact.
    """
    question = question.strip()
    if not question:
        raise ValueError("the question is blank")
    trace_id = trace_id or uuid.uuid4().hex
    start = time.perf_counter()
    with prepared.connection.cursor() as connection:  # a connection is not thread-safe
        try:
            if _SMALL_TALK.fullmatch(question):
                raise NeedsClarification(HINT)
            typed = question
            if history:
                question = standalone(question, history, connection, provider)
            outcome = _run(question, connection, prepared, provider, typed)
        except NeedsClarification as need:
            outcome = {
                "route": "clarification",
                "status": "needs_clarification",
                "answer": str(need),
            }
        empty = {
            "computed": None,
            "sources": [],
            "eligible_report_ids": [],
            "matching_report_ids": [],
            "contributing_report_ids": [],
            "undetermined_report_ids": [],
            "match_scope": None,
            "limitations": [],
        }
        points = _map_points(connection, outcome.get("matching_report_ids", []))
    answer = Answer(question=question, **empty | outcome, map_points=points, trace_id=trace_id)
    seconds = time.perf_counter() - start
    log.info("%s: %s, %s, %.1f s", trace_id, answer.route, answer.status, seconds)
    return answer


def paid(provider: Provider) -> str:
    """Say what a question cost, or nothing if it was free."""
    if not provider.spent and provider.settled:
        return ""
    return f"paid {'' if provider.settled else 'at least '}${provider.spent:.5f}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Answer questions from the prepared data.")
    parser.add_argument("question", nargs="+", help="each one after the first can be a follow-up")
    parser.add_argument("--source", type=Path, default=store.SOURCE)
    parser.add_argument("--export", type=Path, default=store.EXPORT)
    parser.add_argument("--prepared", type=Path, default=store.PREPARED)
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")  # a Windows pipe may not hold every character
    history: list[Turn] = []
    try:
        with store.open_prepared(args.prepared, args.source, args.export) as prepared:
            provider = from_env()
            provider.may_pay = lambda: True  # like the page, at the free limit
            for number, question in enumerate(args.question, 1):
                provider.spent, provider.settled = 0.0, True
                try:
                    answer = ask(question, prepared, provider, history=history[-MAX_TURNS:])
                finally:
                    if cost := paid(provider):
                        print(f"question {number}: {cost}", file=sys.stderr)
                print(json.dumps(answer.model_dump(mode="json"), indent=2, ensure_ascii=False))
                if number < len(args.question):
                    history.append(Turn(question=answer.question, answer=answer.answer))
    except (store.ArtifactError, ProviderError, PlanError, EvidenceError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
