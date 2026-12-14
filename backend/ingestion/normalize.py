"""Check raw candidates against one narrative and normalize them.

These checks establish that a quote is verbatim, that the raw value and unit stand together
in it, and that nearby words do not contradict the field. They cannot establish that the
model understood the report. Semantic review stays separate.
"""

import difflib
import re
import unicodedata
from collections.abc import Iterator
from decimal import Decimal
from typing import NamedTuple, get_args

from pydantic import TypeAdapter, ValidationError

from backend.schemas.extraction import (
    AssetCandidate,
    CountCandidate,
    FieldResult,
    Measurement,
    MoneyCandidate,
    RatingCandidate,
    RawExtraction,
    Reading,
)
from backend.schemas.storm import DamagedAsset, EventType, Summary

KNOT_TO_MPH = Decimal("1.15")
# The assignment authorizes exactly these three comparisons.
HAIL_SIZE_IN = {
    "quarter": Decimal("1.00"),
    "golf ball": Decimal("1.75"),
    "baseball": Decimal("2.75"),
}

type Span = tuple[int, int]

# --- Numbers -----------------------------------------------------------------------------

_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen".split()
)
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_WORDS = {word: n for n, word in enumerate(_ONES)} | {
    word: n for n, word in zip(range(20, 100, 10), _TENS, strict=True)
}
_FRACTION_WORDS = {
    "half": Decimal("0.5"),
    "a half": Decimal("0.5"),
    "one half": Decimal("0.5"),
    "quarter": Decimal("0.25"),
    "one quarter": Decimal("0.25"),
    "three quarter": Decimal("0.75"),
    "three quarters": Decimal("0.75"),
}
_DIGITS = r"(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)"
_ANY_NUMBER = re.compile(rf"\d|\b(?:{'|'.join(_WORDS)})\b", re.I)


def _plain_fractions(text: str) -> str:
    """Write '1¾' as '1 3/4'."""
    return re.sub(
        "[¼-¾⅐-⅞]",
        lambda m: " " + unicodedata.normalize("NFKC", m[0]).replace("⁄", "/"),
        text,
    )


def parse_number(raw: str) -> Decimal | None:
    """Parse digits, separators, simple fractions and number words below one hundred."""
    text = _plain_fractions(raw).strip().lower()
    if re.fullmatch(_DIGITS, text):
        return Decimal(text.replace(",", ""))
    if fraction := re.fullmatch(r"(?:(\d+)[\s-]+)?(\d+)/([1-9]\d*)", text):
        whole, top, bottom = fraction.groups()
        return Decimal(whole or 0) + Decimal(top) / Decimal(bottom)
    text = re.sub(r"[\s-]+", " ", text)
    if text in _WORDS:
        return Decimal(_WORDS[text])
    if text in _FRACTION_WORDS:
        return _FRACTION_WORDS[text]
    whole, joined, part = text.partition(" and ")
    if joined and whole in _WORDS and part in ("a half", "one half"):
        return _WORDS[whole] + Decimal("0.5")
    tens, _, ones = text.partition(" ")
    if tens in _TENS and ones in _ONES[1:10]:
        return Decimal(_WORDS[tens] + _WORDS[ones])
    return None


# --- Locating evidence -------------------------------------------------------------------


def _occurrences(text: str, quote: str) -> Iterator[int]:
    start = text.find(quote)
    while start >= 0:
        yield start
        start = text.find(quote, start + 1)


def _token(raw: str) -> str:
    """Match raw text as a whole token. A digit may touch a unit, as in 60mph."""
    raw = raw.strip()
    if raw[-1].isalpha():
        tail = ("s?" if len(raw) > 3 else "") + "(?![a-z])"
    else:
        tail = r"(?!\d|[.,/]\d)"
    return rf"(?<![\w.])(?<!\d[,/]){re.escape(raw)}{tail}"


# The source contains a replacement character where a range dash was lost.
_DASHES = "-–—�"


def _locate(text: str, quote: str, low: str, high: str | None, unit: str | None) -> list[Span]:
    """Find where the quote states the value, range and unit together.

    No other number may stand between the value and its unit. That catches a value paired
    with another value's unit, and a range reported by its lower end only.
    """
    if not quote.strip() or not low.strip() or (high is not None and not high.strip()):
        return []
    pattern = _token(low)
    if high is not None:
        pattern += rf"(?P<range>[^\d]{{0,60}}?){_token(high)}"
    if unit:
        pattern += rf"(?P<gap>[^\d]{{0,25}}?){re.escape(unit.strip())}(?![a-z])"
    spans = []
    for match in re.finditer(pattern, quote, re.I):
        groups = match.groupdict()
        if _ANY_NUMBER.search(groups.get("gap") or ""):
            continue
        if high is not None and not re.search(
            rf"\b(?:to|and|through)\b|[{_DASHES}]", groups["range"], re.I
        ):
            continue
        spans += [(at + match.start(), at + match.end()) for at in _occurrences(text, quote)]
    return spans


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def _sentence(text: str, span: Span, previous: int = 0) -> str:
    """Return the sentence around a span, with this many earlier sentences."""
    breaks = [m.end() for m in re.finditer(r"(?<=[.!?])\s+|\n+", text)]
    before = [0, *(b for b in breaks if b <= span[0])]
    after = [b for b in breaks if b >= span[1]]
    return text[before[max(0, len(before) - 1 - previous)] : after[0] if after else len(text)]


_LOWER_BEFORE = re.compile(
    r"(?:at least|(?:greater|more|larger|bigger|higher) than|over|above|exceed\w*|in excess of"
    r"|[>≥])\s*(?:an?\s+)?\$?\s*$",
    re.I,
)
_LOWER_AFTER = re.compile(r"\s*(?:plus\b|\+|or (?:more|higher|greater|larger)\b)", re.I)
_UPPER_BEFORE = re.compile(
    r"(?:under|below|(?:less|smaller|fewer|weaker) than|[<≤])\s*(?:an?\s+)?\$?\s*$", re.I
)


def _bounded(text: str, span: Span, quote: str, value: Decimal) -> Reading:
    """Read limit wording from the narrative itself, whatever the model reported."""
    before = text[max(0, span[0] - 30) : span[0]]
    if _UPPER_BEFORE.search(before):
        return Reading(
            quote=quote, status="ambiguous", value=value, note="stated only as an upper limit"
        )
    lower = _LOWER_BEFORE.search(before) or _LOWER_AFTER.match(text, span[1])
    note = "stated as a lower bound" if lower else None
    return Reading(quote=quote, status="known", value=value, note=note)


def _rejected(quote: str, reason: str) -> Reading:
    return Reading(quote=quote, status="rejected", note=reason)


def quote_problem(text: str, quote: str) -> str | None:
    if not quote.strip():
        return "the quote is blank"
    if quote not in text:
        # Point at the real wording. The model must still copy it, and it is checked again.
        near = difflib.get_close_matches(quote, _sentences(text), n=1)
        hint = f"; the closest sentence is {near[0]!r}" if near else ""
        return "the quote is not an exact excerpt of the narrative" + hint
    return None


def _qualified(item: Measurement | CountCandidate | MoneyCandidate, reading: Reading) -> Reading:
    """Keep a verbatim qualifier. Drop an invented one and say so."""
    if not item.qualifier or not item.qualifier.strip():
        return reading
    if item.qualifier in reading.quote:
        return reading.model_copy(update={"qualifier": item.qualifier})
    note = "; ".join(filter(None, (reading.note, "dropped a qualifier absent from the quote")))
    return reading.model_copy(update={"note": note})


# --- Shared outcomes ---------------------------------------------------------------------


def _rejections(readings: list[Reading]) -> FieldResult | None:
    """Leave the field unresolved if any candidate is invalid, since it could have won."""
    problems = [f"{r.quote!r}: {r.note}" for r in readings if r.status == "rejected"]
    if not problems:
        return None
    return FieldResult(status="failed", notes=problems, repairs=problems, candidates=readings)


