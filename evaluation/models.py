"""What the two reference models return, and the client that asks them.

B and C are other models than the app's. They see the supplied reports
and these contracts, never the app's output while references are made.
"""

import hashlib
import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from backend.llm.openrouter import (
    MODEL,
    MODELS,
    LimitReached,
    Message,
    NoCredit,
    OpenRouterProvider,
    ProviderError,
)
from backend.schemas.storm import DamagedAsset, EventType, TornadoRating

log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "data" / "evaluation"  # holds words of the reports, so Git ignores it
ATTEMPTS = 3
PAUSE = 20.0  # seconds, so that a short network failure can pass


def prompt(name: str) -> str:
    return (ROOT / "prompts" / f"{name}.md").read_text("utf-8")


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- Labels of one report ----------------------------------------------------------------


class Quoted[T](Reply):
    value: T
    quote: str


class Wind(Reply):
    value: float
    unit: Literal["mph", "knots", "other"]
    quote: str


class Labels(Reply):
    """The facts of one report. Null or an empty list means that the text does not state it."""

    id: str
    event_type: EventType | None
    deaths: Quoted[int] | None
    injuries: Quoted[int] | None
    property_damage_usd: Quoted[float] | None
    hail: list[Quoted[str]]  # inches as a number, or the object it is compared with
    wind: list[Wind]
    tornado_rating: Quoted[TornadoRating] | None
    damaged: list[Quoted[DamagedAsset]]


class LabelBatch(Reply):
    reports: list[Labels]


# --- Meaning of one question --------------------------------------------------------------

Field = Literal[
    "id", "state", "county", "date", "time", "event_type", "deaths", "injuries",
    "property_damage_usd", "hail_size_in", "wind_speed_mph", "tornado_rating", "damaged",
]  # fmt: skip


class Condition(Reply):
    field: Field
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte"]
    value: str | float


class Intent(Reply):
    """A calculation over the reports that meet every condition."""

    operation: Literal["count", "sum", "average", "minimum", "maximum", "percentage", "list"]
    field: Field | None
    conditions: list[Condition]
    share: list[Condition]  # percentage only: the condition whose share is asked
    group_by: Literal["state", "county", "month", "event_type", "tornado_rating", "damaged"] | None
    rank: Literal["highest", "lowest"] | None
    top: int | None


class Meaning(Reply):
    kind: Literal["calculation", "text", "both", "unanswerable", "ambiguous"]
    intent: Intent | None
    insists_on_complete: bool


class Proposal(Reply):
    """A question by B with its own reading of it. C reads the question without that."""

    question: str
    meaning: Meaning


class Proposals(Reply):
    questions: list[Proposal]


class Meanings(Reply):
    meanings: list[Meaning]


class FollowUp(Reply):
    conversation: int
    follow_up: str
    meaning: Meaning


class FollowUps(Reply):
    follow_ups: list[FollowUp]


class Relevant(Reply):
    question: int
    report_id: str
    quote: str


class RelevantBatch(Reply):
    relevant: list[Relevant]


# --- Judgement of the app ----------------------------------------------------------------


class PassageVerdict(Reply):
    passage: int
    helps: bool
    faithful: bool


class AnswerVerdict(Reply):
    passages: list[PassageVerdict]
    answers_question: Literal["yes", "partly", "no"]
    reason: str


class RecordVerdict(Reply):
    id: str
    unsupported_fields: list[str]  # the quote does not show the value
    summary_supported: bool
    reason: str


class RecordVerdicts(Reply):
    records: list[RecordVerdict]


# --- Client ------------------------------------------------------------------------------


