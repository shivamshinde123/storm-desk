"""Turn a follow-up into one complete question, which then runs like any other question.

The model only rewrites. The answer carries the question that was used, so the user can see a
wrong reading. The checks stop the mistakes that plain forms can show: a condition of the user
that got lost, and a detail that nobody mentioned. If the meaning stays open, the user is asked.
A message that is surely a question of its own does not reach the model.
"""

import datetime as dt
import json
import logging
import re
from collections.abc import Sequence
from difflib import get_close_matches
from pathlib import Path
from textwrap import wrap
from typing import NamedTuple, get_args

import duckdb

from backend.analytics.engine import NeedsClarification
from backend.ingestion.extract import Provider
from backend.ingestion.normalize import Stated, stated
from backend.schemas.api import MAX_QUESTION, Turn
from backend.schemas.storm import Contract, EventType
from backend.workflow.checks import MONTHS, MORE_DAYS, PERIOD, RELATIVE, STATES, name_months
from backend.workflow.planner import describe_problem

PROMPT = (Path(__file__).resolve().parents[2] / "prompts" / "followup.md").read_text("utf-8")
# An answer can list 300 reports. Its start has the result, and five turns then fit the context
# of a small local model.
MAX_ANSWER = 1500  # characters
MAX_PLACES = 10  # reports per answer whose place and date are added
MAX_CLARIFICATION = 300  # characters
NOT_UNDERSTOOD = (
    "I could not tell how this belongs to the earlier questions. Could you ask it as one complete "
    "question?"
)

log = logging.getLogger(__name__)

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
# "What about OH?" and "in co?" are places, also with such a code.
_PLACE_CODE = re.compile(
    r"\b(?:about|in|from|for|and|only)\s+([a-z]{2})(?:\s+(?:only|too|instead))?\s*[?.!]*$", re.I
)
_NOT_MISSPELLED = {"MAIN", "INDIAN"}
_DAY_FIRST = re.compile(
    r"\b(?:(3[01]|[12]?\d)\s*(?:to|-|–|and)\s*)?(3[01]|[12]?\d)\s+"
    rf"({'|'.join(f'{m}|{m[:3]}' for m in MONTHS)})\b"
)
_MONTH = re.compile(rf"\b(?:{'|'.join(f'{m}|{m[:3]}' for m in MONTHS)}|Sept)\b", re.I)
_COMPARED = r"over|under|above|below|more|less|fewer|than|at least|at most"
# "Not Kansas, Texas" replaces a detail, so the complete question may leave it out. "Except
# Kansas" is a condition, which it must keep.
_REPLACED = re.compile(
    r"\b(?:not|instead of|rather than|forget|drop|remove|ignore|replace|no longer)\s+"
    rf"(?:(?:just|only|in|on|from|for|the|about|with|reports?|{_COMPARED})\s+)*"
    rf"(?:{_STATE.pattern}|{_ID.pattern}|{PERIOD.pattern}|(?-i:[A-Z]{{2}})\b"
    r"|\$?\d[\d.,]*(?:\s+[a-z]+)?)",
    re.I,
)
# The complete question gives the month of such a report and not its ID, and the month that
# follows March and not March.
_REFERENCE = re.compile(
    rf"\bas (?:\w+ ){{0,3}}{_ID.pattern}"
    rf"|\b(?:day|week|month|year)s? (?:after|before|following|prior to) (?:{PERIOD.pattern})",
    re.I,
)
_RANK = re.compile(r"\b(?:top|bottom)\s+([\w-]+)", re.I)
# "And those below that?" turns an earlier comparison around.
_OTHER_SIDE = re.compile(rf"\b(?:{_COMPARED}|opposite|rest|others?)\b", re.I)
# No filter can compare with another report, and the plan would search that report alone.
_SAME_AS = re.compile(r"\bsame [\w ]+ as\b", re.I)
# "The month after that" needs a period that nobody wrote.
_SHIFTS = re.compile(
    r"\b(?:next|following|previous|prior|preceding|before|after|later|earlier|last)\b", re.I
)
# The event types of the last answer, as `render.scope` writes them.
_EVENT_FILTER = re.compile(r"^Filters: (?:.* and )?event type is (?!not )(.+?)(?: and |\.$)", re.M)
_EVENT_STEMS = {
    word[:5]
    for name in get_args(EventType)
    for word in re.findall(r"[a-z]{4,}", name.lower())
    if word not in ("coastal", "excessive", "extreme", "flow", "heavy", "high", "storm", "strong")
}
# "And hail?" asks about another event, but "winds over 60 mph" is a measurement and "broken
# windows" is damage.
_NEW_EVENT = re.compile(
    r"\b(?:tornado(?:e?s)?|hail(?:storms?)?|(?:flash )?flood(?:s|ing)?|lightning|(?:wild)?fires?"
    r"|blizzards?|avalanches?|droughts?|(?:dust|ice|winter|thunder|snow) ?storms?|heat(?:waves?)?"
    r"|cold|rain(?:fall)?|snow(?:fall)?|rip currents?|debris flows?"
    r"|(?:high|strong|damaging|thunderstorm) winds?|winds? (?:events?|reports?))\b"
    rf"(?! (?:sizes?|speeds?|diameters?|of|at|larger|bigger|stronger|faster|{_COMPARED})\b)",
    re.I,
)
_WIDENS = re.compile(
    r"\b(?:overall|anywhere|everywhere|nationwide|in general|all (?:the )?(?:reports|states|events)"
    r"|all year|any (?:state|time|month)|(?:whole|entire) (?:year|country|dataset))\b",
    re.I,
)
_OTHER_STATES = re.compile(r"\b(?<!that )(?<!this )(?<!same )(?<!those )states?\b", re.I)
_COUNTY = re.compile(rf"(?:{_STATE.pattern})(?=,? (?:County|Parish|City|River)\b)", re.I)
_EXCLUDES = re.compile(r"\b(?:not|except|excluding|outside|other than|without)\b", re.I)
ASKS_BACK = "Should the answer cover only {}, or also others?"