def _unlisted(readings: list[Reading], mentions: list[str]) -> FieldResult:
    problem = (
        f"the narrative also states {', '.join(map(repr, mentions))}, which no candidate covers; "
        "list it, using another context if it does not belong to this field"
    )
    return FieldResult(status="ambiguous", notes=[problem], repairs=[problem], candidates=readings)


def _known(reading: Reading, readings: list[Reading], note: str | None = None) -> FieldResult:
    assert reading.value is not None
    excluded = [
        r
        for r in readings
        if r.status == "excluded" and r.value is not None and r.value > reading.value
    ]
    notes = [n for n in (reading.note, note) if n]
    notes += [f"a larger value was excluded: {r.quote!r} ({r.note})" for r in excluded]
    return FieldResult(
        status="known",
        value=reading.value,
        quote=reading.quote,
        notes=notes,
        review=bool(excluded),
        candidates=readings,
    )


def _not_stated(readings: list[Reading]) -> FieldResult:
    # An exclusion rests on the model's judgement, so it needs confirmation.
    excluded = [r for r in readings if r.status == "excluded" and r.value is not None]
    return FieldResult(
        status="not_stated",
        notes=[f"excluded {r.quote!r}: {r.note}" for r in excluded],
        review=bool(excluded),
        candidates=readings,
    )


# --- Wind and hail -----------------------------------------------------------------------

_MPH = r"mph|m\.p\.h\.|miles per hour"
_KNOTS = r"knots?|kts?"
_INCHES = r"inch(?:es)?|in\.?|\""
_WIND_CONTEXT = re.compile(r"wind|gust|tornad|\bEF-?\s?[0-5]\b|microburst|downburst|squall", re.I)
_MOTION = re.compile(
    r"(?:travel\w*|mov(?:ing|ed)|driving|forward speed|speed limit)\s+(?:\w+\s+){0,3}$", re.I
)
_NOT_OBSERVED = re.compile(
    r"\b(?:threshold|criteri\w+|forecast\w*|expected|predicted|needed|required|warned)\b", re.I
)
_HAIL_CONTEXT = re.compile(r"hail|\bstones?\b", re.I)
_NOT_DIAMETER = re.compile(
    r"\s*(?:thick|deep|per hour|of (?:hail|rain|ice|snow|water|accum))", re.I
)
_VAGUE_SIZE = re.compile(
    r"(?:(?:very|extremely|large|larger|small|smaller|medium|giant|big|huge|severe|significant"
    r"|size|sized|hail|hailstones?|stones?|to|and|or)[\s-]*)+",
    re.I,
)
_RANGE_CONTINUES = re.compile(r"(?:[\s-]*siz\w*)?\s+to\s+(?!the\b)", re.I)
_HAIL_OBJECT = re.compile(r"[A-Za-z]+(?:[ -]+[A-Za-z]+)*")
_LARGEST = re.compile(r"\b(?:largest|biggest|maximum)\b", re.I)
_LARGER_BEFORE = re.compile(r"\b(?:larger|bigger)(?:[-\s]+siz\w*)?\s*$", re.I)
_CLAUSE_BREAK = re.compile(r"[;.!?]|\b(?:and|but|however|while|whereas|although|or)\b", re.I)
_LARGEST_AFTER = re.compile(
    r"\s*(?:[ -]*siz\w*)?(?:\s+(?:hail(?:stones?)?|stones?))?\s+(?:was|were)\s+(?:the\s+)?"
    r"(?:largest|biggest|maximum)\b", re.I
)


def _calls_largest(text: str, span: Span) -> bool:
    before = text[max(0, span[0] - 100) : span[0]]
    clause = _CLAUSE_BREAK.split(before)[-1]
    return bool(_LARGEST.search(clause) or _LARGEST_AFTER.match(text, span[1]))


def _descriptor(raw: str) -> str:
    """Canonicalize an object comparison, so 'Golf-ball sized' and 'golfballs' match."""
    text = re.sub(r"[\s-]+", " ", raw.strip().lower())
    text = re.sub(r"^(?:the )?(?:size of )?(?:an? )?", "", text)
    text = re.sub(r" size[ds]?$", "", text)
    return re.sub(r"^golfball", "golf ball", text).removesuffix("s")


def _wind_value(raw: str, unit: str) -> Decimal | None:
    value = parse_number(raw)
    if value is None:
        raise ValueError(f"{raw!r} must be only the number as written")
    if not unit:
        raise ValueError("raw_unit is missing")
    if re.fullmatch(_MPH, unit, re.I):
        return value
    if re.fullmatch(_KNOTS, unit, re.I):
        return value * KNOT_TO_MPH
    return None


def _hail_value(raw: str, unit: str) -> Decimal | None:
    inches = re.fullmatch(_INCHES, unit, re.I)
    value = Decimal(1) if inches and raw.strip().lower() in ("a", "an") else parse_number(raw)
    # "quarter inch" is a fraction. Without the unit, "quarter" is the coin.
    if (value is None or not inches) and (size := HAIL_SIZE_IN.get(_descriptor(raw))):
        return size
    if value is None:
        if re.search(r"\d", raw):
            raise ValueError(f"{raw!r} must be only the number as written")
        return None
    if not unit:
        raise ValueError("raw_unit is missing")
    if value <= 0:
        raise ValueError("hail size must be positive")
    return value if inches else None


def _measurement(text: str, item: Measurement, field: str) -> tuple[Reading, Span]:
    quote, nowhere = item.quote, (0, 0)
    if problem := quote_problem(text, quote):
        return _rejected(quote, problem), nowhere
    low, high, unit = item.raw_value, item.raw_high, (item.raw_unit or "").strip()
    # Models sometimes return "39 to 48" as one value.
    if high is None and (
        both := re.fullmatch(rf"\s*({_DIGITS})\s*(?:to|and|[{_DASHES}])\s*({_DIGITS})\s*", low)
    ):
        low, high = both.groups()
    if field == "hail" and re.fullmatch(r"siz\w*|hail|diameter", unit, re.I):
        unit = ""

    spans = _locate(text, quote, low, high, unit or None)
    if not spans:
        stated = " to ".join(filter(None, (low, high)))
        return _rejected(
            quote,
            f"it does not state {stated!r} together with unit {unit or None!r}; give both ends "
            "of a range, and copy the value and unit as written",
        ), nowhere

    observed = item.context == "observed"
    if observed:
        context = _WIND_CONTEXT if field == "wind" else _HAIL_CONTEXT
        spans = [s for s in spans if context.search(_sentence(text, s, previous=1))]
        if not spans:
            return _rejected(quote, f"the surrounding words do not describe {field}"), nowhere
    span = spans[0]
    if field == "hail":
        if all(_VAGUE_SIZE.fullmatch(end.strip()) for end in (low, high) if end is not None):
            return Reading(quote=quote, status="excluded", note="qualitative size only"), span
        if observed and _NOT_DIAMETER.match(text, span[1]):
            return _rejected(quote, "this is a depth or amount, not a hail diameter"), span
        if high is None and _RANGE_CONTINUES.match(text, span[1]):
            return _rejected(quote, "the range continues; give its upper end in raw_high"), span
    elif observed and _MOTION.search(text[max(0, span[0] - 50) : span[0]]):
        return _rejected(quote, "this is a speed of movement, not a wind speed"), span

    convert = _wind_value if field == "wind" else _hail_value
    try:
        ends = [convert(end, unit) for end in (low, high) if end is not None]
    except ValueError as error:
        return _rejected(quote, str(error)), span
    if not observed:
        note = f"the model classified this as {item.context}, not an observation"
        return Reading(quote=quote, status="excluded", value=ends[-1], note=note), span
    if ends[-1] is None:
        note = "no authorized conversion for this wording"
        # A range's supported lower end is kept: the unconverted size is above it.
        return Reading(quote=quote, status="unsupported", value=ends[0], note=note), span
    # An unconvertible lower end cannot raise the maximum.
    value = max(end for end in ends if end is not None)
    if field == "wind" and _NOT_OBSERVED.search(_sentence(text, span)):
        note = "nearby wording suggests a forecast or threshold"
        return Reading(quote=quote, status="ambiguous", value=value, note=note), span
    return _bounded(text, span, quote, value), span


