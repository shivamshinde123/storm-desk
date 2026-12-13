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
from textwrap import wrap

import duckdb

from backend.ingestion.extract import Provider
from backend.ingestion.normalize import Stated, stated
from backend.schemas.api import MAX_QUESTION, Turn
from backend.schemas.storm import Contract
from backend.workflow.checks import MONTHS, PERIOD, STATES, name_months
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
# These codes are also words, units or directions. In capitals they may still mean the state.
_UNSURE_CODES = set("AL CO DE HI ID IN LA MA ME MI MT NE OH OK OR PA".split())
_NOT_MISSPELLED = {"MAIN", "INDIAN"}
_MONTH = re.compile(rf"\b(?:{'|'.join(f'{m}|{m[:3]}' for m in MONTHS)}|Sept)\b", re.I)
# "Not Kansas, Texas" replaces a detail, so the complete question may leave it out.
_REPLACED = re.compile(
    r"\b(?:not|except(?: for)?|excluding|instead of|rather than|other than|outside(?: of)?"
    r"|without|besides|forget|drop|remove|ignore|replace|no longer)\s+"
    r"(?:(?:just|only|in|on|from|for|the|about|with|reports?)\s+)*"
    rf"(?:{_STATE.pattern}|{_ID.pattern}|{PERIOD.pattern}|(?-i:[A-Z]{{2}})\b"
    r"|\$?\d[\d.,]*(?:\s+[a-z]+)?)",
    re.I,
)
# The complete question gives the month of such a report and not its ID.
_REFERENCE = re.compile(rf"\bas (?:\w+ ){{0,3}}{_ID.pattern}", re.I)
# No filter can compare with another report, and the plan would search that report alone.
_SAME_AS = re.compile(r"\bsame [\w ]+ as\b", re.I)
# "The month after that" needs a period that nobody wrote.
_SHIFTS = re.compile(
    r"\b(?:next|following|previous|prior|preceding|before|after|later|earlier|last)\b", re.I
)

type Date = tuple[int | None, int | None, int | None]  # year, month and day, as far as stated


class Rewrite(Contract):
    question: str


SCHEMA = Rewrite.model_json_schema()


# --- What a text states ------------------------------------------------------------------


def _ids(text: str) -> set[str]:
    return {match[0].upper() for match in _ID.finditer(text)}


def _states(text: str) -> tuple[set[str], set[str]]:
    """Return the states that a text surely means, and those that it may mean.

    A state can be named, abbreviated or slightly misspelled.
    """
    sure, unsure = {match[0].upper() for match in _STATE.finditer(text)}, set()
    words = re.findall(r"\b[A-Za-z]+\b", _STATE.sub(" ", text))
    for word in words:
        if state := _CODES.get(word.upper()):
            if word.upper() not in _UNSURE_CODES:
                sure.add(state)
            elif word.isupper():
                unsure.add(state)
    for word in [*words, *map(" ".join, zip(words, words[1:], strict=False))]:
        if word.upper() not in _NOT_MISSPELLED:
            sure |= set(get_close_matches(word.upper(), _CODES.values(), 1, 0.85))
    return sure, sure | unsure


def _dates(text: str) -> tuple[set[Date], str]:
    """Return the dates in a text, and the text without them and without report IDs."""
    text = name_months(_ID.sub(" ", text))
    found = set()
    for match in PERIOD.finditer(text):
        if match["iso"]:
            found.add(tuple(map(int, match["iso"].split("-"))))
        elif match["us"]:
            month, day, year = map(int, match["us"].split("/"))
            found.add((year, month, day))
        elif match["only"]:
            found.add((int(match["only"]), None, None))
        else:
            month = next(n for n, m in enumerate(MONTHS, 1) if m.startswith(match["month"][:3]))
            day, year = match["day"] or match["early"], match["year"]
            found.add((int(year) if year else None, month, int(day) if day else None))
    return found, PERIOD.sub(" ", text)


def _figures(text: str) -> list[Stated]:
    # `stated` reads the whole text again for every number, so give it one sentence at a time.
    parts = (part for line in re.split(r"(?<=[.;!?])\s+|\n", text) for part in wrap(line, 400))
    return [figure for part in parts for figure in stated(part)]


def _subject(figure: Stated) -> str | None:
    return figure.unit or figure.counts


# --- Checks ------------------------------------------------------------------------------


