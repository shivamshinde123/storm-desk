"""Chat and embed with free models hosted by OpenRouter. Prompts leave this machine.

While the free limit is used up, questions go to a paid Claude Haiku or Sonnet model instead.
The extraction can use such a paid model from the start.
"""

import http.client
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from copy import copy
from email.utils import parsedate_to_datetime
from typing import Any

from backend.llm.ollama import (
    LimitReached,
    Message,
    NoCredit,
    NoRedirects,
    ProviderError,
    checked_vectors,
)

URL = "https://openrouter.ai/api/v1"
# Part of the model identity, like the Ollama options. A reply that reasons first is slower,
# and its reasoning would use up the token limit.
OPTIONS = {"temperature": 0, "seed": 0, "max_tokens": 8192, "reasoning": {"enabled": False}}
ATTEMPTS = 5
PAID_MODEL = "anthropic/claude-haiku-5.5"
PAID_MODELS = re.compile(r"anthropic/claude-(haiku|sonnet)-[\d.]+")  # the owner allows no other
# Dollars per million tokens, if paid, and no fixed fee.
MAX_PRICE = {
    "haiku": {"prompt": 0.2, "completion": 0.6, "request": 0},
    "sonnet": {"prompt": 2.5, "completion": 12, "request": 0},
}
# Claude has no embeddings, and a question can only be compared with vectors of the same model.
MAX_EMBEDDING_PRICE = {"prompt": 0.2, "request": 0}
EMBEDDING_BATCH = 50  # texts in one request
LONGEST_WAIT = 90.0  # seconds; the per-minute limit clears within this, the daily one does not
A_WEEK = 7 * 86400.0  # a hint beyond this is taken as malformed
_TEMPORARY = (408, 429, 500, 502, 503, 504, 529)
_DROPPED = (ConnectionError, http.client.IncompleteRead)