def _wind_mentions(text: str) -> Iterator[tuple[Decimal | None, str]]:
    for match in re.finditer(
        rf"(?<![\w.])({_DIGITS})\s*-?\s*({_MPH}|{_KNOTS})(?![a-z])", text, re.I
    ):
        sentence = _sentence(text, match.span())
        if (
            _WIND_CONTEXT.search(sentence)
            and not _NOT_OBSERVED.search(sentence)
            and not _MOTION.search(text[max(0, match.start() - 50) : match.start()])
        ):
            yield _wind_value(match[1], match[2]), match[0]


def _hail_mentions(text: str) -> Iterator[tuple[Decimal | None, str]]:
    """Yield hail sizes in the narrative, with None for an unsupported comparison."""
    words = "|".join([*_WORDS, "an"])
    fraction = r"(?:\d+[\s-]+)?\d+/\d+"
    inches = rf"(?<![\w./])({fraction}|{_DIGITS}|{words})[\s-]*inch(?:es)?\b"
    for match in re.finditer(inches, text, re.I):
        if _HAIL_CONTEXT.search(_sentence(text, match.span())) and not _NOT_DIAMETER.match(
            text, match.end()
        ):
            yield parse_number(match[1]) or Decimal(1), match[0]
    compared = (
        r"\b([a-z]+(?:[\s-]+(?:balls?|dollars?))?)[\s-]+sized?\b(?!\s+of\b)"
        r"|\bsizes? of (?:an? )?([a-z]+(?: balls?)?)"
    )
    for match in re.finditer(compared, text, re.I):
        raw = match[1] or match[2]
        if not _HAIL_CONTEXT.search(_sentence(text, match.span())) or _VAGUE_SIZE.fullmatch(raw):
            continue
        if not re.fullmatch(r"in|inch(?:es)?|the|of|expected|its|their|least|similar", raw, re.I):
            yield HAIL_SIZE_IN.get(_descriptor(raw)), match[0]


def _hail_alternatives(item: Measurement) -> tuple[Measurement, ...]:
    if (item.raw_unit or "").strip():
        return (item,)
    if item.raw_high is None:
        values = re.split(r"\s+or\s+", item.raw_value.strip(), flags=re.I)
    else:
        values = [item.raw_value.strip(), item.raw_high.strip()]
    if len(values) < 2 or not all(_HAIL_OBJECT.fullmatch(value) for value in values):
        return (item,)
    # Split only when the original quote actually joins these objects with “or”.
    alternatives = r"\s+or\s+".join(_token(value) for value in values)
    if not re.search(alternatives, item.quote, re.I):
        return (item,)
    return tuple(item.model_copy(update={"raw_value": value, "raw_high": None}) for value in values)


def normalize_maximum(text: str, items: list[Measurement], field: str) -> FieldResult:
    """Select the largest supported wind (mph) or hail (inches) value after conversion."""
    if field == "hail":
        items = [alternative for item in items for alternative in _hail_alternatives(item)]
    located = [_measurement(text, item, field) for item in items]
    pairs = [
        (_qualified(item, reading), span)
        for item, (reading, span) in zip(items, located, strict=True)
    ]
    readings = [reading for reading, _ in pairs]
    if rejected := _rejections(readings):
        return rejected

    listed = [r.value for r in readings if r.value is not None]
    quoted = " ".join(r.quote for r in readings).casefold()
    missed = [
        mention
        for value, mention in (_wind_mentions if field == "wind" else _hail_mentions)(text)
        if (
            mention.casefold() not in quoted if value is None else not listed or value > max(listed)
        )
    ]
    if missed:
        return _unlisted(readings, missed)

    known = [pair for pair in pairs if pair[0].status == "known"]
    best = max(known, key=lambda pair: pair[0].value, default=(None, None))[0]
    blockers = []
    for reading, span in pairs:
        if reading.status == "unsupported":
            # "119 m/s (266 mph)": the narrative supplies its own equivalent.
            own = re.compile(r"[\s-]*(?:siz\w*)?\s*\([^)]*\)", re.I).match(text, span[1])
            if not own or not any(own.start() <= at < own.end() for _, (at, _end) in known):
                blockers.append((reading, span))
        elif reading.status == "ambiguous" and (best is None or reading.value > best.value):
            blockers.append((reading, span))
    if not blockers:
        return _known(best, readings) if best else _not_stated(readings)

    unresolved = [b for b, _ in blockers]
    notes = [f"a possibly larger value is unresolved: {b.quote!r} ({b.note})" for b in unresolved]
    unsupported = [pair for pair in blockers if pair[0].status == "unsupported"]
    if field == "hail" and best:
        # An explicit overall maximum settles wording that cannot be converted, unless the
        # narrative also calls that wording the largest.
        rival = any(
            _calls_largest(text, span)
            or _LARGER_BEFORE.search(text[max(0, span[0] - 30) : span[0]])
            for _, span in unsupported
        )
        # Otherwise export the largest convertible size for review (D-17). Stay unresolved if
        # the narrative itself shows a larger one, as "quarter to half dollar" does for 1.00.
        larger = rival or any(b.value is not None and b.value >= best.value for b in unresolved)
        if not larger:
            explicit = next(
                (r for r, span in known if r.value == best.value and _calls_largest(text, span)),
                None,
            )
            if explicit:
                return _known(explicit, readings, "the narrative calls this its largest size")
            result = _known(best, readings)
            return result.model_copy(update={"notes": [*result.notes, *notes], "review": True})
    return FieldResult(
        status="unsupported_normalization" if unsupported else "ambiguous",
        notes=notes,
        candidates=readings,
    )


# --- Casualties and property damage ------------------------------------------------------

_TOTAL = re.compile(r"\b(?:total\w*|combined|overall|altogether|in all)\b", re.I)


def _one_amount(text: str, readings: list[Reading]) -> FieldResult:
    """Select a single stated amount or an explicit total. Never add components."""
    if rejected := _rejections(readings):
        return rejected
    known = [r for r in readings if r.status == "known"]
    totals = [r for r in known if _TOTAL.search(r.quote)]
    if len({r.value for r in totals}) == 1:
        return _known(totals[0], readings)
    unclear = [r for r in readings if r.status == "ambiguous"]
    if not known and not unclear:
        return _not_stated(readings)
    notes = [f"{r.quote!r}: {r.note}" for r in unclear]
    if len({r.value for r in known}) > 1:
        notes.append("different amounts are stated without one explicit total")
    # "One died in Tucson and one in Marana" is two people. A later sentence that repeats
    # the number usually restates it.
    sentences = [_sentence(text, (at, at)) for r in known if r.value for at in [text.find(r.quote)]]
    if len(set(sentences)) < len(sentences):
        notes.append("equal amounts in one sentence may be separate components")
    if notes:
        return FieldResult(status="ambiguous", notes=notes, candidates=readings)
    result = _known(known[0], readings)
    if len(sentences) > 1:
        note = "the same amount is stated more than once and was treated as one fact"
        return result.model_copy(update={"notes": [*result.notes, note], "review": True})
    return result


