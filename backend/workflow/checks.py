"""Check a typed plan against the plain conditions in its question.

A plan can be valid and still ignore a condition, or put it in the wrong place. The answer would
then be exact for the wrong reports. These checks read only plain forms, so the filters are also
shown under every answer.
"""

import datetime as dt
import re
from typing import NamedTuple

from backend.analytics.engine import STORED, Condition, Query
from backend.ingestion.normalize import stated_for
from backend.schemas.plan import COUNTS, NUMERIC

# A state without reports must not be dropped either, so this list is not read from the data.
_STATES = (
    "Alabama, Alaska, Arizona, Arkansas, California, Colorado, Connecticut, Delaware, Florida, "
    "Georgia, Hawaii, Idaho, Illinois, Indiana, Iowa, Kansas, Kentucky, Louisiana, Maine, "
    "Maryland, Massachusetts, Michigan, Minnesota, Mississippi, Missouri, Montana, Nebraska, "
    "Nevada, New Hampshire, New Jersey, New Mexico, New York, North Carolina, North Dakota, Ohio, "
    "Oklahoma, Oregon, Pennsylvania, Rhode Island, South Carolina, South Dakota, Tennessee, "
    "Texas, Utah, Vermont, Virginia, Washington, West Virginia, Wisconsin, Wyoming"
).split(", ")
# The model sees a ranked sample of the reports, so only code may compare or count them.
_COMPARISON = re.compile(
    r"\b(?:how many|average|percentage|deadliest|costliest"
    r"|(?:total|highest|largest|biggest|strongest|fastest|lowest|smallest|weakest)(?:\s+[\w-]+){0,3}?\s+(?:hail\w*|winds?|gusts?"
    r"|speeds?|sizes?|damages?|deaths?|injur\w*|fatalit\w*|numbers?|counts?|ratings?|reports?"
    r"|tornado\w*|storms?))\b",
    re.I,
)
_EXCLUDES = (
    r"outside(?: of)?|except(?: for| in)?|excluding|other than|besides|apart from|not (?:in|from)"
)
_NEGATIVE = re.compile(rf"\b(?:{_EXCLUDES}|no|not|non|without|never|else|exclude)\b|n['’]t\b", re.I)
_GROUP = re.compile(
    r"(?:percent(?:age)?|%|share|proportion|fraction) of (.*?)\b(?:ha[ds]|have|were|was|are|is|did"
    r"|do|recorded|mention\w*|involve\w*|include\w*|cause[ds]?|c[ao]me|occurred|happened|show\w*"
    r"|describe\w*|resulted|contain\w*|state|stated)\b",
    re.I,
)

# --- Periods -----------------------------------------------------------------------------

_MONTHS = [dt.date(2000, n, 1).strftime("%B") for n in range(1, 13)]
_BEFORE_PERIOD = "in|during|since|after|before|until|through|of|from|to|by|and|between"
_NAMES = "|".join(f"{m}|{m[:3]}" for m in _MONTHS if m not in ("March", "May")) + "|March|Mar|Sept"
_PERIOD = re.compile(
    r"\b(?P<iso>20\d\d-\d\d-\d\d)\b"
    r"|\b(?P<us>\d{1,2}/\d{1,2}/20\d\d)\b"
    r"|(?:\b(?P<early>\d{1,2})(?:st|nd|rd|th) (?:of )?)?"
    # "May" also starts a question, and "march" is also a verb.
    rf"\b(?P<month>{_NAMES}|(?<!^)May)\b\.?"
    r"(?: (?P<day>\d{1,2})(?:st|nd|rd|th)?\b(?![,.]?\d))?(?:,? (?:of )?(?P<year>20\d\d)\b)?"
    r"|(?<![\w$./,-])(?<!than )(?<!least )(?<!most )(?<!over )(?<!above )(?<!exceeding )"
    r"(?P<only>20\d\d)\b(?![/-]|[,.]\d| (?:mph|knots|kts|dollars|people|homes|deaths|injuries))"
)
_VAGUE = re.compile(
    r"\b(?:spring|summer|fall|autumn|winter|season|quarter of|half|early|late|mid|middle|end of"
    r"|start of|beginning of|week\w*|\d{1,2} (?:January|February|March|April|May|June|July|August"
    r"|September|October|November|December))\b",
    re.I,
)
_RELATIVE = re.compile(
    r"\b(after|since|starting(?: in| on)?|from|before|prior to|until|till|through|by)\s+$", re.I
)

type Span = tuple[dt.date | None, dt.date | None]  # both ends included, None is open


