"""Turn a follow-up into one complete question, which then runs like any other question.

The model only rewrites. The answer carries the question that was used, so the user can see a
wrong reading. The checks stop the mistakes that plain forms can show: a condition of the user
that got lost, and a detail that nobody mentioned.
"""

import json
import re
from collections.abc import Sequence
from difflib import get_close_matches
from pathlib import Path

import duckdb

from backend.ingestion.extract import Provider
from backend.ingestion.normalize import stated
from backend.schemas.api import MAX_QUESTION, Turn
from backend.schemas.storm import Contract
from backend.workflow.checks import MONTHS, STATES
from backend.workflow.planner import PlanError, describe_problem

PROMPT = (Path(__file__).resolve().parents[2] / "prompts" / "followup.md").read_text("utf-8")
# An answer can list 300 reports. Its start has the result, and five turns then fit the context
# of a small local model.
MAX_ANSWER = 1500  # characters
MAX_PLACES = 10  # reports per answer whose place and date are added

_ID = re.compile(r"\bSD-\d+\b", re.I)
_STATE = re.compile(rf"\b(?:{'|'.join(sorted(STATES, key=len, reverse=True))})\b", re.I)
_CODES = dict(
    zip(
        "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ"
        " NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split(),
        map(str.upper, STATES),
        strict=True,
    )
)
_MONTH = re.compile(rf"\b(?:{'|'.join(f'{m}|{m[:3]}' for m in MONTHS)}|Sept)\b", re.I)
# "May" and "march" are also verbs, so only a capital inside the text is surely a month.
_SURE_MONTH = re.compile(rf"(?<!^){_MONTH.pattern}")  # case matters here
_ISO_MONTH = re.compile(r"\b20\d\d-(\d\d)\b")
# "Not Kansas, Texas" replaces a detail, so the complete question may leave it out.
_REPLACES = re.compile(r"\b(?:not|instead|rather|except|without|meant?|sorry)\b|n['’]t\b", re.I)
# "The month after that" needs a period that nobody wrote.
_SHIFTS = re.compile(
    r"\b(?:next|following|previous|prior|preceding|before|after|later|earlier|last)\b", re.I
)


# No filter can compare with another report, and the plan would search that report alone.
_SAME_AS = re.compile(r"\bsame [\w ]+ as\b", re.I)


class Rewrite(Contract):
    question: str


SCHEMA = Rewrite.model_json_schema()


def _names(pattern: re.Pattern, text: str) -> set[str]:
    return {match[0].upper() for match in pattern.finditer(text)}


def _meant_states(text: str) -> set[str]:
    """Return the states that the text names, abbreviates or misspells."""
    names = _names(_STATE, text)
    words = re.findall(r"[A-Za-z]+", _STATE.sub(" ", text))
    for word in [*words, *map(" ".join, zip(words, words[1:], strict=False))]:
        names |= {_CODES[word]} if word in _CODES else set()
        names |= set(get_close_matches(word.upper(), _CODES.values(), 1, 0.85))
    return names


def _months(pattern: re.Pattern, text: str) -> set[str]:
    return {name[:3] for name in _names(pattern, text)}


def _known_months(text: str) -> set[str]:
    numbers = (int(number) for number in _ISO_MONTH.findall(text))
    return _months(_MONTH, text) | {MONTHS[n - 1][:3].upper() for n in numbers if 1 <= n <= 12}


def _check(question: str, message: str, conversation: str, earlier: set[str]) -> None:
    """Raise ValueError if the question loses a detail of the message or invents one."""
    if not question or len(question) > MAX_QUESTION:
        raise ValueError(f"the question must have 1 to {MAX_QUESTION} characters")
    if question.casefold() in earlier and message.casefold() not in earlier:
        raise ValueError("this repeats an earlier question; put the new message into it")
    if _SAME_AS.search(question) and not _SAME_AS.search(message):
        raise ValueError("write the place or date itself, not the same one as a report")
    figures = stated(_ID.sub(" ", question))
    if not _REPLACES.search(message):
        lost = _names(_ID, message) - _names(_ID, question)
        lost |= _names(_STATE, message) - _names(_STATE, question)
        lost |= _months(_SURE_MONTH, message.strip()) - _known_months(question)
        kept = {(figure.value, figure.unit) for figure in figures}
        lost |= {
            f"{figure.value} {figure.unit}"
            for figure in stated(_ID.sub(" ", message))
            if figure.unit and (figure.value, figure.unit) not in kept
        }
        if lost:
            raise ValueError(f"the new message states {', '.join(sorted(lost))}; keep it")
    known = f"{conversation}\n{message}"
    added = _names(_ID, question) - _names(_ID, known)
    added |= _names(_STATE, question) - _names(_STATE, known) - _meant_states(message)
    if not _SHIFTS.search(message):
        added |= _months(_SURE_MONTH, question) - _known_months(known)
        # "Any injuries" can become "at least one injury".
        values = {figure.value for figure in stated(_ID.sub(" ", known))} | {0, 1}
        added |= {str(figure.value) for figure in figures if figure.value not in values}
    if added:
        raise ValueError(
            f"the conversation does not mention {', '.join(sorted(added))}; "
            "use only its details, written as they are there"
        )


def _places(answer: str, connection: duckdb.DuckDBPyConnection) -> str:
    """Return where and when the reports in an answer were. Its text often leaves that out."""
    ids = list(dict.fromkeys(re.findall(r"\b[A-Z]+-\d+\b", answer)))
    rows = connection.execute(
        "SELECT id, county, state, date FROM storm_reports"
        " WHERE id IN (SELECT unnest(?::VARCHAR[])) ORDER BY list_position(?::VARCHAR[], id)"
        " LIMIT ?",
        [ids, ids, MAX_PLACES],
    ).fetchall()
    return "".join(
        f"\n({report_id}: county {county}, {state}, {date:%B} {date.day}, {date.year})"
        for report_id, county, state, date in rows
    )


def standalone(
    message: str,
    history: Sequence[Turn],
    connection: duckdb.DuckDBPyConnection,
    provider: Provider,
) -> str:
    """Return the complete question behind a message, or raise PlanError."""
    conversation = "\n\n".join(
        f"User: {turn.question}\nAnswer: {answer}{_places(answer, connection)}"
        for turn in history
        for answer in [turn.answer[:MAX_ANSWER]]
    )
    earlier = {turn.question.casefold() for turn in history}
    messages = [
        {"role": "system", "content": PROMPT},
        {
            "role": "user",
            "content": f"<conversation>\n{conversation}\n</conversation>\n\nNew message: {message}",
        },
    ]
    problem = ""
    for _ in range(2):  # the first call and at most one repair
        reply = provider.chat(messages, SCHEMA)
        try:
            question = Rewrite.model_validate(json.loads(reply)).question.strip()
            _check(question, message, conversation, earlier)
            return question
        except ValueError as error:
            problem = describe_problem(error)
        messages += [
            {"role": "assistant", "content": reply},
            {
                "role": "user",
                "content": f"The question is not valid: {problem}\n"
                "Return the complete corrected JSON object.",
            },
        ]
    raise PlanError(f"no complete question: {problem}")