# A whole sentence about the reports, such as "Which reports mention hail?", is a new question.
# "Which reports?", "How many were hail reports?" and "How many deaths were reported?" can still
# belong to the last one.
_VERB = r"(?:is|are|was|were|has|have|had|do|does|did|mentions?|describes?|contains?|says?)"
_COMPLETE = re.compile(
    rf"(?=.*\b{_VERB}\b)"
    rf"(?:(?:which|how (?:many|much))\b(?! (?:of|{_VERB})\b)|what\b(?! about\b)"
    r"|(?:is|are|was|were) there\b|(?:do|does|did)\b).*"
    r"\b(?:reports?"
    r"|(?:highest|lowest|largest|biggest|smallest|strongest|average|total) reported)\b",
    re.I,
)
_REFERS = re.compile(
    r"\b(?:it|its|that|this|those|these|them|they|their|ones?|same|others?|also|too|instead|else"
    r"|again|now|then|only|just|next|previous|rest|remaining|above|such|your?|listed|earlier"
    r"|of the|the (?:\d+|first|last|reports?|reported"
    r"|states?|count(?:y|ies)|months?|days?|events?|storms?|tornado(?:e?s)?)"
    r"|(?<!are )(?<!is )(?<!were )(?<!was )there)\b",
    re.I,
)

# `render.scope` ends every answer from the reports with this line. A question of the app has none.
_FILTER_LINE = re.compile(r"^(?:Filters: |Covers all )", re.M)


class Date(NamedTuple):
    year: int | None
    month: int | None
    day: int | None
    side: str = ""  # "low" in "after March 15", "high" in "before March 15"


class Rewrite(Contract):
    question: str
    clarification: str | None  # a question to the user, if the meaning is open


SCHEMA = Rewrite.model_json_schema()


# --- What a text states ------------------------------------------------------------------


def _ids(text: str) -> set[str]:
    return {match[0].upper() for match in _ID.finditer(text)}


def _states(text: str) -> tuple[set[str], set[str]]:
    """Return the states that a text surely means, and those that it may mean.

    A state can be named, abbreviated or slightly misspelled.
    """
    text = _ID.sub("#", text)  # the SD of an ID is not South Dakota
    sure, unsure = {match[0].upper() for match in _STATE.finditer(text)}, set()
    words = re.findall(r"\b[A-Za-z]+\b", _STATE.sub(" ", text))
    for word in words:
        if state := _CODES.get(word.upper()):
            if word.upper() not in _UNSURE_CODES:
                sure.add(state)
            elif word.isupper():
                unsure.add(state)
    if (place := _PLACE_CODE.search(text)) and (state := _CODES.get(place[1].upper())):
        sure.add(state)
    for word in [*words, *map(" ".join, zip(words, words[1:], strict=False))]:
        if word.upper() not in _NOT_MISSPELLED:
            sure |= set(get_close_matches(word.upper(), _CODES.values(), 1, 0.85))
    return sure, sure | unsure


