"""Chat with a paid Claude Haiku or Sonnet model, and embed, at OpenRouter.

Prompts leave this machine, and every request is paid from the owner's OpenRouter credit.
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
from email.utils import parsedate_to_datetime
from typing import Any

URL = "https://openrouter.ai/api/v1"
# Part of the model identity. A reply that reasons first is slower, and its reasoning would use
# up the token limit. Claude models accept no temperature or seed.
OPTIONS = {"max_tokens": 8192, "reasoning": {"enabled": False}}
ATTEMPTS = 5
MODEL = "anthropic/claude-haiku-5.5"
MODELS = re.compile(r"anthropic/claude-(haiku|sonnet)-[\d.]+")  # the owner allows no other
# Dollars per million tokens, and no fixed fee.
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

type Message = dict[str, str]


class ProviderError(RuntimeError):
    """Inference could not run. This says nothing about the report."""


class NotSent(ProviderError):
    """A request that pays was stopped before it was sent, since `may_pay` refused."""


class LimitReached(ProviderError):
    """The provider refuses requests for a while."""

    def __init__(self, message: str, until: float | None) -> None:
        super().__init__(message)
        self.until = until  # seconds since 1970, if the provider named a time


class NoCredit(ProviderError):
    """The provider's account has no credit left."""


class NoRedirects(urllib.request.HTTPRedirectHandler):
    """Keep every request at the configured address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def checked_vectors(vectors: Any, count: int) -> list[list[float]]:
    """Return the vectors at length 1, or raise ProviderError unless all can be compared."""
    try:
        lengths = [math.hypot(*vector) for vector in vectors]
        usable = len(vectors) == count and len({len(vector) for vector in vectors}) == 1
    except (OverflowError, TypeError):
        usable = False
    # A zero vector has no direction. Length 1 keeps tiny and huge numbers exact in the store.
    if not usable or not all(length and math.isfinite(length) for length in lengths):
        raise ProviderError("the provider returned no usable embeddings")
    return [[x / n for x in vector] for vector, n in zip(vectors, lengths, strict=True)]


class OpenRouterProvider:
    """One Claude Haiku or Sonnet model, with no tools, plugins or web search.

    Each request sets a maximum token price and turns off web search, which an account can
    enable by default and which costs extra. Nothing is sent unless `may_pay` agrees.
    """

    needs = "structured_outputs"  # the model must support this parameter
    options: dict[str, Any] = OPTIONS

    def __init__(
        self, model: str, key: str, timeout: float, url: str = URL, embedding_model: str = ""
    ) -> None:
        if not re.fullmatch(r"[!-~]+", key):  # a broken header error would show the key
            raise ProviderError("set OPENROUTER_API_KEY to the key alone")
        family = MODELS.fullmatch(model)
        if not family:
            raise ProviderError(f"the model must be a Claude Haiku or Sonnet, not {model!r}")
        if embedding_model.endswith(":free"):
            raise ProviderError("EMBED_MODEL must be a paid model; leave out :free")
        self._price = MAX_PRICE[family[1]]
        self._url = url
        self._key = key
        self._timeout = timeout
        # These three are set on a copy for one question.
        self.may_pay: Callable[[], bool] = lambda: False  # asked before each request that pays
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
        self.embedding_model = embedding_model  # questions can be answered without it
        self.embedding = f"openrouter/{embedding_model}" if embedding_model else None
        # The dated name shows when OpenRouter starts serving another version.
        version = entry.get("canonical_slug") or model
        self.identity = f"openrouter/{version} {json.dumps(self.options, sort_keys=True)}"

    @classmethod
    def from_env(cls, variable: str = "APP_MODEL") -> "OpenRouterProvider":
        """Return the model in `variable`, else in APP_MODEL, else Claude Haiku 5.5."""
        model = os.environ.get(variable, "").strip() or os.environ.get("APP_MODEL", "").strip()
        key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        return cls(
            model or MODEL,
            key,
            float(os.environ.get("OPENROUTER_TIMEOUT_SECONDS", "120")),
            embedding_model=os.environ.get("EMBED_MODEL", "").strip(),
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
            self._price,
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
            raise ProviderError("set EMBED_MODEL to an OpenRouter embedding model")
        vectors = []
        for start in range(0, len(texts), EMBEDDING_BATCH):
            batch = [*texts[start : start + EMBEDDING_BATCH]]
            # Endpoints of one model can differ in what they assume without an input type, and
            # then their vectors cannot be compared. Reports are embedded like questions, which
            # ranked the text questions of the evaluation equally well.
            body = {
                "model": self.embedding_model,
                "input": batch,
                "input_type": "search_query",
            }
            items = self._post("/embeddings", body, MAX_EMBEDDING_PRICE).get("data")
            try:
                found = {item["index"]: item["embedding"] for item in items}
                vectors += [found[number] for number in range(len(batch))]
                complete = len(items) == len(batch)
            except (KeyError, TypeError):
                complete = False
            if not complete:
                raise ProviderError("OpenRouter returned incomplete embeddings")
        return checked_vectors(vectors, len(texts))

    def _post(self, path: str, body: dict[str, Any], prices: dict[str, float]) -> dict[str, Any]:
        """Send one paid request with the highest price that it may cost."""
        body = body | {"provider": body.get("provider", {}) | {"max_price": prices}}
        return self._request(path, body, True)

    def _pay(self, path: str, body: dict[str, Any]) -> tuple[int, Any, dict[str, Any]]:
        """Send one paid request and note its cost. A request that fails late can cost too."""
        if not self.may_pay():
            raise NotSent("the question was stopped before a request that pays")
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
            # A paid request is repeated only after a rate limit, which refuses it before it
            # starts. After a dropped connection or an outage, it may have run and cost.
            repeatable = (status == 429 and "usage" not in reply) if paid else status in _TEMPORARY
            if not repeatable or attempt == ATTEMPTS or wait > LONGEST_WAIT:
                break
            time.sleep(wait)
        detail = str(reply.get("error", reply)).replace(self._key, "[key]")[:500]
        message = f"OpenRouter returned HTTP {status}: {detail}"
        if status == 429:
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
                return 502, {}, {"error": "connection lost"}
            detail = str(error).replace(self._key, "[key]")
            raise ProviderError(f"OpenRouter request failed: {detail}") from None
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


def _failure(error: urllib.error.HTTPError) -> dict[str, Any]:
    text = error.read(20_000).decode(errors="replace")
    try:
        reply = json.loads(text)
    except ValueError:
        reply = None
    return reply if isinstance(reply, dict) else {"error": text}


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
