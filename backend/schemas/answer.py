"""The answer to one question, as the API returns it."""

import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import PlainSerializer

from backend.schemas.storm import Contract, NonBlank

Status = Literal["answerable", "partially_answerable", "unanswerable", "needs_clarification"]
Number = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]
Value = Number | int | str | dt.date | dt.time | None


class Group(Contract):
    key: dict[str, str]
    value: Value
    matching_reports: int
    known_reports: int
    satisfying_reports: int | None  # percentage only
    contributing_report_ids: list[str]


class ReportValue(Contract):
    report_id: str
    value: Value


class Computed(Contract):
    """Exact results. `value` is null for grouped results, lists and unknown metrics."""

    operation: str
    metric: str | None
    unit: str | None
    value: Value
    matching_reports: int
    known_reports: int  # matching reports with a value for the metric or the condition
    missing_reports: int
    undetermined_reports: int  # outside the match because a filtered field is unknown
    satisfying_reports: int | None  # percentage only: the numerator over matching_reports
    groups: list[Group]
    reports: list[ReportValue]


class Evidence(Contract):
    report_id: str
    field_or_claim: str
    quote: NonBlank | None  # null only for metadata
    evidence_kind: Literal["narrative", "metadata"]


class MapPoint(Contract):
    report_id: str
    lat: float
    lon: float


class Credits(Contract):
    usd: float  # the sum of the costs that OpenRouter reported
    complete: bool  # whether it reported the cost of every paid request


class Answer(Contract):
    question: NonBlank  # the complete one that was answered, also for a follow-up
    status: Status
    route: str
    answer: NonBlank
    computed: Computed | None
    sources: list[Evidence]
    eligible_report_ids: list[str]
    matching_report_ids: list[str]
    contributing_report_ids: list[str]
    match_scope: Literal["exact", "ranked"] | None
    map_points: list[MapPoint]
    limitations: list[str]
    trace_id: str
    credits: Credits | None = None  # null unless the user allowed paid credits
