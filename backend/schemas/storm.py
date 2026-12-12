"""Source report and scored `records.jsonl` contracts."""

import datetime as dt
import re
from dataclasses import dataclass
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

MAX_SUMMARY_WORDS = 30

EventType = Literal[
    "Avalanche",
    "Blizzard",
    "Coastal Flood",
    "Debris Flow",
    "Drought",
    "Dust Storm",
    "Excessive Heat",
    "Extreme Cold/Wind Chill",
    "Flash Flood",
    "Flood",
    "Hail",
    "Heat",
    "Heavy Rain",
    "Heavy Snow",
    "High Wind",
    "Ice Storm",
    "Lightning",
    "Rip Current",
    "Strong Wind",
    "Thunderstorm Wind",
    "Tornado",
    "Wildfire",
    "Winter Storm",
]
TornadoRating = Literal["EF0", "EF1", "EF2", "EF3", "EF4", "EF5"]
DamagedAsset = Literal[
    "homes",
    "mobile homes",
    "businesses",
    "schools",
    "churches",
    "farm buildings",
    "vehicles",
    "trees",
    "power lines",
    "roads",
    "bridges",
    "crops",
    "boats",
    "other",
]


@dataclass(frozen=True, slots=True)
class SourceReport:
    """One supplied CSV row. `text` is the unaltered narrative."""

    id: str
    state: str
    county: str
    date: dt.date
    time: dt.time  # naive: the source states no time zone
    lat: float | None
    lon: float | None
    text: str

    @property
    def plottable(self) -> bool:
        """Whether both coordinates are in range. NaN and infinity compare false."""
        return (
            self.lat is not None
            and self.lon is not None
            and -90 <= self.lat <= 90
            and -180 <= self.lon <= 180
        )


def _not_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value


# Common abbreviations that can occur inside a sentence.
_ABBREVIATIONS = frozenset(
    "approx. apr. aug. ave. blvd. co. dec. dept. dr. est. etc. feb. ft. gov. hwy. jan. jr. "
    "jul. jun. mar. mr. mrs. ms. mt. no. nov. oct. rd. rte. sep. sept. sr. st. vs.".split()
)
_OPENERS = "\"'([“‘"
_CLOSERS = "\"')]”’"


def _ends_sentence(word: str) -> bool:
    word = word.strip(_OPENERS + _CLOSERS)
    if word.endswith(("!", "?")):
        return True
    return (
        word.endswith(".")
        and word.lower() not in _ABBREVIATIONS
        and not re.fullmatch(r"(?:[A-Za-z]\.)+", word)  # initials, U.S., p.m.
    )


def _one_short_sentence(value: str) -> str:
    # A period in an abbreviation remains ambiguous. Semantic review checks summaries.
    text = value.strip()
    words = text.split()
    if len(words) > MAX_SUMMARY_WORDS:
        raise ValueError(f"must have at most {MAX_SUMMARY_WORDS} words, got {len(words)}")
    if not any(character.isalnum() for character in text):
        raise ValueError("must contain a word")
    if not text.rstrip(_CLOSERS).endswith((".", "!", "?")):
        raise ValueError("must end with sentence punctuation")
    if len(text.splitlines()) > 1 or any(_ends_sentence(word) for word in words[:-1]):
        raise ValueError("must be a single sentence")
    return value


NonBlank = Annotated[str, AfterValidator(_not_blank)]
Summary = Annotated[NonBlank, AfterValidator(_one_short_sentence)]
Count = Annotated[int, Field(ge=0)]
NonNegative = Annotated[float, Field(ge=0)]
Positive = Annotated[float, Field(gt=0)]


class _Contract(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, allow_inf_nan=False)


class Extracted[T](_Contract):
    """A known value with its quote, or null for both. Both keys are required."""

    value: T | None
    quote: NonBlank | None

    @model_validator(mode="after")
    def _paired(self) -> Self:
        if (self.value is None) != (self.quote is None):
            raise ValueError("value and quote must both be known or both be null")
        return self


class DamagedEvidence(_Contract):
    value: DamagedAsset
    quote: NonBlank


class StormRecord(_Contract):
    """One `records.jsonl` line, with exactly the scored fields."""

    id: NonBlank
    event_type: Extracted[EventType]
    deaths: Extracted[Count]
    injuries: Extracted[Count]
    property_damage_usd: Extracted[NonNegative]
    hail_size_in: Extracted[Positive]
    wind_speed_mph: Extracted[NonNegative]
    tornado_rating: Extracted[TornadoRating]
    damaged: list[DamagedEvidence]
    summary: Summary


def validate_against_source(record: StormRecord, report: SourceReport) -> None:
    """Raise ValueError unless the ID matches and every quote is an exact substring.

    This proves only that the quoted words occur in this report. It does not show that
    a quote supports its value or field, or that the summary is grounded.
    """
    if record.id != report.id:
        raise ValueError(f"record {record.id!r} does not belong to report {report.id!r}")

    quotes: list[tuple[str, str | None]] = [
        (name, field.quote) for name, field in record if isinstance(field, Extracted)
    ]
    quotes += [(f"damaged[{i}]", item.quote) for i, item in enumerate(record.damaged)]
    missing = [name for name, quote in quotes if quote is not None and quote not in report.text]
    if missing:
        raise ValueError(f"{record.id}: quote not found in the narrative for {', '.join(missing)}")
