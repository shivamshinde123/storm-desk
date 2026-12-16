"""Check a typed plan against the plain conditions in its question.

A plan can be valid and still ignore a condition, or put it in the wrong place. The answer would
then be exact for the wrong reports. These checks read only plain forms, so the filters are also
shown under every answer.
"""

import datetime as dt
import re
from typing import get_args

from backend.analytics.engine import Condition, Query, stored
from backend.ingestion.normalize import stated, stated_for
from backend.schemas.plan import COUNTS, NUMERIC
from backend.schemas.storm import EventType

# A state without reports must not be dropped either, so this list is not read from the data.
STATES = (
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
    r"|what(?:'s| is| was| were| are) the total|total loss\b(?=.*\b(?:dollars?|usd|cost|amount)\b)"
    r"|(?:total(?!\s+(?:loss|destruction)\b)|highest|largest|biggest|strongest|fastest|lowest|smallest|weakest)"
    r"(?:\s+[\w-]+){0,3}?\s+(?:hail\w*|winds?|gusts?"
    r"|speeds?|sizes?|damages?|deaths?|injur\w*|fatalit\w*|numbers?|counts?|ratings?|reports?"
    r"|tornado\w*|storms?))\b",
    re.I,
)
# A calculation without the event of its question covers every report.
_EVENTS = {
    name: re.compile(rf"\b{r'[\s-]+'.join(map(re.escape, name.split()))}(?:e?s)?\b", re.I)
    for name in get_args(EventType)
}
# "The largest hail" is a measure, which other events report too, but "hail reports" selects them.
_EVENT_FIELDS = {
    "Hail": "hail_size_in",
    "Tornado": "tornado_rating",
    "High Wind": "wind_speed_mph",
    "Strong Wind": "wind_speed_mph",
    "Thunderstorm Wind": "wind_speed_mph",
}
_COHORT = re.compile(r"[\s-]*(?:reports?|events?|categor(?:y|ies)|types?)\b", re.I)
_COHORT_BEFORE = re.compile(r"\b(?:reports?|events?) of (?:the )?$", re.I)
# "Excluding tornadoes and hail" excludes both.
_AND = re.compile(r"\s*(?:,|,?\s*(?:and|or|nor))\s+(?:the\s+)?", re.I)
_HYPHENS = re.compile("[\u2010-\u2015\u2212]")
# The description of a hybrid question, as in "and what role did flood water play?"
_DESCRIPTION = re.compile(
    r"(?:,?\s+and\s+|[?.!]\s+)(?:please\s+|(?:can|could|would)\s+you\s+(?:please\s+)?)?"
    r"(?:what|how|why|who|where|which|describe|explain|tell)\b",
    re.I,
)
_OTHERS = re.compile(
    r"\bthan (?:any |all |every |each )?(?:of )?(?:the )?"
    r"(?:others|rest|other (?:\w+ )?(?:reports?|ones|storms?|events?))\b",
    re.I,
)
_EXCLUDES = (
    r"outside(?: of)?|except(?: for| in)?|excluding|other than|besides|apart from|not (?:in|from)"
)
# "Other than tornadoes", "excluding the hail" and "non-tornado" exclude the event that follows.
_EXCLUDED = re.compile(rf"\b(?:{_EXCLUDES}|not|non|\w+n['’]t)[\s-]+(?:the\s+)?$", re.I)
_NEGATIVE = re.compile(rf"\b(?:{_EXCLUDES}|no|not|non|without|never|else|exclude)\b|n['’]t\b", re.I)
_GROUP = re.compile(
    r"(?:percent(?:age)?|%|share|proportion|fraction) of (.*?)\b(?:ha[ds]|have|were|was|are|is|did"
    r"|do|recorded|mention\w*|involve\w*|include\w*|cause[ds]?|c[ao]me|occurred|happened|show\w*"
    r"|describe\w*|resulted|contain\w*|state|stated)\b",
    re.I,
)

# --- Periods -----------------------------------------------------------------------------