_CASUALTY = {
    "deaths": re.compile(
        r"fatal|\bdeaths?\b(?! valley)|\bdead\b|\bdie[ds]?\b|kill|drown|perish|deceased"
        r"|\blost (?:his|her|their) li(?:fe|ves)\b|\bbod(?:y|ies) of\b(?! water)",
        re.I,
    ),
    "injuries": re.compile(r"injur|\bhurt\b|wounded|struck by lightning", re.I),
}
_CASUALTY_MENTION = {
    "deaths": re.compile(
        r"\bfatalit(?:y|ies)\b|\bdeaths?\b(?! valley)|\bdied\b|\bkilled\b|\bdrowned\b"
        r"|\b(?:pronounced|found) dead\b",
        re.I,
    ),
    "injuries": re.compile(r"\binjur(?:y|ies|ed|ing)\b", re.I),
}
_DENIES_SOME = "denies only some casualties"
_ZERO = ("no", "none", "zero", "0", "no one", "nobody", "without")
_NOT_ALL = re.compile(
    r"\b(?:serious|major|critical|severe|significant|life[\s-]threatening|other|additional"
    r"|further|more|immediate)\b|^\s*of (?:the|these|those)\b",
    re.I,
)
# Words that end the reach of a count: another count, a contrast, or a new sentence.
_STOP = re.compile(
    rf"\b(?:\d+|{'|'.join(w for w in _WORDS if w != 'one')}|(?<!no )one|no|several|multiple"
    r"|but|however|although|though)\b|[.;](?:\s|$)",
    re.I,
)
_PERSON = (
    r"(?:person|man|woman|male|female|individual|boy|girl|child|teen(?:ager)?|adult|resident|driver"
    r"|swimmer|skier|snowmobiler|hiker|worker|employee|motorist|passenger|firefighter|victim)"
)
_DEATH_PERSON = (
    rf"(?:{_PERSON}|surfer|boater|kayaker|fisherman|climber|camper|guide|farmer|student"
    r"|motorcyclist|pedestrian|occupant|patient)"
)
# One person described without a number. A plural or a possessive does not match.
_A_PERSON = re.compile(rf"an?\b(?:\W+[\w-]+){{0,3}}?\W+{_PERSON}\b(?!['’]s)", re.I)
_DESCRIBED_PERSON = re.compile(
    rf"(?:(?:(?:the|an?)\b(?:\W+[\w-]+){{0,3}}?\W+)?{_DEATH_PERSON}|s?he"
    r"|the other(?:, an? [^,]*)?(?=,|\s+(?:was|died|drowned)))"
    r"\b(?!['’]s)",
    re.I,
)
_DEATH_SUBJECT = re.compile(rf"\b(?:{_DEATH_PERSON}|s?he)\b(?!['’]s)", re.I)
_DESCRIBED = "counted one person whom the narrative describes without a number"
_RESTORED_CASING = "restored source capitalization from one matching passage"
# Wording that stops a description from establishing a casualty: "the driver was not injured".
_NOT_A_CASUALTY = re.compile(
    r"\b(?:not|never|neither|nearly|almost|without|may|might|could|feared|presumed)\b|\bun$", re.I
)
_NEGATED_PERSON = re.compile(
    r"\b(?:no|neither)\s+(?:(?!(?:and|or|the|that|while|when|but|of)\b)[\w-]+\s+){0,3}$",
    re.I,
)
_COORDINATED_PERSON = re.compile(
    rf"\b(?:and|or)\s+(?:[\w-]+\s+){{0,3}}?(?:{_DEATH_PERSON}s?|people|men|women|children)\b",
    re.I,
)
# Being struck is an injury, unless the sentence tells another outcome and no injury.
_OTHER_OUTCOME = re.compile(
    r"\b(?:un(?:harmed|injured|hurt)|not (?:hurt|injured|harmed)|no injur\w+|died|dead|killed)\b"
    r"|without injur",
    re.I,
)
_HURT = re.compile(r"(?<!un)(?<!not )(?<!no )(?<!without )(?:\binjur|\bhurt\b|wounded)", re.I)
_NOT_HURT = re.compile(r"\bnot(?:\s+\w+ly)?\s*$|\bun$", re.I)
# "The driver said his passengers were injured" counts other people.
_OTHER_PEOPLE = re.compile(
    rf"\b(?:{_DEATH_PERSON}s|people|men|women|children|others)\s+(?:were|are|had)\b"
    rf"|\b(?:his|her|their|another)\s+(?:[\w-]+\s+){{0,2}}?{_DEATH_PERSON}\b"
    r"|\b(?:said|says|told|reported|stated|confirmed)\b.*"
    rf"\b(?:{_DEATH_PERSON}s?|people|men|women|children|others)\s+(?:was|were|is|are|had)\b",
    re.I,
)
_COUNTED = re.compile(
    rf"\s+(?:{_PERSON}s?|people|men|women|children|fatalit(?:y|ies)|deaths?|injur(?:y|ies))$", re.I
)
_THING = re.compile(
    r"\b(?:homes?|houses?|buildings?|structures?|vehicles?|cars?|trees?|poles?|miles?|acres?"
    r"|barns?|feet|inches|hours?|minutes?)\b",
    re.I,
)


def _count(text: str, item: CountCandidate, field: str) -> Reading:
    quote = item.quote
    if problem := quote_problem(text, quote):
        if field == "deaths" and quote.strip() and parse_number(item.raw_value) == 1:
            # Keep the raw model quote in the checkpoint. An exact source quote is recoverable
            # when the only difference is capitalization and only one passage matches.
            matches = list(re.finditer(re.escape(quote), text, re.I | re.ASCII))
            if len(matches) == 1:
                corrected = item.model_copy(update={"quote": matches[0][0]})
                reading = _count(text, corrected, field)
                if reading.status == "known":
                    note = "; ".join(filter(None, (reading.note, _RESTORED_CASING)))
                    return reading.model_copy(update={"note": note})
        return _rejected(quote, problem)
    raw = _COUNTED.sub("", item.raw_value.strip())
    target, other = _CASUALTY[field], _CASUALTY["injuries" if field == "deaths" else "deaths"]
    offset = text.find(quote)
    unclear = None
    spans = _locate(quote, quote, raw, None, None)
    if not spans and field == "deaths" and parse_number(raw) == 1:
        # A model may write "one" for a described death. Check the person in the quote
        # independently of the model's count, and leave multiple descriptions unresolved.
        people = list(_DEATH_SUBJECT.finditer(quote))
        if people and (
            len({match[0].casefold() for match in people}) != 1 or len(target.findall(quote)) > 1
        ):
            note = "the quote does not isolate one described death"
            return Reading(quote=quote, status="ambiguous", note=note)
        spans = [match.span() for match in people]
    for start, end in spans:
        if raw.lower() == "one" and quote[:start].lower().endswith("no "):
            continue
        article_person = _A_PERSON.match(quote, start)
        described = _DESCRIBED_PERSON.match(quote, start)
        person = article_person or described
        if person:
            end = max(end, person.end())  # past an age, as in "an 18 year old male"
        # The count belongs to the casualty wording after it, up to the next count, or else
        # to the wording before it.
        stop = _STOP.search(quote, end)
        following = quote[end : stop.start() if stop else len(quote)]
        if hit := target.search(following):
            between = following[: hit.start()]
            casualty_wording = between
        else:
            earlier = [m.end() for m in _STOP.finditer(quote, 0, start)]
            preceding = quote[earlier[-1] if earlier else 0 : start]
            if other.search(following) or not target.search(preceding):
                continue
            between = ""
            casualty_wording = preceding
            hit = target.search(preceding)
        if "lightning" in hit[0].lower():
            sentence = _sentence(text, (offset + start, offset + end))
            if _OTHER_OUTCOME.search(sentence) and not _HURT.search(sentence):
                note = "the sentence gives another outcome of the lightning strike"
                return Reading(quote=quote, status="ambiguous", note=note)
        if raw.lower() in _ZERO:
            if _NOT_ALL.search(between):
                return Reading(quote=quote, status="ambiguous", note=_DENIES_SOME)
            return Reading(quote=quote, status="known", value=Decimal(0))
        if person:
            prefix = text[max(0, offset + start - 64) : offset + start]
            if _NOT_A_CASUALTY.search(casualty_wording) or _NEGATED_PERSON.search(prefix):
                note = "the wording denies or qualifies the casualty"
                return Reading(quote=quote, status="ambiguous", note=note)
            if _OTHER_PEOPLE.search(between) or (described and _COORDINATED_PERSON.search(between)):
                note = "the wording describes multiple possible casualties"
                return Reading(quote=quote, status="ambiguous", note=note)
            note = _DESCRIBED if described and not article_person else None
            return Reading(quote=quote, status="known", value=Decimal(1), note=note)
        if _NOT_HURT.search(between):
            note = "the wording denies the casualties"
            return Reading(quote=quote, status="ambiguous", note=note)
        if _THING.search(between):
            continue
        value = parse_number(raw)
        if value is None:
            if _ANY_NUMBER.search(raw):
                return _rejected(quote, f"{raw!r} must be only the count as written")
            # A later occurrence may be the person, as in "the storm killed the driver".
            note = f"no exact count in {item.raw_value!r}"
            unclear = Reading(quote=quote, status="ambiguous", note=note)
            continue
        if value != value.to_integral_value():
            return _rejected(quote, f"{raw!r} is not a whole number of people")
        return _bounded(text, (offset + start, offset + end), quote, value)
    return unclear or _rejected(quote, f"it does not tie {item.raw_value!r} to {field}")