def _dates(text: str, strict: bool = False) -> tuple[set[Date], str]:
    """Return the dates in a text, and the text without them and without report IDs.

    An impossible date is left out, or raises ValueError if `strict`.
    """
    text = _DAY_FIRST.sub(
        lambda m: f"{m[3]} {m[1]} to {m[3]} {m[2]}" if m[1] else f"{m[3]} {m[2]}",
        name_months(_ID.sub(" ", text)),
    )
    found = set()
    for match in PERIOD.finditer(text):
        if match["iso"]:
            year, month, day = match["iso"].split("-")
        elif match["us"]:
            month, day, year = match["us"].split("/")
        else:
            month = next(
                (n for n, m in enumerate(MONTHS, 1) if m.startswith((match["month"] or "-")[:3])),
                None,
            )
            year, day = match["only"] or match["year"], match["day"] or match["early"]
        parts = [int(part) if part else None for part in (year, month, day)]
        try:
            dt.date(parts[0] or 2000, 1 if month is None else parts[1], 1 if not day else parts[2])
        except ValueError:
            if strict:
                raise ValueError(f"{match[0]} is not a date") from None
            continue
        word = before.lastgroup if (before := RELATIVE.search(text[: match.start()])) else None
        side = "low" if word in ("since", "after") else "high" if word else ""
        found.add(Date(*parts, side))
    return found, PERIOD.sub(" ", text)


def _range_ends(text: str) -> set[tuple[int | None, int]]:
    """Return the month and second day of ranges such as "March 15 to 17"."""
    text = name_months(text)
    return {
        (month.month, int(re.search(r"\d+", more[0])[0]))
        for match in PERIOD.finditer(text)
        if match["day"] and (more := MORE_DAYS.match(text, match.end()))
        for month in _dates(match[0])[0]
    }


def _figures(text: str) -> list[Stated]:
    # `stated` reads the whole text again for every number, so give it one sentence at a time.
    parts = (part for line in re.split(r"(?<=[.;!?])\s+|\n", text) for part in wrap(line, 400))
    return [figure for part in parts for figure in stated(part)]


def _subject(figure: Stated) -> str | None:
    return figure.unit or figure.counts


def _described(figure: Stated) -> str:
    op = {"gt": "over", "gte": "at least", "lt": "under", "lte": "at most"}.get(figure.op)
    return " ".join(filter(None, (op, f"{figure.value.normalize():f}", _subject(figure))))


# --- Checks ------------------------------------------------------------------------------


def _lost(message: str, question: str) -> set[str]:
    """Return the details of the message that the complete question leaves out or changes."""
    message = _REFERENCE.sub(" ", message)
    replaced = _REPLACED.sub(" ", message)
    dates, rest = _dates(replaced)
    if any([_ids(replaced), _states(replaced)[0], dates, _figures(rest)]):
        message = replaced
    lost = _ids(message) - _ids(question)
    lost |= _states(message)[0] - _states(question)[1]
    dates, rest = _dates(message, strict=True)
    kept_dates, kept_rest = _dates(question, strict=True)
    for year, month, day, side in dates:
        if year and year not in {date.year for date in kept_dates}:
            lost.add(str(year))
        if month and not any(
            month == date.month
            and day in (None, date.day)
            and (not side or date.side in ("", side))
            for date in kept_dates
        ):
            word = {"low": "after ", "high": "before "}.get(side, "")
            lost.add(f"{word}{MONTHS[month - 1]} {day or ''}".strip())
    ranks, kept_ranks = (
        {figure.value for word in _RANK.findall(text) for figure in _figures(word)}
        for text in (rest, kept_rest)
    )
    if kept_ranks:  # otherwise the question can name these reports
        lost |= {f"top {value}" for value in ranks - kept_ranks}
    kept = _figures(kept_rest)
    for figure in _figures(rest):
        if not (_subject(figure) or figure.op):
            continue  # such as "those 3"
        if figure.counts and figure.value <= 1 and figure.op != "gt":
            # "At least one death" can become "any deaths", but not "more than one".
            if any(other.value == figure.value == 1 and other.op == "gt" for other in kept):
                lost.add(_described(figure))
            continue
        if not any(
            figure.value == other.value
            and _subject(figure) in (None, _subject(other))
            and figure.op in (None, other.op)
            for other in kept
        ):
            lost.add(_described(figure))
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
        months = {date.month for date in known_dates}
        months |= {
            n
            for n, name in enumerate(MONTHS, 1)
            for match in _MONTH.finditer(known)
            if match[0][:3].upper() == name[:3].upper()
        }
        years = years | {date.year for date in known_dates}
        # "The 15th" can get its month from the conversation.
        days = {int(figure.value) for figure in _figures(_dates(message)[1])}
        known_days = {(date.month, date.day) for date in known_dates} | _range_ends(known)
        for year, month, day, _ in dates:
            if year and year not in years:
                added.add(str(year))
            if month and month not in months:
                added.add(MONTHS[month - 1])
            elif day and day not in days and (month, day) not in known_days:
                added.add(f"{MONTHS[month - 1]} {day}")
    for figure in _figures(rest):
        if figure.value in (0, 1) and not figure.unit:
            continue  # "any injuries" can become "at least one injury"
        sources = [
            other
            for other in figures
            if figure.value == other.value
            and (
                _subject(figure) in (None, _subject(other))
                or (_subject(other) is None and not other.label)
            )
        ]
        turned = figure.op and all(o.op and o.op[0] != figure.op[0] for o in sources)
        if not sources or (turned and not _OTHER_SIDE.search(message)):
            added.add(_described(figure))
    return added