class OpenRouterProvider:
    """One free model, with no tools, plugins or web search.

    Only `:free` models are accepted, and each request sets a maximum token price of zero and
    turns off web search, which an account can enable by default and which costs extra.
    While `may_pay` agrees, a request that meets the free limit is sent to `paid_model`.
    """

    needs = "structured_outputs"  # the model must support this parameter
    options: dict[str, Any] = OPTIONS
    free_only = True  # refuse a model without a free version
    variable = "APP_MODEL"

    def __init__(
        self,
        model: str,
        key: str,
        timeout: float,
        url: str = URL,
        embedding_model: str = "",
        paid_model: str = PAID_MODEL,
    ) -> None:
        if self.free_only and not model.endswith(":free"):
            raise ProviderError(f"model {model!r} is not free; use an ID that ends in :free")
        family = PAID_MODELS.fullmatch(paid_model)
        if paid_model and not family:
            raise ProviderError(f"PAID_MODEL must be a Claude Haiku or Sonnet, not {paid_model!r}")
        self.paid_model = paid_model  # empty to never pay
        self._paid_price = MAX_PRICE[family[1]] if family else {}
        self._url = url
        self._key = key
        self._timeout = timeout
        # These three are set on a copy for one question.
        self.may_pay: Callable[[], bool] = lambda: False  # asked before each paid request
        self.spent = 0.0  # dollars that OpenRouter reported
        self._lock = threading.Lock()
        self.settled = True  # whether it reported the cost of every paid request
        self._blocked_until: dict[str, float] = {}  # when a long rate limit ends, by model
        self._headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        # A redirect would carry the key to another address.
        self._opener = urllib.request.build_opener(NoRedirects())

        # This list needs a valid key and leaves out models that the account's settings block.
        offered = self._request("/models/user").get("data") or []
        entry = next((m for m in offered if m.get("id") == model), None)
        if entry is None:
            raise ProviderError(
                f"model {model!r} is not available to this account; "
                "check the ID and https://openrouter.ai/settings/privacy"
            )
        if self.needs not in entry.get("supported_parameters", []):
            needs = self.needs.replace("_", " ")
            raise ProviderError(f"model {model!r} does not support {needs}")
        self._model = model
        self.embedding_model = embedding_model
        free = embedding_model.endswith(":free")  # questions can be answered without it
        self.embedding = f"openrouter/{embedding_model}" if free else None
        # The dated name shows when OpenRouter starts serving another version.
        version = entry.get("canonical_slug") or model
        self.identity = f"openrouter/{version} {json.dumps(self.options, sort_keys=True)}"

    @classmethod
    def from_env(cls) -> "OpenRouterProvider":
        model = os.environ.get(cls.variable, "").strip()
        key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        if not model or len(key.split()) != 1:  # a broken header error would show the key
            raise ProviderError(
                f"set OPENROUTER_API_KEY, and {cls.variable} to a free OpenRouter model"
            )
        paid = os.environ.get("PAID_MODEL", "").strip() or PAID_MODEL
        return cls(
            model,
            key,
            float(os.environ.get("OPENROUTER_TIMEOUT_SECONDS", "120")),
            embedding_model=os.environ.get("EMBED_MODEL", "").strip(),
            paid_model="" if paid.lower() == "none" else paid,
        )

    def chat(self, messages: list[Message], schema: dict[str, Any]) -> str:
        """Return the reply text, constrained to a JSON schema but not yet trusted."""
        reply = self._post(
            "/chat/completions",
            self.options
            | {
                "model": self._model,
                "messages": messages,
                "response_format": self._format(schema),
                "plugins": [{"id": "web", "enabled": False}],
                "provider": {"require_parameters": True},  # never drop the schema silently
            },
            # Claude models do not accept these two.
            {"model": self.paid_model, "temperature": None, "seed": None},
            self._paid_price,
        )
        try:
            choice = reply["choices"][0]
            content = choice["message"]["content"]
            done = choice.get("finish_reason") != "error"
        except (AttributeError, LookupError, TypeError):
            content, done = None, False
        if not isinstance(content, str) or not content or not done:
            raise ProviderError("OpenRouter returned no completed message")
        return content

    def _format(self, schema: dict[str, Any]) -> dict[str, Any]:
        reply = {"name": "reply", "strict": True, "schema": schema}
        return {"type": "json_schema", "json_schema": reply}

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one vector per text, in order."""
        if not self.embedding:
            raise ProviderError("set EMBED_MODEL to an OpenRouter embedding ID that ends in :free")
        vectors = []
        for start in range(0, len(texts), EMBEDDING_BATCH):
            batch = [*texts[start : start + EMBEDDING_BATCH]]
            # The free and the paid endpoint of one model can differ in what they assume without
            # an input type, and then their vectors cannot be compared. Reports are embedded like
            # questions, which ranked the text questions of the evaluation equally well.
            body = {
                "model": self.embedding_model,
                "input": batch,
                "input_type": "search_query",
            }
            paid = {"model": self.embedding_model.removesuffix(":free")}
            items = self._post("/embeddings", body, paid, MAX_EMBEDDING_PRICE).get("data")
            try:
                found = {item["index"]: item["embedding"] for item in items}
                vectors += [found[number] for number in range(len(batch))]
                complete = len(items) == len(batch)
            except (KeyError, TypeError):
                complete = False
            if not complete:
                raise ProviderError("OpenRouter returned incomplete embeddings")
        return checked_vectors(vectors, len(texts))

    def _post(
        self, path: str, body: dict[str, Any], paid: dict[str, Any], prices: dict[str, float]
    ) -> dict[str, Any]:
        """Send to the free model. At its limit, send with the changes in `paid` if allowed."""
        free = dict.fromkeys(prices or MAX_PRICE["haiku"], 0)
        try:
            return self._request(path, self._priced(body, free))
        except LimitReached:
            if not self.paid_model or not self.may_pay():
                raise
        return self._request(path, self._priced(body | paid, prices), True)

    @staticmethod
    def _priced(body: dict[str, Any], prices: dict[str, float]) -> dict[str, Any]:
        """Set the highest price, and leave out what the model does not accept."""
        body = body | {"provider": body.get("provider", {}) | {"max_price": prices}}
        return {name: value for name, value in body.items() if value is not None}

    def _pay(self, path: str, body: dict[str, Any]) -> tuple[int, Any, dict[str, Any]]:
        """Send one paid request and note its cost. A request that fails late can cost too."""
        if not self.may_pay():
            raise ProviderError("the question was stopped before a paid request")
        settled, self.settled = self.settled, False  # until the reply tells the cost
        status, headers, reply = self._send(path, body)
        usage = reply.get("usage")
        cost = usage.get("cost") if isinstance(usage, dict) else None
        if isinstance(cost, int | float):
            with self._lock:  # the evaluation shares one provider between threads
                self.spent += cost
            self.settled = settled
        elif "usage" not in reply and 400 <= status < 500 and status != 408:
            self.settled = settled  # refused before it started
        return status, headers, reply

    def _request(
        self, path: str, body: dict[str, Any] | None = None, paid: bool = False
    ) -> dict[str, Any]:
        """Send one request, waiting out short rate limits and provider outages."""
        target = body["model"] if body else path
        until = self._blocked_until.get(target, 0.0)
        if time.time() < until:
            raise LimitReached("OpenRouter's rate limit for this key is still in force", until)
        for attempt in range(1, ATTEMPTS + 1):
            status, headers, reply = (self._pay if paid else self._send)(path, body)
            if status == 200:
                return reply
            hint = _hint(headers)
            wait = hint or 2.0**attempt
            # Another failure of a paid request can have cost something, so do not repeat it.
            repeatable = status == 429 if paid else status in _TEMPORARY
            if not repeatable or attempt == ATTEMPTS or wait > LONGEST_WAIT:
                break
            time.sleep(wait)
        detail = str(reply.get("error", reply)).replace(self._key, "[key]")[:500]
        message = f"OpenRouter returned HTTP {status}: {detail}"
        # A provider that is busy says nothing about the limit of this account. Only that one
        # is remembered, and may lead to payment.
        if status == 429 and (body is None or _free_limit(reply)):
            until = hint and time.time() + hint
            if until and wait > LONGEST_WAIT:
                self._blocked_until[target] = until
            raise LimitReached(message, until)
        raise (NoCredit if status == 402 else ProviderError)(message)

    def _send(self, path: str, body: dict[str, Any] | None) -> tuple[int, Any, dict[str, Any]]:
        request = urllib.request.Request(
            self._url + path,
            data=None if body is None else json.dumps(body).encode(),
            headers=self._headers,
        )
        try:
            try:
                with self._opener.open(request, timeout=self._timeout) as response:
                    status, headers, reply = 200, response.headers, json.load(response)
            except urllib.error.HTTPError as error:
                status, headers, reply = error.code, error.headers, _failure(error)
        # Unreachable, timed out, cut off, or not JSON.
        except (OSError, ValueError, http.client.HTTPException) as error:
            # A dropped connection is worth a retry. A timeout or no network is not.
            if isinstance(getattr(error, "reason", error), _DROPPED):
                return 502, {}, {"error": f"connection lost: {error}"}
            raise ProviderError(f"OpenRouter request failed: {error}") from error
        if not isinstance(reply, dict):
            raise ProviderError("OpenRouter returned an unexpected reply")
        if status != 200:
            # With an ID or usage, the request was accepted and failed later. Like below, that
            # is no refusal that may lead to payment or be repeated for money.
            if not (reply.get("id") or reply.get("usage")):
                return status, headers, reply
            return (502 if status == 429 else status), headers, {"usage": None} | reply
        # An upstream failure can arrive as a successful response that holds only an error.
        choices = reply.get("choices")
        first = choices[0] if isinstance(choices, list) and choices else None
        for part in (reply, first):
            if isinstance(part, dict) and isinstance(failure := part.get("error"), dict):
                code = failure.get("code")
                code = code if isinstance(code, int) and code not in (200, 429) else 502
                return code, headers, {"error": failure, "usage": reply.get("usage")}
        return status, headers, reply


class ExtractionProvider(OpenRouterProvider):
    """The model in EXTRACTION_MODEL: free, or a Claude Haiku or Sonnet that is paid at once."""

    free_only = False
    variable = "EXTRACTION_MODEL"

    def __init__(self, model: str, *args: Any, paid_model: str = "", **more: Any) -> None:
        paid = not model.endswith(":free")
        if paid and not PAID_MODELS.fullmatch(model):
            raise ProviderError(
                f"{self.variable} must end in :free, or be a Claude Haiku or Sonnet, not {model!r}"
            )
        # A free model stays free: at its limit, the report waits for the next run.
        super().__init__(model, *args, paid_model=model if paid else "", **more)
        self.may_pay = lambda: paid  # naming a paid model is the consent

    def _post(
        self, path: str, body: dict[str, Any], paid: dict[str, Any], prices: dict[str, float]
    ) -> dict[str, Any]:
        if body["model"] != self.paid_model:  # a free model, or embeddings, which stay free
            free = copy(self)
            free.paid_model = ""
            return super(ExtractionProvider, free)._post(path, body, paid, prices)
        return self._request(path, self._priced(body | paid, prices), True)


def _failure(error: urllib.error.HTTPError) -> dict[str, Any]:
    text = error.read(20_000).decode(errors="replace")
    try:
        reply = json.loads(text)
    except ValueError:
        reply = None
    return reply if isinstance(reply, dict) else {"error": text}


def _free_limit(reply: dict[str, Any]) -> bool:
    """Tell whether OpenRouter refused because the free requests of this account are used up."""
    error = reply.get("error")
    if not isinstance(error, dict):
        return False
    metadata = error.get("metadata")
    source = metadata.get("limit_source") if isinstance(metadata, dict) else None
    return str(source).startswith("openrouter_free_tier") or "free-models-per-" in str(
        error.get("message")
    )


def _hint(headers: Any) -> float | None:
    """Return the seconds to wait before a retry, if the server names a usable time."""
    now = time.time()
    for name, read in (
        ("Retry-After", float),
        ("Retry-After", lambda date: parsedate_to_datetime(date).timestamp() - now),
        ("X-RateLimit-Reset", lambda milliseconds: float(milliseconds) / 1000 - now),
    ):
        try:
            wait = read(headers.get(name))
        except (TypeError, ValueError, OSError):  # absent or malformed
            continue
        if math.isfinite(wait) and wait < A_WEEK:
            return max(wait, 1.0)
    return None