def _lost(message: str, question: str) -> set[str]:
    """Return the details of the message that the complete question leaves out or changes."""
    message = _REFERENCE.sub(" ", message)
    replaced = _REPLACED.sub(" ", message)
    if any([_ids(replaced), _states(replaced)[0], _dates(replaced)[0], _figures(replaced)]):
        message = replaced
    lost = _ids(message) - _ids(question)
    lost |= _states(message)[0] - _states(question)[1]
    dates, rest = _dates(message)
    kept_dates, kept_rest = _dates(question)
    for year, month, day in dates:
        if year and year not in {date[0] for date in kept_dates}:
            lost.add(str(year))
        if month and not any(month == m and day in (None, d) for _, m, d in kept_dates):
            lost.add(f"{MONTHS[month - 1]} {day or ''}".strip())
    kept = _figures(kept_rest)
    for figure in _figures(rest):
        if not (_subject(figure) or figure.op):
            continue  # such as "those 3"
        if figure.counts and figure.value <= 1:
            continue  # "at least one death" can become "any deaths"
        if not any(
            figure.value == other.value
            and _subject(figure) in (None, _subject(other))
            and figure.op in (None, other.op)
            for other in kept
        ):
            words = {"gt": "over", "gte": "at least", "lt": "under", "lte": "at most"}
            parts = (words.get(figure.op), f"{figure.value.normalize():f}", _subject(figure))
            lost.add(" ".join(part for part in parts if part))
    return lost


def _added(message: str, question: str, conversation: str, years: set[int]) -> set[str]:
    """Return the details of the complete question that nobody mentioned."""
    known = f"{conversation}\n{message}"
    added = _ids(question) - _ids(known)
    named = {match[0].upper() for match in _STATE.finditer(known)}
    added |= {match[0].upper() for match in _STATE.finditer(question)} - named - _states(message)[1]

    dates, rest = _dates(question)
    known_dates, known_rest = _dates(known)
    figures = _figures(known_rest)
    if not _SHIFTS.search(message):
        months = {month for _, month, _ in known_dates}
        months |= {
            n
            for n, name in enumerate(MONTHS, 1)
            for match in _MONTH.finditer(known)
            if match[0][:3].upper() == name[:3].upper()
        }
        years = years | {year for year, _, _ in known_dates}
        # "The 15th" can get its month from the conversation.
        days = {int(figure.value) for figure in _figures(_dates(message)[1])}
        known_days = {(month, day) for _, month, day in known_dates}
        for year, month, day in dates:
            if year and year not in years:
                added.add(str(year))
            if month and month not in months:
                added.add(MONTHS[month - 1])
            elif day and day not in days and (month, day) not in known_days:
                added.add(f"{MONTHS[month - 1]} {day}")
    for figure in _figures(rest):
        if figure.value in (0, 1) and not figure.unit:
            continue  # "any injuries" can become "at least one injury"
        if not any(
            figure.value == other.value
            and (
                _subject(figure) in (None, _subject(other))
                or (_subject(other) is None and not other.label)
            )
            for other in figures
        ):
            added.add(f"{figure.value.normalize():f} {_subject(figure) or ''}".strip())
    return added


def _check(
    question: str, message: str, conversation: str, earlier: list[str], years: set[int]
) -> None:
    """Raise ValueError if the question loses a detail of the message or invents one."""
    if not question or len(question) > MAX_QUESTION:
        raise ValueError(f"the question must have 1 to {MAX_QUESTION} characters")
    if _SAME_AS.search(question):
        raise ValueError("write the place or date itself, not the same one as a report")
    if lost := _lost(message, question):
        raise ValueError(f"the new message states {', '.join(sorted(lost))}; keep it")
    if added := _added(message, question, conversation, years):
        raise ValueError(
            f"the conversation does not mention {', '.join(sorted(added))}; "
            "use only its details, written as they are there"
        )
    if question.casefold() in earlier and message.casefold() not in earlier:
        # "Back to Kansas" can ask an older question again, and nothing can ask the last one.
        details = _ids(message) or _states(message)[0] or _dates(message)[0]
        if question.casefold() == earlier[-1] or not details:
            raise ValueError("this repeats an earlier question; put the new message into it")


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
    earlier = [turn.question.casefold() for turn in history]
    years = connection.execute("SELECT DISTINCT year(date) FROM storm_reports").fetchall()
    # With reports of one year only, naming it changes nothing.
    years = {year for (year,) in years} if len(years) == 1 else set()
    place = _places(message, connection)
    messages = [
        {"role": "system", "content": PROMPT},
        {
            "role": "user",
            "content": f"<conversation>\n{conversation}\n</conversation>\n\n"
            f"New message: {message}{place}",
        },
    ]
    problem = ""
    for _ in range(2):  # the first call and at most one repair
        reply = provider.chat(messages, SCHEMA)
        try:
            question = Rewrite.model_validate(json.loads(reply)).question.strip()
            _check(question, message, f"{conversation}{place}", earlier, years)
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