def normalize_count(text: str, items: list[CountCandidate], field: str) -> FieldResult:
    if not items and (mention := _CASUALTY_MENTION[field].search(text)):
        return _unlisted([], [mention[0]])
    readings = [_qualified(item, _count(text, item, field)) for item in items]
    if any(reading.status == "known" for reading in readings):
        # "None of the injuries were life-threatening" does not question a count beside it.
        readings = [reading for reading in readings if reading.note != _DENIES_SOME]
    result = _one_amount(text, readings)
    if result.status == "known":
        needs_review = any(
            _DESCRIBED in note or _RESTORED_CASING in note for note in result.notes
        )
        return result.model_copy(
            update={"value": int(result.value), "review": result.review or needs_review}
        )
    return result


_MAGNITUDE = {
    "": 1,
    "k": 10**3,
    "thousand": 10**3,
    "m": 10**6,
    "million": 10**6,
    "b": 10**9,
    "billion": 10**9,
}
_MAGNITUDES = "thousand|million|billion|[kmb]"
_AMOUNT = re.compile(
    rf"(?P<sign>\$|usd)?\s*(?P<number>[\d.,]+|[a-z-]+?)\s*(?P<magnitude>{_MAGNITUDES})?"
    r"\s*(?:plus|\+)?\s*(?P<word>dollars?|usd)?",
    re.I,
)
_DAMAGE_CONTEXT = re.compile(r"damage|\bloss(?:es)?\b|replac|repair", re.I)


def _money(text: str, item: MoneyCandidate) -> Reading:
    quote = item.quote
    if problem := quote_problem(text, quote):
        return _rejected(quote, problem)
    raw = item.raw_value.strip()
    # A currency code in raw_unit only restates the sign in the narrative.
    unit = re.sub(r"\$|\busd\b", "", item.raw_unit or "", flags=re.I).strip()
    if unit.lower() in raw.lower():
        unit = ""
    amount = _AMOUNT.fullmatch(f"{raw} {unit}".strip())
    number = parse_number(amount["number"]) if amount else None
    spans = _locate(text, quote, raw, None, unit or None)
    if amount is None or number is None or not spans:
        return _rejected(quote, f"it does not state the amount {raw!r} with {item.raw_unit!r}")
    start, end = spans[0]
    if not amount["magnitude"] and re.match(rf"\s*(?:{_MAGNITUDES})\b", text[end:], re.I):
        return _rejected(quote, "the magnitude after the number is missing from raw_unit")
    value = number * _MAGNITUDE[(amount["magnitude"] or "").lower()]
    if item.context == "other":
        note = "the model classified this as a cost other than property damage"
        return Reading(quote=quote, status="excluded", value=value, note=note)
    if not _DAMAGE_CONTEXT.search(_sentence(text, (start, end))):
        return _rejected(quote, "the sentence does not describe damage; use context 'other'")
    if not (
        amount["sign"]
        or amount["word"]
        or re.search(r"(?:\$|\bUSD)\s*$", text[max(0, start - 12) : start], re.I)
        or re.match(r"\s*(?:dollars?|USD)\b", text[end:], re.I)
    ):
        return Reading(quote=quote, status="ambiguous", value=value, note="no currency is stated")
    return _bounded(text, (start, end), quote, value)


def normalize_money(text: str, items: list[MoneyCandidate]) -> FieldResult:
    readings = [_qualified(item, _money(text, item)) for item in items]
    result = _one_amount(text, readings)
    if result.status == "failed":
        return result
    listed = [r.value for r in readings if r.value is not None]
    missed = []
    for match in re.finditer(rf"\$\s*({_DIGITS})\s*({_MAGNITUDES})?\b", text, re.I):
        value = Decimal(match[1].replace(",", "")) * _MAGNITUDE[(match[2] or "").lower()]
        if value not in listed and _DAMAGE_CONTEXT.search(_sentence(text, match.span())):
            missed.append(match[0])
    return _unlisted(readings, missed) if missed else result


# --- Tornado rating ----------------------------------------------------------------------

_RATING = re.compile(r"\bEF[\s-]?([0-5])\b", re.I)
_RATES_BEFORE = re.compile(
    r"\b(?:rat(?:ed|ing)|classified|maximum|peak|intensity)\b[^.]{0,60}$", re.I
)
_RATES_AFTER = re.compile(r"\s*(?:\w+\s+){0,2}tornado", re.I)


def _rates_tornado(text: str, span: Span) -> bool:
    return bool(
        _RATES_AFTER.match(text, span[1])
        or _RATES_BEFORE.search(text[max(0, span[0] - 80) : span[0]])
    )


def normalize_rating(text: str, items: list[RatingCandidate]) -> FieldResult:
    """Accept one rating. Among several, only wording that rates the tornado can decide."""
    readings, overall = [], set()
    for item in items:
        raw = item.raw_value.strip()
        # Models sometimes return only the digit of a rating that the quote states in full.
        if re.fullmatch("[0-5]", raw) and (
            full := re.search(rf"\bEF[\s-]?{raw}\b", item.quote, re.I)
        ):
            raw = full[0]
        spans = _locate(text, item.quote, raw, None, None)
        if problem := quote_problem(text, item.quote):
            readings.append(_rejected(item.quote, problem))
        elif not spans:
            readings.append(_rejected(item.quote, f"it does not state {raw!r}"))
        elif match := _RATING.fullmatch(raw):
            value = Decimal(match[1])
            readings.append(Reading(quote=item.quote, status="known", value=value))
            if any(_rates_tornado(text, span) for span in spans):
                overall.add(value)
        elif re.match(r"EF[\s-]?U|EF[\s-]?\d.*\d$", raw, re.I):  # EF-U, or EF-2 to EF-3
            note = "no single rating is stated"
            readings.append(Reading(quote=item.quote, status="ambiguous", note=note))
        else:
            readings.append(_rejected(item.quote, f"{raw!r} is not an EF rating"))
    if rejected := _rejections(readings):
        return rejected

    known = [r for r in readings if r.status == "known"]
    # Ratings inside an ambiguous candidate were listed even though none was selected.
    listed = [r.value for r in known] + [
        Decimal(m[1])
        for r in readings
        if r.status == "ambiguous"
        for m in _RATING.finditer(r.quote)
    ]
    missed = {m[0] for m in _RATING.finditer(text) if not listed or Decimal(m[1]) > max(listed)}
    if missed:
        return _unlisted(readings, sorted(missed))
    if not readings:
        return _not_stated([])
    values = {r.value for r in known}
    decided = overall if len(values) > 1 else values
    if len(decided) == 1:
        winner = next(r for r in known if r.value in decided)
        return _known(winner, readings).model_copy(update={"value": f"EF{winner.value}"})
    notes = [f"{r.quote!r}: {r.note}" for r in readings if r.note]
    if known:
        notes.append("several ratings are stated and no single one clearly rates the tornado")
    return FieldResult(status="ambiguous", notes=notes, candidates=readings)


# --- Classifications ---------------------------------------------------------------------