MONTHS = [dt.date(2000, n, 1).strftime("%B") for n in range(1, 13)]
_BEFORE_PERIOD = "in|during|since|after|before|until|through|of|from|to|by|and|between"
_NAMES = "|".join(f"{m}|{m[:3]}" for m in MONTHS if m not in ("March", "May")) + "|March|Mar|Sept"
PERIOD = re.compile(
    r"\b(?P<iso>20\d\d-\d\d-\d\d)\b"
    r"|\b(?P<us>\d{1,2}/\d{1,2}/20\d\d)\b"
    r"|(?:\b(?P<early>\d{1,2})(?:st|nd|rd|th) (?:of )?)?"
    # "May" also starts a question, and "march" is also a verb.
    rf"\b(?P<month>{_NAMES}|(?<!^)May)\b\.?"
    r"(?: (?P<day>\d{1,2})(?:st|nd|rd|th)?\b(?![,.]?\d))?(?:,? (?:of )?(?P<year>20\d\d)\b)?"
    r"|(?<![\w$./,-])(?<!than )(?<!least )(?<!most )(?<!over )(?<!above )(?<!exceeding )"
    r"(?P<only>20\d\d)\b(?![/-]|[,.]\d| (?:mph|knots|kts|dollars|people|homes|deaths|injuries))"
)
# The exact days of these are not worked out here, so the filters only have to be near them.
_VAGUE = re.compile(
    r"\b(?:spring|summer|fall|autumn|winter|season|Q[1-4]|quarter of|half|early|late|mid|middle"
    r"|(?:first|second|third|fourth|last) quarter|end of|start of|beginning of|around|about"
    r"|rest of|remainder of"
    r"|nights?|days?|week\w*"
    r"|\d{1,2} (?:January|February|March|April|May|June|July|August|September|October|November"
    r"|December))\b",
    re.I,
)
MORE_DAYS = re.compile(
    r"\s*(?:,|to|through|and|or|&|[-–—])\s*(?:and |or )?\d{1,2}(?:st|nd|rd|th)?\b"
)
_BEFORE_YEAR = re.compile(
    r"(?:^|\b(?:in|during|of|for|from|since|after|before|until|till|through|by|to|and|or|between"
    r"|than|the|all|which|many|throughout|later|earlier|any|year))\s*$",
    re.I,
)
RELATIVE = re.compile(
    r"\b(?P<since>(?:on|in) or after|no earlier than|not before|since|from"
    r"|starting(?: in| on| from)?)\s+$"
    r"|\b(?P<through>(?:on|in) or before|no later than|not after|through)\s+$"
    r"|\b(?P<after>after|later than)\s+$|\b(?P<before>before|prior to|earlier than)\s+$"
    r"|\b(?P<until>until|till|by)\s+$",
    re.I,
)

type Span = tuple[dt.date | None, dt.date | None]  # both ends included, None is open


