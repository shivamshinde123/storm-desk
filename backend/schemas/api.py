"""What the HTTP API accepts and returns, besides the answer itself."""

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from backend.schemas.storm import Contract, StormRecord

MAX_QUESTION = 1000  # characters


class Question(Contract):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION)
    ]


class ReportDetail(StormRecord):
    """One report: the scored record, its source row and how extraction went."""

    state: str
    county: str
    date: dt.date
    time: dt.time  # the source states no time zone
    lat: float | None
    lon: float | None
    original_text: str
    no_damage_quote: str | None  # the words that deny any damage
    extraction_status: str | None  # null when unknown
    field_status: dict[str, str]  # tells "not stated" from "could not be settled"


class Dataset(Contract):
    report_count: int
    first_date: dt.date
    last_date: dt.date
    with_coordinates: int
    without_coordinates: int
    extraction_status: dict[str, int]


InferenceStatus = Literal["available", "unavailable", "unknown"]


class Health(Contract):
    data_status: Literal["ready", "not_ready"]
    inference_status: InferenceStatus


class Problem(BaseModel):
    code: str
    message: str


class Failure(BaseModel):
    error: Problem
    trace_id: str