# Direct wording for each label. A miss asks for review. It does not prove the label wrong.
_EVENT_WORDS: dict[str, str] = {
    "Avalanche": r"avalanche",
    "Blizzard": r"blizzard|(?:blowing|drifting) snow|white ?out",
    "Coastal Flood": r"coast|\btid(?:e|al)|surge|shore",
    "Debris Flow": r"debris flow|mud ?slide|mud ?flow|land ?slide|rock ?slide",
    "Drought": r"drought",
    "Dust Storm": r"dust|brown ?out|haboob",
    "Excessive Heat": r"\bheat|temperature",
    "Extreme Cold/Wind Chill": r"\bcold|wind chill|below zero",
    "Flash Flood": r"flood|water|inundat",
    "Flood": r"flood|crest|inundat|water",
    "Hail": r"hail",
    "Heat": r"\bheat|temperature",
    "Heavy Rain": r"\brain",
    "Heavy Snow": r"snow",
    "High Wind": r"wind|gust",
    "Ice Storm": r"\bic(?:e|ing)\b|freezing",
    "Lightning": r"lightning|lighting strike",
    "Rip Current": r"rip current",
    "Strong Wind": r"wind|gust",
    "Thunderstorm Wind": r"wind|gust|microburst|downburst",
    "Tornado": r"tornad|\bEF-?\s?\d",
    "Wildfire": r"fire|\bburn",
    "Winter Storm": r"snow|\bice\b|sleet|freezing|winter",
}
_ASSET_WORDS: dict[str, str] = {
    "homes": r"\b(?:homes?|houses?|residen\w+|apartments?|cabins?)\b",
    "mobile homes": r"mobile home|manufactured|double.?wide|single.?wide",
    "businesses": r"business|\bstores?\b|\bshops?\b|restaurant|office|commercial|warehouse|hotel"
    r"|motel|industrial|factory|gas station",
    "schools": r"school|college|university",
    "churches": r"church|chapel|temple|mosque|synagogue",
    "farm buildings": r"\bbarns?\b|silo|farm|outbuilding|grain bin|coop\b|\bsheds?\b",
    "vehicles": r"vehicle|\bcars?\b|truck|trailer|camper|\brvs?\b|windshield|motorcycle|\bbus"
    r"|fire engine|aircraft|airplane",
    "trees": r"\btrees?\b|limb|branch|timber",
    "power lines": r"power|utility|electric|transmission|\blines?\b|\bpoles?\b",
    "roads": r"road|highway|street|avenue|culvert|pavement|interstate",
    "bridges": r"bridge",
    "crops": r"crop|\bcorn\b|soybean|wheat|orchard|\bfields?\b",
    "boats": r"boat|vessel|marina|kayak",
    "other": r".",
}
_FIELD_WORDS = {
    "wind": r"\b(?:mph|knots?|kts?|miles per hour)\b",
    "hail": r"\bhail",
    "deaths": r"\b(?:dea(?:d|th)s?|died|killed|fatal\w*|drown\w*|deceased)\b",
    "injuries": r"\b(?:injur\w+|hurt|wounded|hospital\w*)\b",
    "property_damage": r"\$\s*\d|\bdollars?\b",
}
assert _EVENT_WORDS.keys() == set(get_args(EventType))
assert _ASSET_WORDS.keys() == set(get_args(DamagedAsset))

_NO_DAMAGE = re.compile(
    r"\b(?:undamaged|unharmed)\b|\b(?:no|without|not)\s+"
    r"(?:(?!(?:but|while|however|and|or)\b)[\w-]+\s+){0,6}?damage[ds]?\b",
    re.I,
)
_ALL_DENIED = re.compile(
    r"\b(?:no|without)\s+(?:(?:any|known|reported|reports?|of)\s+)*damages?\b"
    r"(?![^.;,]*\b(?:to|on|at)\s+(?!evaluate|report|survey|(?:the|this|that) time))",
    re.I,
)
# Closed, or with people stuck in it, says nothing about damage to a school or a car.
_CLOSED = re.compile(r"\bclos(?:ed|ing|ures?)\b|\bstuck\b|strand|stall|restrict", re.I)
# A road under water, snow or fallen trees is closed, but the road itself is not damaged.
_ROAD_CLOSED = re.compile(
    r"flood|water|inundat|submerg|clos|block|impass|cover|across|snow|\bic[ey]|mud|slid|debris",
    re.I,
)
_ROAD_DAMAGE = re.compile(
    r"wash(?:ed|ing|es)?[\s-]*(?:out|away)|damag|destroy|collaps|crack|buckl|ero[ds]|undermin|sink"
    r"|crumbl|scour|gave way|broke|torn|tore|\brip|crater|missing|remov|split|compromis"
    r"|gouge|\bruts?\b|pothole|heav(?:ed|ing)",
    re.I,
)
_ROAD = re.compile(f"{_ASSET_WORDS['roads']}|{_ASSET_WORDS['bridges']}", re.I)
_NOT_ROADS = "|".join(
    words for name, words in _ASSET_WORDS.items() if name not in ("roads", "bridges", "other")
)
_NOT_ROAD = re.compile(_NOT_ROADS, re.I)
# What a damage word acts on: "destroyed a large barn", but not "washed out near a farm".
_OTHER_OBJECT = re.compile(
    r"\w*(?:\s+(?!(?:near|in|at|by|on|from|behind|outside|along|of|for|with|next|after|when|and|as"
    rf"|across|during|because|while)\b)[\w-]+){{0,3}}?\s+(?:{_NOT_ROADS})",
    re.I,
)
_PLACE = re.compile(
    r"\b(?:near|in|at|on|along|outside|behind|beside|past|across)\s+(?:[\w'’-]+\s+){0,2}?"
    rf"(?:{_NOT_ROADS}|{_ROAD.pattern})\w*",
    re.I,
)
_ROAD_VERB = re.compile(r"\w*\s+(?:[\w-]+\s+)?(?:was|were|is|are|remained|became|clos\w+)\b", re.I)
# Anything else before the denial can be the one thing that was not damaged.
_NO_OWNER = re.compile(
    r"(?:[\s,]*\b(?:there|was|were|is|are|however|fortunately|additionally|although|though|but|and|the"
    r"|a|an|this|that|it|tornado|(?:thunder)?storms?|severe|strong|high|event|hail|winds?|caused|causing|produced|producing|did|do)\b)*"
    r"[\s,]*",
    re.I,
)
_DAMAGE_CUE = re.compile(
    r"damage|destroy|collapse|crush|break|brok|snap|uproot|fell|fallen|felled|downed|"
    r"blown|torn|tore|rip|roof off|flood|burn|dented|shatter|lost", re.I
)


def normalize_event(text: str, label: str | None, quote: str | None) -> FieldResult:
    if label is None:
        note = (
            "choose the closest allowed type, and give the exact words that show it in event_quote"
        )
        return FieldResult(status="ambiguous", notes=[note], repairs=[note])
    if problem := quote_problem(text, quote or ""):
        problem = f"event_quote {quote!r}: {problem}"
        return FieldResult(status="failed", notes=[problem], repairs=[problem])
    direct = re.search(_EVENT_WORDS[label], quote, re.I)
    notes = [] if direct else [f"the quote has no direct wording for {label}"]
    return FieldResult(status="known", value=label, quote=quote, notes=notes, review=not direct)


def _broke(road: bool, quote: str) -> bool:
    """Whether a quote that tells of something closed also tells that it broke.

    For a road, the damage word must belong to it: "Water flooded the road and destroyed a
    barn" says that only of the barn, and "washed out near a farm" still of the road.
    """
    if not road:
        return bool(_DAMAGE_CUE.search(quote))
    for cue in _ROAD_DAMAGE.finditer(quote):
        before = re.split(r"[.;]", quote[: cue.start()])[-1]
        after = re.split(r"[.;]", quote[cue.end() :])[0]
        roads = [*_ROAD.finditer(before)]
        if roads:
            before = before[roads[-1].end() :]
        theirs = _OTHER_OBJECT.match(after)
        if not theirs and not _NOT_ROAD.search(_PLACE.sub("", before)):
            if roads or not _ROAD.search(quote):
                return True
        elif not theirs:
            continue
        # "damaged homes and roads", but not "damaged a barn and the road was closed"
        if (found := _ROAD.search(after)) and not _ROAD_CLOSED.search(after[: found.start()]):
            if not theirs or not (
                _PLACE.search(after[: found.end()]) or _ROAD_VERB.match(after[found.end() :])
            ):
                return True
    return False


def shows_damage(category: str, quote: str) -> bool:
    """Whether the quote itself names a thing of this category and damage."""
    named = category != "other" and re.search(_ASSET_WORDS[category], quote, re.I)
    return bool(named and _DAMAGE_CUE.search(quote))