def _check(
    question: str, message: str, conversation: str, earlier: list[str], years: set[int]
) -> None:
    """Raise ValueError if the question loses a detail of the message or invents one."""
    if not question or len(question) > MAX_QUESTION:
        raise ValueError(f"the question must have 1 to {MAX_QUESTION} characters")
    if _SAME_AS.search(question) and len(_ids(question)) < 2:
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
            raise ValueError(
                "this repeats an earlier question; put the new message into it, or return the new "
                "message unchanged if it is already a complete question"
            )


def _dropped(message: str, question: str, history: Sequence[Turn]) -> str | None:
    """Return the limits of the last question that a rewritten message silently left out.

    Dropping one can be right or wrong, and only the user knows.
    """
    if re.findall(r"\w+", message.casefold()) == re.findall(r"\w+", question.casefold()):
        return None  # already complete
    if _ids(question):
        return None
    # A reply settles only what the app asked about. The rest still comes from the question before.
    asked = ""
    start = ASKS_BACK.partition("{")[0]
    while len(history) > 1 and history[-1].answer.startswith((start, NOT_UNDERSTOOD)):
        asked += history[-1].answer
        message = f"{history[-1].question} {message}"
        history = history[:-1]
    last = history[-1]
    if _WIDENS.search(message):
        return None

    def names(stems: set[str], text: str) -> bool:
        return any(re.search(rf"\b(?!windows?\b){stem}", text, re.I) for stem in stems)

    event = state = period = ""
    if (found := _EVENT_FILTER.search(last.answer)) and not _NEW_EVENT.search(message):
        stems = {w[:5] for w in re.findall(r"[a-z]+", found[1].lower())} & _EVENT_STEMS
        if names(stems, last.question) and not names(stems, question):
            event = f"{found[1].lower()} "
    places = _states(_COUNTY.sub(" ", last.question))[0]
    if not (
        _OTHER_STATES.search(message)
        or _states(_COUNTY.sub(" ", message))[0]
        or places & _states(_COUNTY.sub(" ", question))[1]
    ):
        names_of = " or ".join(sorted(places)).title()
        state = f" from {names_of}" if places else ""
        if places and _EXCLUDES.search(last.question):
            state = " from the same places"
    if not _dates(message)[0] and not any(date.month for date in _dates(question)[0]):
        period = " from the same period" if any(d.month for d in _dates(last.question)[0]) else ""
    event, state, period = (
        "" if part.strip() in asked else part for part in (event, state, period)
    )
    if not (event or state or period):
        return None
    return f"{event}reports{state}{period}"


def _is_new(message: str, last: str) -> bool:
    """Whether a message is a question of its own, and not a reply to a question of the app."""
    if not _FILTER_LINE.search(last) and last != NOT_UNDERSTOOD:
        return False
    message = " ".join(message.split())
    return bool(_COMPLETE.match(message)) and not _REFERS.search(message)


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
    """Return the complete question behind a message, or raise NeedsClarification."""
    if _is_new(message, history[-1].answer):
        return message  # a model could add conditions of the conversation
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
            rewrite = Rewrite.model_validate(json.loads(reply))
            if ask_back := (rewrite.clarification or "").strip():
                if len(ask_back) > MAX_CLARIFICATION:
                    raise ValueError("the clarification must be one short question")
                raise NeedsClarification(ask_back)
            question = rewrite.question.strip()
            _check(question, message, f"{conversation}{place}", earlier, years)
        except ValueError as error:
            problem = describe_problem(error)
        else:
            if limits := _dropped(message, question, history):
                raise NeedsClarification(ASKS_BACK.format(limits))
            return question
        messages += [
            {"role": "assistant", "content": reply},
            {
                "role": "user",
                "content": f"The question is not valid: {problem}\n"
                "Return the complete corrected JSON object.",
            },
        ]
    log.warning("no complete question for a follow-up: %s", problem)
    raise NeedsClarification(NOT_UNDERSTOOD)
