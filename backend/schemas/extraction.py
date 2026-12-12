"""What the extraction model returns, and the internal result built from it."""

from decimal import Decimal
from typing import Literal

from backend.schemas.storm import Contract, DamagedAsset, EventType, StormRecord

# Raw model response. Quotes and numbers stay plain text so that one bad candidate fails
# its own field in normalize.py, not the whole response. Every key is required.


class Measurement(Contract):
    quote: str
    raw_value: str  # the only value, or the lower end of a range
    raw_high: str | None  # the upper end of a range
    raw_unit: str | None
    qualifier: str | None
    context: Literal["observed", "forecast", "threshold", "other"]


class CountCandidate(Contract):
    quote: str
    raw_value: str
    qualifier: str | None


class MoneyCandidate(Contract):
    quote: str
    raw_value: str
    raw_unit: str | None
    qualifier: str | None
    context: Literal["property_damage", "other"]


class RatingCandidate(Contract):
    quote: str
    raw_value: str


class AssetCandidate(Contract):
    quote: str
    category: DamagedAsset


class RawExtraction(Contract):
    id: str
    event_quote: str | None
    event_type: EventType | None
    wind: list[Measurement]
    hail: list[Measurement]
    deaths: list[CountCandidate]
    injuries: list[CountCandidate]
    property_damage: list[MoneyCandidate]
    tornado_rating: list[RatingCandidate]
    damaged: list[AssetCandidate]
    no_damage_quote: str | None
    remaining_spans: list[str]
    summary: str


# Internal result. Only `ExtractionResult.record` belongs in records.jsonl.

FieldStatus = Literal[
    "known",
    "not_stated",
    "explicit_none",  # damaged only: the narrative denies damage
    "ambiguous",
    "unsupported_normalization",
    "partial",  # some asset candidates or residual excerpts were rejected
    "failed",
]
ExtractionStatus = Literal["pending", "validated", "partial", "review_required", "failed"]


class Reading(Contract):
    """One candidate after deterministic checks. `value` is exact and already converted."""

    quote: str
    status: Literal["known", "ambiguous", "unsupported", "excluded", "rejected"]
    value: Decimal | None = None
    note: str | None = None
    qualifier: str | None = None


class FieldResult(Contract):
    status: FieldStatus
    value: Decimal | int | str | None = None
    quote: str | None = None
    notes: list[str] = []
    review: bool = False  # deterministic checks could not confirm the model's judgement
    candidates: list[Reading] = []
    repairs: list[str] = []  # problems that a corrected model response could fix


class Identity(Contract):
    """Everything that must match before a checkpoint can be reused."""

    report_id: str
    source_hash: str
    model: str
    prompt_version: str
    schema_version: str


class ExtractionResult(Contract):
    identity: Identity
    status: ExtractionStatus
    record: StormRecord | None
    fields: dict[str, FieldResult]
    remaining_information: str | None
    attempts: int
    errors: list[str]