def same_thing(category: str, quote: str, other_category: str, other_quote: str) -> bool:
    """Whether two damage entries only file one thing under different categories."""
    if category == other_category:
        return True
    if quote not in other_quote and other_quote not in quote:
        return False
    one, two = (
        found[0].lower() if (found := re.search(_ASSET_WORDS[name], text, re.I)) else ""
        for name, text in ((category, quote), (other_category, other_quote))
    )
    return other_category == "other" or one in two or two in one


def _denies_all(text: str, quote: str) -> bool:
    """Whether the passage denies all damage, and not only damage to one thing.

    'The barn had no damage' says nothing about homes.
    """
    start = text.index(quote)
    sentence = _sentence(text, (start, start + len(quote)))
    for denial in _ALL_DENIED.finditer(sentence):
        before = sentence[: denial.start()]
        after = re.split(r"[.;,]", sentence[denial.end() :])[0]
        named = any(
            re.search(words, after, re.I)
            for asset, words in _ASSET_WORDS.items()
            if asset != "other"
        )
        if not named and _NO_OWNER.fullmatch(before):
            return True
    return False


def normalize_damaged(
    text: str, items: list[AssetCandidate], no_damage_quote: str | None
) -> tuple[FieldResult, list[AssetCandidate]]:
    """Return the field outcome and the first valid evidence for each category."""
    problems, notes = [], []
    kept: dict[str, AssetCandidate] = {}
    for item in items:
        words = re.compile(_ASSET_WORDS[item.category], re.I)
        problem = quote_problem(text, item.quote)
        denial = _NO_DAMAGE.search(item.quote)
        if not problem and denial:
            earlier = item.quote[: denial.start()]
            if not words.search(earlier) or not _DAMAGE_CUE.search(earlier):
                problem = "the quote denies damage"
        road = item.category in ("roads", "bridges")
        if not problem and (_ROAD_CLOSED if road else _CLOSED).search(item.quote):
            if not _broke(road, item.quote):
                problem = "closed, blocked or stranded is not damaged; no words show that it broke"
        if problem:
            problems.append(f"{item.category} {item.quote!r}: {problem}")
        elif item.category not in kept:
            kept[item.category] = item
            if not words.search(item.quote):
                notes.append(f"{item.quote!r} has no direct wording for {item.category}")
    if no_damage_quote is not None and (
        quote_problem(text, no_damage_quote) or not _NO_DAMAGE.search(no_damage_quote)
    ):
        problems.append(f"no_damage_quote {no_damage_quote!r} is not an exact denial of damage")
        no_damage_quote = None
    if kept:
        status = "partial" if problems else "known"
    elif problems:
        status = "failed"
    else:
        status = "not_stated"
        if no_damage_quote and _denies_all(text, no_damage_quote):
            status = "explicit_none"
        elif no_damage_quote:
            notes.append(f"{no_damage_quote!r} denies only some damage")
    result = FieldResult(
        status=status,
        quote=no_damage_quote,
        notes=problems + notes,
        review=bool(notes),
        repairs=problems,
    )
    return result, list(kept.values())


def doubts(text: str, raw: RawExtraction) -> list[str]:
    """Name the words of the narrative that a field or category of the record may lack.

    Often that is right, as with a road that only tells the place. So the result only asks the
    model for a second look. It never becomes a value.
    """
    listed = {item.category for item in raw.damaged}
    hints = []
    for category, words in _ASSET_WORDS.items():
        found = dict.fromkeys(m[0].lower() for m in re.finditer(words, text, re.I))
        if category != "other" and category not in listed and found:
            words = ", ".join([*found][:5])
            hints.append(f"damaged has no {category}, but the narrative has: {words}")
    for name, words in _FIELD_WORDS.items():
        if not getattr(raw, name) and (match := re.search(words, text, re.I)):
            hints.append(f"{name} is empty, but the narrative has: {match[0]}")
    if raw.event_type and not re.search(_EVENT_WORDS[raw.event_type], raw.event_quote or "", re.I):
        hints.append(f"event_type is {raw.event_type}, but event_quote has no words for that")
    return hints


# --- Summary -----------------------------------------------------------------------------

_SUMMARY = TypeAdapter(Summary)


def _summary_problem(text: str, summary: str) -> str | None:
    try:
        _SUMMARY.validate_python(summary)
    except ValidationError as error:
        return error.errors()[0]["msg"]
    stated = set(re.findall(_DIGITS, text))
    if invented := [figure for figure in re.findall(_DIGITS, summary) if figure not in stated]:
        return f"it states figures that the narrative does not: {', '.join(invented)}"
    return None


def normalize_summary(text: str, summary: str) -> FieldResult:
    """Accept the model's sentence, or fall back to one verbatim sentence and report failure."""
    problem = _summary_problem(text, summary)
    if not problem:
        return FieldResult(status="known", value=summary)
    fallback = next((s for s in _sentences(text) if not _summary_problem(text, s)), None)
    notes = [problem] + (["exported a verbatim source sentence instead"] if fallback else [])
    return FieldResult(status="failed", value=fallback, notes=notes, repairs=[problem])


# --- Values in a question or a claim ------------------------------------------------------

_SCALES = {"hundred": 10**2, "thousand": 10**3, "million": 10**6, "billion": 10**9}
_NUMBER_WORD = rf"(?:{'|'.join([*_WORDS, *_SCALES])})"
_SPOKEN = re.compile(
    rf"\b(?:an?\s+(?=(?:{'|'.join(_SCALES)})\b))?{_NUMBER_WORD}\b"
    rf"(?:(?:[\s-]+|(?<=hundred) and |(?<=(?:thousand|.million)),? (?:and )?){_NUMBER_WORD}\b)*",
    re.I,
)
_AND_A_HALF = re.compile(rf"\b(\d+|{'|'.join(_WORDS)})\s+and\s+(?:a|one)[\s-]+half\b", re.I)
_INCH_PARTS = re.compile(
    r"\b(three[\s-]+quarters?|(?:a\s+)?half|(?:a\s+)?quarter)"
    r"(?=(?:\s+of)?(?:\s+an?)?[\s-]+inch)(?:\s+of)?(?:\s+an?)?(?=[\s-]+inch)",
    re.I,
)
_FIGURE = rf"(?<![\w.,/])(?<![A-Za-z]-)(?:(?:\d+[\s-]+)?\d+/[1-9]\d*|{_DIGITS})"
_UNIT_WORDS = {
    "mph": rf"{_MPH}|miles an hour",
    "knots": _KNOTS,
    # "60 in Texas" is not a size.
    "inches": r"inch(?:es)?|in\.|in(?=\s*(?:hail|diameter|[?,;)]|$))|\"",
    "feet": r"feet|foot|ft",
    "miles": r"miles?",
    "yards": r"yards?",
    "dollars": r"dollars?|usd",
    "percent": r"percent|%",
    "cm": r"cm|centimet\w+",
    "mm": r"mm|millimet\w+",
    "km/h": r"km/h|kmh|kph|kilomet\w+ (?:per|an) hour",
    "m/s": r"m/s|met\w+ per second",
}
_QUANTITY = re.compile(
    rf"(?P<sign>\$\s*)?(?P<number>{_FIGURE})(?:\s*(?P<scale>{_MAGNITUDES})(?![a-z/]))?"
    rf"(?:\+?[\s-]*(?:{'|'.join(f'(?P<u{n}>{u})' for n, u in enumerate(_UNIT_WORDS.values()))})"
    r"(?![a-z]))?",
    re.I,
)
_JOINS_RANGE = re.compile(rf"\s*(?:to|and|or|[{_DASHES}])\s*\$?\s*", re.I)
HAIL_NAMES = re.compile(
    r"\b(golf[\s-]?ball|baseball|quarter)s?\b"
    r"(?![\s-]*inch|\s+of\s+(?:the|20\d\d)|\s+(?:field|park|diamond|stadium|game))",
    re.I,
)