class _Period(NamedTuple):
    start: dt.date
    end: dt.date
    relative: str
    position: int


def _bounds(match: re.Match, year: int) -> tuple[dt.date, dt.date]:
    """Raise ValueError for a date that does not exist."""
    if match["iso"]:
        day = dt.date.fromisoformat(match["iso"])
        return day, day
    if match["us"]:
        month, number, year = map(int, match["us"].split("/"))
        return dt.date(year, month, number), dt.date(year, month, number)
    if match["only"]:
        return dt.date(int(match["only"]), 1, 1), dt.date(int(match["only"]), 12, 31)
    month = next(n for n, name in enumerate(_MONTHS, 1) if name.startswith(match["month"][:3]))
    if number := match["day"] or match["early"]:
        return dt.date(year, month, int(number)), dt.date(year, month, int(number))
    following = dt.date(year + month // 12, month % 12 + 1, 1)
    return dt.date(year, month, 1), following - dt.timedelta(days=1)


def _asked(question: str, matches: list[re.Match], year: int) -> list[Span]:
    """Return the periods that the question can mean, if a month without a year is in `year`."""
    years = [match["year"] or match["only"] for match in matches]
    year = int(next((y for y in reversed(years) if y), year))
    day = dt.timedelta(days=1)
    plain, low, high = [], [], []
    for match in matches:
        start, end = _bounds(match, int(match["year"] or year))
        before = _RELATIVE.search(question[: match.start()])
        word = before[1].lower().split()[0] if before else ""
        if re.match(r"\s+(?:or later|onwards?|and later)\b", question[match.end() :]):
            word = "since"
        if word == "after":
            low.append(end + day)
        elif word in ("since", "starting", "from"):
            low.append(start)
        elif word in ("before", "prior"):
            high.append([start - day])
        elif word in ("until", "till", "by"):
            high.append([end, start - day])  # common use differs on whether it is included
        elif word == "through":
            high.append([end])
        else:
            plain.append(_Period(start, end, word, match.start()))
    if len(plain) > 1:
        joined = question[plain[0].position : plain[-1].position]
        ranged = re.search(r"\bbetween\s+$", question[: plain[0].position]) or re.search(
            r"\b(?:to|through)\b|[-–—]", joined
        )
        ordered = sorted(plain)
        gap = any(b.start > a.end + day for a, b in zip(ordered, ordered[1:], strict=False))
        if gap and not ranged:
            raise ValueError("the question names separate periods; ask which one in clarification")
    first = max(low) if low else min((p.start for p in plain), default=None)
    last = [max(p.end for p in plain)] if plain else [None]
    return [(first, end) for end in (high[0] if high else last)]


def _planned(conditions: list[Condition]) -> Span:
    """Return the days that the date filters select, with both ends included."""
    day = dt.timedelta(days=1)
    low, high = [], []
    for item in conditions:
        values = item.value if item.op == "in" else [item.value]
        if item.op in ("eq", "in", "gt", "gte"):
            low.append(min(values) + (day if item.op == "gt" else 0 * day))
        if item.op in ("eq", "in", "lt", "lte"):
            high.append(max(values) - (day if item.op == "lt" else 0 * day))
    return max(low, default=None), min(high, default=None)


def _check_period(query: Query, question: str, first: dt.date, last: dt.date) -> None:
    text = re.sub(
        rf"\b({_BEFORE_PERIOD}) (march|may)\b", lambda m: f"{m[1]} {m[2].title()}", question
    )
    for name in _MONTHS:
        if name not in ("March", "May"):
            text = re.sub(rf"\b{name}\b", name, text, flags=re.I)
    text = re.sub(r"\bSD-\d+\b", " ", text, flags=re.I)
    matches = list(_PERIOD.finditer(text))
    if not matches:
        return
    used = [i for i in query.filters if i.field == "date"]
    used = used or [i for i in query.percentage_of if i.field == "date"]
    if _VAGUE.search(text):
        if not used:
            raise ValueError("the question states a period; add date filters for it")
        return
    years = {first.year, last.year, *range(first.year, last.year)}
    try:
        asked = [span for year in sorted(years) for span in _asked(text, matches, year)]
    except ValueError as error:
        if "periods" in str(error):
            raise
        return  # not a date, such as February 30

    def inside(span: Span) -> Span:
        return max(span[0] or first, first), min(span[1] or last, last)

    planned = _planned(used)
    covered = inside(planned)
    if planned in asked or (covered[0] <= covered[1] and covered in map(inside, asked)):
        return
    low, high = asked[0]
    wanted = [f"date gte {low}"] if low else []
    wanted += [f"date lt {high + dt.timedelta(days=1)}"] if high else []
    raise ValueError(f"the date filters do not match the question; use {' and '.join(wanted)}")


# --- Places, figures and groups ----------------------------------------------------------


def _check_states(items: list[Condition], question: str) -> list[str]:
    """Return the states that the question names and the plan leaves out or turns around."""
    places = [item for item in items if item.field == "state"]
    kept = {
        str(value).casefold()
        for item in places
        if item.op in ("eq", "in")
        for value in (item.value if item.op == "in" else [item.value])
    }
    dropped = {str(item.value).casefold() for item in places if item.op == "ne"}
    excluding = re.search(rf"\b(?:{_EXCLUDES})\b", question, re.I)
    wrong = []
    for state in _STATES:
        # "Texas County", "Kansas City" and "Ohio River" are not the state.
        name = (
            rf"(?<!West )\b{state}\b"
            r"(?!,? (?:and [\w ]+ )?(?:County|Counties|Parish|City|River|D\.?C))"
        )
        if not re.search(name, question, re.I):
            continue
        if re.search(rf"\b(?:{_EXCLUDES})\s+(?:the )?{name}", question, re.I):
            fits = state.casefold() in dropped or (kept and state.casefold() not in kept)
        else:
            fits = state.casefold() in kept or (excluding and state.casefold() in dropped)
        if not fits:
            wrong.append(state)
    return wrong


def _check_percentage(query: Query, question: str) -> None:
    """Keep the group, which is the denominator, apart from the condition."""
    if any(item in query.filters for item in query.percentage_of):
        raise ValueError("the same condition is in filters and percentage_of; keep one of them")
    fields = {item.field for item in query.percentage_of}
    places = fields & {"state", "county", "date", "id"}
    if places and fields - places:
        raise ValueError(f"put {', '.join(sorted(places))} in filters, not in percentage_of")
    group = _GROUP.search(question)
    if not group:
        return
    for item in query.percentage_of:
        values = item.value if isinstance(item.value, list) else [item.value]
        named = any(str(value).casefold() in group[1].casefold() for value in values if value)
        if named or (item.field == "date" and _PERIOD.search(group[1])):
            raise ValueError(
                f"{item.field} describes the group in the question; put it in filters, and put "
                "the condition whose share is asked in percentage_of"
            )


def check_conditions(query: Query, question: str, first: dt.date, last: dt.date) -> None:
    """Raise ValueError if the plan ignores or changes a condition that the question states."""
    plan = query.plan
    if plan.route not in ("analytical", "hybrid", "retrieval"):
        return
    items = [*query.filters, *query.percentage_of]
    by_id = any(item.field == "id" for item in query.filters)
    if plan.route == "retrieval" and not by_id and _COMPARISON.search(question):
        raise ValueError(
            "a text search cannot count, total, average or find an extreme; use analytical, or "
            "hybrid to describe the result too, or unsupported if the detail is not a field"
        )
    for item in items:
        if item.op == "ne" and item.value != 0 and not _NEGATIVE.search(question):
            raise ValueError(f"the question does not exclude {item.value}; use eq for {item.field}")
        if item.op == "eq" and item.field != "damaged":
            others = [i for i in query.filters if i.op == "eq" and i.field == item.field]
            if any(other.value != item.value for other in others):
                raise ValueError(f"one report has one {item.field}; use in with a list of values")
    _check_percentage(query, question)
    _check_period(query, question, first, last)

    missing = _check_states(items, question)
    ids = {str(v).upper() for i in items if i.field == "id" for v in _values(i)}
    missing += [i for i in re.findall(r"\bSD-\d+\b", question, re.I) if i.upper() not in ids]
    if plan.route != "retrieval":
        if not any(item.field == "tornado_rating" for item in items):
            missing += re.findall(r"\bEF[\s-]?[0-5]\b", question, re.I)
        for field in sorted(NUMERIC):
            used = {value for item in items if item.field == field for value in _values(item)}
            for figure in stated_for(field, question):
                sure = figure.counts == field if field in COUNTS else figure.unit
                if sure and figure.value.quantize(STORED) not in used:
                    missing.append(f"{field} {figure.value.normalize():f}")
    if missing:
        raise ValueError(
            f"the question states {', '.join(missing)}, but no filter uses it that way; "
            "correct the filters"
        )


def _values(item: Condition) -> list:
    return item.value if isinstance(item.value, list) else [item.value]
