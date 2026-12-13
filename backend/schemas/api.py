"""What the HTTP API accepts and returns, besides the answer itself."""

import datetime as dt
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from backend.schemas.answer import Credits
from backend.schemas.storm import Contract, NonBlank, StormRecord

MAX_QUESTION = 1000  # characters
MAX_TURNS = 5  # earlier questions that a follow-up can refer to


QuestionText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION)
]


class Turn(Contract):
    """An earlier question and its answer, as the API returned them."""

    question: QuestionText
    answer: NonBlank  # without a limit, since an answer can list every report


class Question(Contract):
    question: QuestionText
    history: Annotated[list[Turn], Field(max_length=MAX_TURNS)] = []  # oldest first
    use_credits: bool = False  # pay if the free limit is reached; only the user may decide this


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


class ReportRow(Contract):
    """One line of the report table, without text or quotes."""

    id: str
    state: str
    county: str
    date: dt.date
    lat: float | None  # null unless both coordinates can be plotted
    lon: float | None
    event_type: str | None
    tornado_rating: str | None
    wind_speed_mph: float | None
    hail_size_in: float | None
    property_damage_usd: float | None
    injuries: int | None
    deaths: int | None
    unsettled: list[str]  # empty fields about which the text may say something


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
    credits: Credits | None = None  # a failed question can cost too