def _spoken(match: re.Match) -> str:
    if re.search(r"\d\s*$", match.string[: match.start()]):
        return match[0]  # "100 thousand" is read with its scale
    total = current = 0
    for word in re.findall(r"[a-z]+", match[0].lower()):
        if word in _WORDS:
            current += _WORDS[word]
        elif word == "hundred":
            current = (current or 1) * 100
        elif word in _SCALES:
            total, current = total + (current or 1) * _SCALES[word], 0
    return str(total + current)


def _in_digits(text: str) -> str:
    """Write number words as digits, so 'two and a half inches' becomes '2.5 inches'."""

    def part(match: re.Match) -> str:
        word = match[1].lower()
        return "0.75" if word.startswith("three") else "0.5" if "half" in word else "0.25"

    text = _AND_A_HALF.sub(lambda match: f"{parse_number(match[1])}.5", text)
    text = re.sub(r"\bno one\b", "nobody", _plain_fractions(text), flags=re.I)
    return _SPOKEN.sub(_spoken, _INCH_PARTS.sub(part, text))


class Stated(NamedTuple):
    """One number in a question, with what the words next to it say about it."""

    value: Decimal
    unit: str | None
    op: str | None  # the comparison that is asked, such as "gt" for "over"
    counts: str | None  # "deaths" or "injuries"
    label: bool  # a year, day, rank or number of reports, and not a measurement


_BIGGER = r"(?:more|greater|larger|bigger|higher|stronger|faster)"
_SMALLER = r"(?:less|fewer|smaller|lower|weaker|slower)"
# The words directly before a number. The negated forms come first.
_BEFORE = {
    op: re.compile(rf"(?:^|(?<=[\s(]))(?:{words})\s*(?:(?:an?|the|about|\$)\s*)*$", re.I)
    for op, words in {
        "lte": rf"(?:no|not) {_BIGGER} than|not (?:over|above|exceeding)|at most|up to"
        r"|maximum of|<=|≤",
        "gte": rf"(?:no|not) {_SMALLER} than|not (?:under|below)|at least|minimum of|>=|≥"
        r"|from|between",
        "gt": rf"over|above|beyond|exceed\w*|in excess of|{_BIGGER} than|>",
        "lt": rf"under|below|{_SMALLER} than|<",
    }.items()
}
# The words after it. "And over 2 inches" starts the next condition instead.
_AFTER = {
    op: re.compile(
        rf"(?:[\s-]+[a-z-]+){{0,2}}?\s+(?:or|and)\s+(?:{words})\b(?!\s+(?:than|an?\b|\$|\d))", re.I
    )
    for op, words in {
        "gte": rf"{_BIGGER}|above|over|up",
        "lte": rf"{_SMALLER}|below|under",
    }.items()
}
_DENIED = re.compile(r"(?:\b(?:no|not|without|never)|n['’]t)\b(?:\s+[\w-]+){0,4}\s*$", re.I)
_PEOPLE = {
    "deaths": r"(?:deaths?|dead|died|fatal\w*|kill\w*)",
    "injuries": r"(?:injur\w*|hurt|wounded)",
}
_FILLER = (
    rf"(?:or|{_BIGGER}|{_SMALLER}|than|over|above|under|below|exceed\w*|at|least|most|up|to|no|not"
    r"|of|was|were|is|are|who|people|persons?|reported|confirmed|direct|indirect|storm|[<>=≤≥]+)"
)
_MONTH_WORD = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"


def _is_label(before: str, number: str, after: str) -> bool:
    return bool(
        re.search(
            rf"(?:\b(?:top|first|last|{_MONTH_WORD}|highest|largest|biggest|lowest|smallest)\s+"
            r"|20\d\d-|\d[:/-])$",
            before,
            re.I,
        )
        or re.match(r"[-/:]\d", after)
        or (re.fullmatch(r"20\d\d", number) and not any(p.search(before) for p in _BEFORE.values()))
        or re.match(
            r"\s+(?:(?!(?:in|of|from|with|for|at|by|on|and|or|to)\s)[a-z-]+\s+){0,2}(?:reports?|states?|count(?:y|ies)|events?|storms?|tornado\w*"
            r"|months?|days?|weeks?|hours?|minutes?)\b",
            after,
            re.I,
        )
    )


def stated(text: str) -> list[Stated]:
    """Return every number in the text with its scale, unit, comparison and subject.

    The first number of a range takes the unit of the second, as in '39 to 48 knots'.
    """
    text = _in_digits(text)
    found: list[tuple[int, int, Decimal, str | None, str]] = []
    later: tuple[int, str | None] | None = None
    for match in reversed(list(_QUANTITY.finditer(text))):
        number = parse_number(match["number"])
        if number is None:
            continue
        unit = next((u for n, u in enumerate(_UNIT_WORDS) if match[f"u{n}"]), None)
        unit = unit or ("dollars" if match["sign"] else None)
        if unit is None and later and _JOINS_RANGE.fullmatch(text[match.end() : later[0]]):
            unit = later[1]
        later = (match.start(), unit)
        value = number * _MAGNITUDE[(match["scale"] or "").lower()]
        found.append((match.start(), match.end(), value, unit, match["number"]))
    for match in HAIL_NAMES.finditer(text):
        size = HAIL_SIZE_IN[_descriptor(match[1])]
        found.append((match.start(), match.end(), size, "inches", match[0]))

    result: list[Stated] = []
    previous: tuple[int, str | None] | None = None
    for start, end, value, unit, raw in sorted(found):
        before, after = text[:start], text[end:]
        op, negated = None, False
        for name, words in _BEFORE.items():
            if hit := words.search(before):
                op, negated = name, bool(_DENIED.search(before[: hit.start()]))
                break
        if op is None and ("+" in text[start : end + 1]):
            op = "gte"
        op = op or next((name for name, words in _AFTER.items() if words.match(after)), None)
        if previous and previous[1] == "gte" and _JOINS_RANGE.fullmatch(text[previous[0] : start]):
            op = "lte"  # the end of "between 50 and 60"
        previous = (end, op)
        counts = None
        if unit is None:
            counts = next(
                (
                    field
                    for field, words in _PEOPLE.items()
                    if re.match(rf"(?:\s+{_FILLER})*\s+{words}\b", after, re.I)
                    or re.search(rf"\b{words}(?:\s+{_FILLER})*\s*$", before, re.I)
                ),
                None,
            )
        label = unit is None and not counts and _is_label(before, raw, after)
        # "Without winds over 60" may be asked either way round.
        result.append(Stated(value, unit, None if negated else op, counts, label))
    return result


def stated_for(field: str, text: str) -> list[Stated]:
    """Return the numbers that can be a value of this field, converted by the same rules that
    produced the stored values. A number without a unit is in the unit of the field."""
    factors: dict[str | None, Decimal | int] = {
        "wind_speed_mph": {None: 1, "mph": 1, "knots": KNOT_TO_MPH},
        "hail_size_in": {None: 1, "inches": 1},
        "property_damage_usd": {None: 1, "dollars": 1},
    }.get(field, {None: 1})
    return [
        item._replace(value=item.value * factors[item.unit])
        for item in stated(text)
        if item.unit in factors and not item.label and item.counts in (None, field)
    ]


def question_value(field: str, raw: str, question: str | None = None) -> Decimal | None:
    """Convert one filter value, such as '60 knots' or 'golf ball size'.

    Return None if the assignment gives no conversion. Raise ValueError if the text states no
    single value, or if `question` is given and does not contain a size without a conversion.
    """
    values = {item.value for item in stated_for(field, raw)}
    if re.match(r"\s*[-−]\s*\d", raw) or len(values) > 1:
        raise ValueError(f"{raw!r} is not a single value for {field}")
    if not values:
        convertible = field in ("wind_speed_mph", "hail_size_in")
        if not convertible or (field == "wind_speed_mph" and not stated(raw)):
            raise ValueError(f"{raw!r} is not a value for {field}")
        if question is not None and _descriptor(raw) not in _descriptor(question):
            raise ValueError(f"{raw!r} is not in the question; copy the value as written")
        return None
    [value] = values
    if field in ("deaths", "injuries") and value != value.to_integral_value():
        raise ValueError(f"{raw!r} is not a whole number")
    return value
