"""The HTTP API over the prepared data and the question workflow."""

import datetime as dt
import json
import logging
import math
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from contextlib import asynccontextmanager
from copy import copy
from threading import Lock, Thread
from typing import Annotated, Any

from anyio import from_thread
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend import store
from backend.ingestion.extract import Provider
from backend.llm.ollama import LimitReached, Message, NoCredit, ProviderError
from backend.llm.provider import from_env
from backend.schemas.answer import Answer, Credits
from backend.schemas.api import (
    Dataset,
    Failure,
    Health,
    InferenceStatus,
    Problem,
    Question,
    ReportDetail,
    ReportRow,
)
from backend.workflow.ask import PLOTTABLE, EvidenceError, ask
from backend.workflow.planner import PlanError

log = logging.getLogger(__name__)


class Watched:
    """A provider that records whether its last model call worked.

    The result of a question does not show that: a hybrid answer survives a failed call, and an
    invalid plan comes from a model that did respond.
    """

    def __init__(self, provider: Provider, inference: "Inference") -> None:
        self._provider, self._inference = provider, inference

    def __getattr__(self, name: str) -> Any:
        return getattr(self._provider, name)

    def with_credits(self, may_pay: Callable[[], bool]) -> "Watched":
        """Return a copy for one question that may pay. A local model has nothing to pay."""
        provider = copy(self._provider)
        provider.may_pay, provider.spent, provider.settled = may_pay, 0.0, True
        return Watched(provider, self._inference)

    def chat(self, messages: list[Message], schema: dict[str, Any]) -> str:
        try:
            reply = self._provider.chat(messages, schema)
        except ProviderError:
            self._inference.status = "unavailable"
            raise
        self._inference.status = "available"
        return reply


class Inference:
    """The model provider, created when first needed, and the outcome of its last use."""

    def __init__(self) -> None:
        self.status: InferenceStatus = "unknown"
        self._provider: Watched | None = None
        self._lock = Lock()
        self._limit: LimitReached | None = None  # met while creating the provider
        self._check: Thread | None = None

    @property
    def ready(self) -> bool:
        return self._provider is not None

    def provider(self) -> Watched:
        """Return the provider, or raise ProviderError. A failure is tried again next time."""
        with self._lock:
            if self._provider is None:
                if self._limit and time.time() < (self._limit.until or 0):
                    raise LimitReached(str(self._limit), self._limit.until)
                try:
                    self._provider = Watched(from_env(), self)
                except ProviderError as error:
                    self._limit = error if isinstance(error, LimitReached) else None
                    self.status = "unavailable"
                    raise
                self.status = "available"
            return self._provider

    def check(self) -> None:
        """Look for a missing provider in the background, since that can take minutes."""
        if self._provider is None and not (self._check and self._check.is_alive()):
            self._check = Thread(target=self._try, daemon=True)
            self._check.start()

    def _try(self) -> None:
        try:
            self.provider()
        except ProviderError as error:
            log.warning("no inference: %s", error)


inference = Inference()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    inference.check()
    yield


app = FastAPI(
    title="Storm Desk",
    lifespan=lifespan,
    responses={code: {"model": Failure} for code in (422, 500, 503)},
)


def open_data() -> Iterator[store.Prepared]:
    # Opening checks every file and takes about 50 ms for 300 reports. Doing it per request
    # means that rebuilt data is picked up, and stale data refused, without a restart.
    with store.open_prepared() as prepared:
        yield prepared


Data = Annotated[store.Prepared, Depends(open_data)]


@app.get("/health", responses={503: {"model": Health}})
def health(response: Response) -> Health:
    """Report the data and the model separately. Reports can be read without a model."""
    try:
        with store.open_prepared():
            data_status = "ready"
    except store.ArtifactError as error:
        log.warning("the prepared data is not usable: %s", error)
        data_status = "not_ready"
        response.status_code = 503
    inference.check()
    return Health(data_status=data_status, inference_status=inference.status)


@app.get("/dataset")
def dataset(data: Data) -> Dataset:
    count, first, last, located = data.connection.execute(
        f"SELECT count(*), min(date), max(date), count(*) FILTER ({PLOTTABLE}) FROM storm_reports"
    ).fetchone()
    statuses = data.connection.execute(
        "SELECT coalesce(extraction_status, 'unknown') AS status, count(*)"
        " FROM storm_reports GROUP BY status ORDER BY status"
    ).fetchall()
    return Dataset(
        report_count=count,
        first_date=first,
        last_date=last,
        with_coordinates=located,
        without_coordinates=count - located,
        extraction_status=dict(statuses),
    )


SCALARS = (
    "event_type",
    "deaths",
    "injuries",
    "property_damage_usd",
    "hail_size_in",
    "wind_speed_mph",
    "tornado_rating",
)
MEASUREMENTS = ("property_damage_usd", "hail_size_in", "wind_speed_mph")