class Model(OpenRouterProvider):
    """A reference model. Its replies are kept, so a rerun asks only what is new."""

    needs = "response_format"
    options = {"max_tokens": 16384, "reasoning": {"effort": "low"}}  # Sonnet always thinks
    max_price = {"prompt": 2.5, "completion": 12, "request": 0}
    # Each thread runs one request at a time, and must not read the state of another one.
    _local = threading.local()
    settled = property(
        lambda self: getattr(self._local, "settled", True),
        lambda self, value: setattr(self._local, "settled", value),
    )

    @classmethod
    def named(cls, variable: str) -> "Model":
        model, key = os.environ.get(variable, "").strip(), os.environ.get("OPENROUTER_API_KEY", "")
        others = {"APP_MODEL", "BENCHMARK_MODEL", "EVALUATOR_MODEL"} - {variable}
        # An unset APP_MODEL is the app's default model.
        taken = {os.environ.get(name, "").strip() for name in others}
        if "APP_MODEL" in others and not os.environ.get("APP_MODEL", "").strip():
            taken.add(MODEL)
        if not model or model in taken:
            raise ProviderError(f"set {variable} to a model that has no other role")
        if not MODELS.fullmatch(model):
            raise ProviderError(f"{variable} must be a Claude Haiku or Sonnet model")
        return cls(model, key.strip(), 300)  # without --credits, it sends nothing

    def _post(self, path: str, body: dict[str, Any], prices: Any) -> dict[str, Any]:
        if not self.may_pay():
            raise LimitReached("the dollars given with --credits are spent", None)
        return super()._post(path, body, self.max_price)

    def ask[T: Reply](self, system: str, user: str, form: type[T]) -> T:
        """Return a checked reply. Invalid ones are sent back, at most twice."""
        schema = json.dumps(form.model_json_schema(), separators=(",", ":"))
        messages: list[Message] = [
            {
                "role": "system",
                "content": f"{system}\n\nReturn one JSON object that fits this schema:\n{schema}",
            },
            {"role": "user", "content": user},
        ]
        paths = []
        for _ in range(ATTEMPTS):
            text, path = self._kept(messages)
            paths.append(path)
            try:
                return form.model_validate_json(_bare(text))
            except ValidationError as error:
                problem = str(error)[:1500]
            messages += [
                {"role": "assistant", "content": text},
                {"role": "user", "content": f"This is not valid: {problem}\nReturn it corrected."},
            ]
        for path in paths:  # a rerun starts over
            path.unlink(missing_ok=True)
        raise ProviderError(f"{self._model} returned no valid reply: {problem}")

    def _kept(self, messages: list[Message]) -> tuple[str, Path]:
        key = json.dumps([self.identity, messages], sort_keys=True).encode()
        path = WORK / "replies" / f"{hashlib.sha256(key).hexdigest()[:32]}.json"
        if path.exists():
            return json.loads(path.read_text("utf-8"))["reply"], path
        text = self._reply(messages)
        path.parent.mkdir(parents=True, exist_ok=True)
        entry: dict[str, Any] = {"model": self.identity, "messages": messages, "reply": text}
        partial = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
        partial.write_text(json.dumps(entry, ensure_ascii=False), "utf-8")
        partial.replace(path)  # an interrupted write is never read
        return text, path

    def _reply(self, messages: list[Message]) -> str:
        """Ask again after an empty reply or a refused request: a long run should survive that."""
        for attempt in range(1, ATTEMPTS + 1):
            self.settled = True  # each request answers for its own cost
            try:
                return self.chat(messages, {})
            except LimitReached:
                raise
            except ProviderError as error:
                # OpenRouter reserves credit for what is running. That clears in about 2 minutes.
                busy = "in_flight_budget" in str(error)
                if not self.settled:  # it may have run, so count the most that it can cost
                    prompt = len(json.dumps(messages))  # never fewer characters than tokens
                    most = self.options["max_tokens"] * self.max_price["completion"]
                    self.spent += (prompt * self.max_price["prompt"] + most) / 1e6
                    self.settled = True
                    raise  # asking again could pay twice; a rerun asks again
                if attempt == ATTEMPTS or (isinstance(error, NoCredit) and not busy):
                    raise
                log.warning("%s: %s", self._model, error)
                time.sleep(130 if busy else PAUSE * attempt)
        raise AssertionError("unreachable")

    def _format(self, schema: dict[str, Any]) -> dict[str, Any]:
        return {"type": "json_object"}


def _bare(text: str) -> str:
    """Drop a code fence or words around the object."""
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if 0 <= start < end else text


def allow(dollars: float, *models: OpenRouterProvider) -> None:
    """Let the models spend this much together.

    ponytail: requests that already run still finish, so WORKERS of them can go over the limit by
    some cents. Reserve the highest cost of each one if the limit must be exact.
    """
    for model in models:
        model.may_pay = lambda: spent(*models) < dollars


def spent(*models: OpenRouterProvider) -> float:
    return sum(model.spent for model in models)


def different(*models: Any) -> None:
    """Raise ValueError if two roles are played by one model, also under two names."""
    names = [model.identity.split(" ")[0] for model in models]
    if len(set(names)) < len(names):
        raise ValueError(f"the roles need different models, not {', '.join(names)}")