def name_months(text: str) -> str:
    """Capitalize the months, where the word is surely a month."""
    text = re.sub(
        rf"\b({_BEFORE_PERIOD}) (march|may)\b", lambda m: f"{m[1]} {m[2].title()}", text
    )
    for name in MONTHS:
        if name not in ("March", "May"):
            text = re.sub(rf"\b{name}\b", name, text, flags=re.I)
    return text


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
    month = next(n for n, name in enumerate(MONTHS, 1) if name.startswith(match["month"][:3]))
    if number := match["day"] or match["early"]:
        return dt.date(year, month, int(number)), dt.date(year, month, int(number))
    following = dt.date(year + month // 12, month % 12 + 1, 1)
    return dt.date(year, month, 1), following - dt.timedelta(days=1)


def _asked(question: str, matches: list[re.Match], year: int) -> list[Span]:
    """Return the periods that the question can mean, if a month without a year is in `year`."""
    years = [match["year"] or match["only"] for match in matches]
    year = int(next((y for y in reversed(years) if y), year))
    if any(match["month"] and not match["year"] for match in matches):
        # "In 2025, how many were in March?" asks about March.
        matches = [match for match in matches if not match["only"]]
    day = dt.timedelta(days=1)
    plain, low, high = [], [], []
    for match in matches:
        start, end = _bounds(match, int(match["year"] or year))
        before = RELATIVE.search(question[: match.start()])
        word = before.lastgroup if before else ""
        if re.match(r"\s+(?:or later|onwards?|and later)\b", question[match.end() :]):
            word = "since"
        if word == "after":
            low.append(end + day)
        elif word == "since":
            low.append(start)
        elif word == "before":
            high.append([start - day])
        elif word == "until":
            high.append([end, start - day])  # common use differs on whether it is included
        elif word == "through":
            high.append([end])
        else:
            plain.append((start, end, match.start()))
    if len(plain) > 1:
        joined = question[plain[0][2] : plain[-1][2]]
        ranged = re.search(r"\bbetween\s+$", question[: plain[0][2]]) or re.search(
            r"\b(?:to|through)\b|[-–—]", joined
        )
        ordered = sorted(plain)
        gap = any(b[0] > a[1] + day for a, b in zip(ordered, ordered[1:], strict=False))
        if gap and not ranged:
            raise ValueError("the question names separate periods; ask which one in clarification")
    first = max(low) if low else min((p[0] for p in plain), default=None)
    last = [max(p[1] for p in plain)] if plain else [None]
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


def _check_period(
    question: str, used: list[Condition], first: dt.date, last: dt.date
) -> None:
    """Refuse date filters that cannot be what the question asks. `used` holds only those."""
    text = name_months(question)
    text = re.sub(r"\bSD-\d+\b", " ", text, flags=re.I)
    matches = list(PERIOD.finditer(text))
    if not matches:
        return
    kept = [
        m for m in matches if not re.search(rf"\b(?:{_EXCLUDES})\s+$", text[: m.start()], re.I)
    ]
    if len(kept) < len(matches):
        if not any(item.op == "ne" for item in used):
            raise ValueError("the question excludes a day; use date ne for it")
        if not kept:
            return
        matches, used = kept, [item for item in used if item.op != "ne"]
    years = range(first.year, last.year + 1)
    try:
        bounds = [[_bounds(match, int(match["year"] or y)) for match in matches] for y in years]
    except ValueError:
        return  # not a date, such as February 30

    def inside(span: Span) -> Span:
        return max(span[0] or first, first), min(span[1] or last, last)

    if all(match["iso"] or match["us"] or match["day"] or match["early"] for match in matches):
        days = [sorted({start for start, _ in spans}) for spans in bounds]
        if len(used) == 1 and used[0].op == "in" and sorted(set(used[0].value)) in days:
            return
    planned = _planned(used)
    covered = inside(planned)
    loose = _VAGUE.search(text) or any(
        MORE_DAYS.match(text, match.end())
        if match["day"]
        else match["only"] and not _BEFORE_YEAR.search(text[: match.start()])
        for match in matches
    )
    if loose:
        month = dt.timedelta(days=31)
        near = any(
            (planned[0] or first) <= end + month and (planned[1] or last) >= start - month
            for spans in bounds
            for start, end in spans
        )
        if not used or not near:
            raise ValueError("the question states a period; add the date filters for it")
        return
    asked = [span for year in years for span in _asked(text, matches, year)]
    if planned in asked or (covered[0] <= covered[1] and covered in map(inside, asked)):
        return
    low, high = asked[0]
    wanted = [f"date gte {low}"] if low else []
    wanted += [f"date lt {high + dt.timedelta(days=1)}"] if high else []
    raise ValueError(f"the date filters do not match the question; use {' and '.join(wanted)}")


def _check_periods(query: Query, question: str, first: dt.date, last: dt.date) -> None:
    group = [item for item in query.filters if item.field == "date"]
    share = [item for item in query.percentage_of if item.field == "date"]
    phrase = _GROUP.search(question)
    if share and phrase:
        # "What percentage of the reports in 2025 came in March?" has two periods.
        _check_period(phrase[1], group, first, last)
        _check_period(question[phrase.end(1) :], share, first, last)
    else:
        _check_period(question, group or share, first, last)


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
    for state in STATES:
        # "Texas County", "Kansas City" and "Ohio River" are not the state.
        name = (
            rf"(?<!West )(?<!the County of )\b{state}\b"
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


_COUNT_WORDS = {"deaths": r"\b(?:deaths?|fatal\w*|killed)\b", "injuries": r"\binjur\w*"}


def _check_percentage(query: Query, question: str) -> None:
    """Keep the group, which is the denominator, apart from the condition."""
    if any(item in query.filters for item in query.percentage_of):
        raise ValueError("the same condition is in filters and percentage_of; keep one of them")
    phrase = _GROUP.search(question)
    if not phrase:
        return
    group, rest = phrase[1], question[phrase.end(1) :]

    def describes_group(item: Condition) -> bool:
        if item.field == "date":
            return bool(PERIOD.search(group)) and not PERIOD.search(rest)
        if item.field in NUMERIC:
            words = _COUNT_WORDS.get(item.field)
            if words and re.search(words, group, re.I) and not re.search(words, rest, re.I):
                return True
            return any(stored(f.value) in _values(item) for f in stated_for(item.field, group))
        return any(str(value).casefold() in group.casefold() for value in _values(item) if value)

    filtered = {item.field for item in query.filters}  # such a group is already narrowed
    for item in query.percentage_of:
        if item.field not in filtered and describes_group(item):
            raise ValueError(
                f"{item.field} describes the group in the question; put it in filters, and put "
                "the condition whose share is asked in percentage_of"
            )


def check_conditions(query: Query, question: str, first: dt.date, last: dt.date) -> None:
    """Raise ValueError if the plan ignores or changes a condition that the question states."""
    plan = query.plan
    if plan.route not in ("analytical", "hybrid", "retrieval"):
        return
    named = _named_ids(question)
    others = _OTHERS.search(question)
    # In a text search, "closed longer than the others" can compare the roads of one report.
    reference = re.search(r"\bsame [\w ]+ as (?:\w+ ){0,3}SD-\d", question, re.I) or (
        others and (plan.route != "retrieval" or re.search(r"\breports?\b", others[0], re.I))
    )
    if reference and len(named) == 1:
        raise ValueError(
            "no filter can compare with another report; use unsupported with "
            "unmodeled_calculation"
        )
    items = [*query.filters, *query.percentage_of]
    for item in items:
        # An invented ID would search one report that nobody asked about. "Report 12" is SD-0012.
        if item.field == "id" and item.op in ("eq", "in"):
            for report_id in _values(item):
                if not _named(report_id, question):
                    raise ValueError(f"the question does not name {report_id}; leave out this ID")
    by_id = any(item.field == "id" and item.op in ("eq", "in") for item in query.filters)
    if plan.route == "retrieval" and (not by_id or len(named) > 1) and _COMPARISON.search(question):
        raise ValueError(
            "a text search cannot count, total, average or find an extreme; use analytical, or "
            "hybrid to describe the result too, or unsupported if the detail is not a field"
        )
    for item in items:
        if item.op == "ne" and item.value != 0 and not _NEGATIVE.search(question):
            raise ValueError(f"the question does not exclude {item.value}; use eq for {item.field}")
    for group in (query.filters, query.percentage_of):
        # Two filters of one group on one field must both hold, so Tornado and Hail select nothing.
        for item in group:
            if item.op in ("eq", "in") and item.field != "damaged" and any(
                other.op in ("eq", "in") and other.field == item.field and other.value != item.value
                for other in group
            ):
                raise ValueError(f"one report has one {item.field}; use in with a list of values")
    _check_percentage(query, question)
    _check_periods(query, question, first, last)

    missing = _check_states(items, question)
    ids = {_number(v) for i in items if i.field == "id" for v in _values(i)}
    missing += [f"SD-{n:04d}" for n in sorted(named - ids)]
    if plan.route != "retrieval":
        missing += _check_events(query, question)
        if not any(item.field == "tornado_rating" for item in items):
            missing += re.findall(r"\bEF[\s-]?[0-5]\b", question, re.I)
        if not any(item.field == "wind_speed_mph" for item in items):
            # The engine asks for mph if the plan has the filter.
            speeds = [f for f in stated(question) if f.unit in ("km/h", "m/s")]
            missing += [f"{speed.value} {speed.unit}" for speed in speeds]
        for field in sorted(NUMERIC):
            used = {value for item in items if item.field == field for value in _values(item)}
            for figure in stated_for(field, question):
                sure = figure.counts == field if field in COUNTS else figure.unit
                if sure and stored(figure.value) not in used:
                    missing.append(f"{field} {figure.value.normalize():f}")
    if missing:
        raise ValueError(
            f"the question states {', '.join(missing)}, but no filter uses it that way; "
            "correct the filters"
        )


def _check_events(query: Query, question: str) -> list[str]:
    """Return the events that a calculation names and its plan leaves out or turns around.

    Raise ValueError for an event value that the question does not name.
    """
    plan, items = query.plan, [*query.filters, *query.percentage_of]
    chosen = [
        v for i in query.filters if i.field == "id" and i.op in ("eq", "in") for v in _values(i)
    ]
    # "Was SD-0001 a tornado?" names its report, but "tornado reports among them" is a cohort.
    by_id = len(chosen) == 1 and _named(chosen[0], question)
    text = _HYPHENS.sub("-", question)
    if plan.route == "hybrid":
        text = _DESCRIPTION.split(text, maxsplit=1)[0]
    found = [(m, name) for name, word in _EVENTS.items() for m in word.finditer(text)]
    events = [item for item in items if item.field == "event_type"]
    kept = {v for item in events if item.op in ("eq", "in") for v in _values(item)}
    dropped = {v for item in events if item.op == "ne" for v in _values(item)}
    used = {item.field for item in items} | {plan.metric, *plan.group_by} - {None}
    missing, named, rest, last, excluding = [], set(), text, None, set()
    for m, name in sorted(found, key=lambda pair: pair[0].start()):
        if any(o.start() <= m.start() and m.end() <= o.end() and o[0] != m[0] for o, _ in found):
            continue  # "Flood" in "flash flood" is not named on its own
        named.add(name)
        rest = rest[: m.start()] + " " * len(m[0]) + rest[m.end() :]
        excluded = _EXCLUDED.search(text[: m.start()]) or (
            last and last[1] and _AND.fullmatch(text, last[0], m.start())
        )
        last = (m.end(), excluded)
        after = _COHORT.match(text, m.end())
        cohort = after or _COHORT_BEFORE.search(text[: m.start()])
        if excluded:
            excluding.add(name)
            ok = name in dropped
        elif cohort and not (by_id and after and not after[0].strip(" -").lower().endswith("s")):
            ok = name in kept  # but "tornado report SD-0001" and "a Hail event?" name one report
        else:
            measure = _EVENT_FIELDS.get(name) in used
            ok = name in kept or "event_type" in plan.group_by or measure or by_id
        if not ok and name not in missing:
            missing.append(name)
    # "Tornado reports" with Tornado and Hail counts hail reports too, and "flash flood" is not
    # Flood: the words of a value must stand outside the events that the question names.
    for value in sorted(dropped & named - excluding):
        raise ValueError(f"the question does not exclude {value}; leave it out of event_type")
    for value in sorted((kept | dropped) - named) if named else []:
        words = re.findall(r"[a-z]{4,}", value.lower())
        if not any(re.search(rf"\b{word}", rest, re.I) for word in words):
            raise ValueError(f"the question does not name {value}; leave it out of event_type")
    return missing


def _named_ids(question: str) -> set[int]:
    """Return the numbers of the reports that a question names: SD-0012, "reports 12 and 14"."""
    named = {int(n) for n in re.findall(r"\bSD-(\d+)\b", question, re.I)}
    pattern = (
        r"\breports?\s+(?:ids?\s+|numbers?\s+|no\.\s*)?"
        r"((?:#?\d+(?![\d/:]|[.-]\d)(?:\s*,\s*(?:(?:and|or)\s+)?|\s*&\s*|\s+(?:and|or)\s+)?)+)"
    )
    for group in re.findall(pattern, question, re.I):
        named |= {int(n) for n in re.findall(r"\d+", group)}
    return named


def _named(report_id: object, question: str) -> bool:
    """Whether the question names the report, as SD-0012, "report 12" or its own ID."""
    value = str(report_id).upper()
    if re.fullmatch(r"SD-\d{4}", value):
        return _number(value) in _named_ids(question)
    return re.search(rf"(?<![\w-]){re.escape(value)}(?![\w-])", question, re.I) is not None


def _number(report_id: object) -> int:
    return int(re.sub(r"\D", "", str(report_id)) or -1)


def _values(item: Condition) -> list:
    return item.value if isinstance(item.value, list) else [item.value]