@app.get("/reports")
def reports(data: Data) -> list[ReportRow]:
    """Return every report for the table. 300 short rows need no pages or filters."""
    place = ("id", "state", "county", "date")
    rows = data.connection.execute(
        f"SELECT {', '.join((*place, *SCALARS))}, field_status,"
        f" CASE WHEN {PLOTTABLE} THEN lat END AS lat, CASE WHEN {PLOTTABLE} THEN lon END AS lon"
        " FROM storm_reports ORDER BY id"
    )
    names = [column[0] for column in rows.description]
    table = []
    for row in rows.fetchall():
        fields = dict(zip(names, row, strict=True))
        status = json.loads(fields.pop("field_status") or "{}")
        for name in MEASUREMENTS:
            fields[name] = None if fields[name] is None else float(fields[name])
        unsettled = [
            name
            for name in SCALARS
            if fields[name] is None and status.get(name, "not_stated") != "not_stated"
        ]
        table.append(ReportRow(**fields, unsettled=unsettled))
    return table


@app.get("/reports/{report_id}", responses={404: {"model": Failure}})
def report(report_id: str, data: Data) -> ReportDetail:
    result = data.connection.execute("SELECT * FROM storm_reports WHERE id = ?", [report_id])
    row = result.fetchone()
    if row is None:
        raise HTTPException(404, "No supplied report has this ID.")
    fields = dict(zip((column[0] for column in result.description), row, strict=True))
    quotes = json.loads(fields["field_evidence"])
    for name in MEASUREMENTS:
        fields[name] = None if fields[name] is None else float(fields[name])
    source = ("id", "state", "county", "date", "time", "lat", "lon", "original_text")
    return ReportDetail(
        **{name: fields[name] for name in (*source, "summary", "extraction_status")},
        **{name: {"value": fields[name], "quote": quotes[name]} for name in SCALARS},
        damaged=quotes["damaged"],
        no_damage_quote=quotes.get("no_damage"),
        field_status=json.loads(fields["field_status"] or "{}"),
    )


@app.post("/ask")
def answer(body: Question, data: Data, request: Request) -> Answer:
    provider = inference.provider()
    if body.use_credits:
        # A user who stops the question or turns credits off closes the connection.
        provider = provider.with_credits(lambda: not from_thread.run(request.is_disconnected))
        request.state.payer = provider
    result = ask(body.question, data, provider, trace_id(request), body.history)
    return result.model_copy(update={"credits": credits(request)})


def credits(request: Request) -> Credits | None:
    """Return what the request has cost so far, if the user allowed paid credits."""
    payer = getattr(request.state, "payer", None)
    return payer and Credits(usd=payer.spent, complete=payer.settled)


# --- Errors ------------------------------------------------------------------------------
# A failure says that processing did not work, never that the reports lack a fact. Details such
# as paths and provider replies go to the log only.


def trace_id(request: Request) -> str:
    """Return one ID for the request, for the answer, the error and the log."""
    if not hasattr(request.state, "trace_id"):
        request.state.trace_id = uuid.uuid4().hex
    return request.state.trace_id


def failure(
    request: Request,
    status: int,
    code: str,
    message: str,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    problem = Problem(code=code, message=message)
    body = Failure(error=problem, trace_id=trace_id(request), credits=credits(request))
    return JSONResponse(body.model_dump(), status, headers)


FAILURES = {
    store.ArtifactError: (
        503,
        "data_not_ready",
        "The report data is missing or out of date. Prepare it as described in the README.",
    ),
    ProviderError: (
        503,
        "inference_unavailable",
        "The question could not be processed. Try again when the model is available.",
    ),
    NoCredit: (
        503,
        "no_credit",
        "The OpenRouter account has no credit left. Add credit there, or wait for the free"
        " requests.",
    ),
    PlanError: (
        500,
        "question_not_understood",
        "The model could not turn this question into a valid search. Try other words.",
    ),
    EvidenceError: (
        500,
        "evidence_not_verified",
        "The answer did not pass the evidence checks, so it is not shown. Try again.",
    ),
    Exception: (500, "internal_error", "Something went wrong while processing the request."),
}


def known_failure(request: Request, error: Exception) -> JSONResponse:
    kind = next(kind for kind in type(error).__mro__ if kind in FAILURES)
    log.error("%s: %s: %s", trace_id(request), type(error).__name__, error)
    return failure(request, *FAILURES[kind])


for kind in FAILURES:
    app.add_exception_handler(kind, known_failure)


@app.exception_handler(LimitReached)
def limit_reached(request: Request, error: LimitReached) -> JSONResponse:
    log.error("%s: %s", trace_id(request), error)
    when = "in a few minutes"
    if error.until:
        # Local time, like the user of this local app. Rounded up to a full minute, except for
        # the second that the calculation of the time can add.
        end = dt.datetime.fromtimestamp(math.ceil((error.until - 1) / 60) * 60).astimezone()
        when = f"after {end:%I:%M %p} ({end:%Z}) on {end:%B} {end.day}"
    message = (
        "The free request limit of the model is reached. Try questions again"
        f" {when}. You can still read the reports."
    )
    # The page offers paid credits for the first code. They do not help while the setup is limited.
    code = "inference_limit_reached" if inference.ready else "inference_unavailable"
    return failure(request, 503, code, message)


@app.exception_handler(StarletteHTTPException)
def http_failure(request: Request, error: StarletteHTTPException) -> JSONResponse:
    if error.status_code == 400:  # FastAPI could not decode the body
        return failure(request, 422, "invalid_request", str(error.detail))
    code = {404: "not_found", 405: "method_not_allowed"}.get(error.status_code, "http_error")
    return failure(request, error.status_code, code, str(error.detail), error.headers)


@app.exception_handler(RequestValidationError)
def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
    problems = (f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors())
    return failure(request, 422, "invalid_request", "; ".join(problems))
