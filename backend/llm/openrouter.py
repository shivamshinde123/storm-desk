"""Chat with a free model hosted by OpenRouter. Prompts leave this machine."""

import http.client
import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

from backend.llm.ollama import Message, NoRedirects, ProviderError

URL = "https://openrouter.ai/api/v1"
# Part of the model identity, like the Ollama options. A reply that reasons first is slower,
# and its reasoning would use up the token limit.
OPTIONS = {"temperature": 0, "seed": 0, "max_tokens": 8192, "reasoning": {"enabled": False}}
ATTEMPTS = 5
LONGEST_WAIT = 90.0  # seconds; the per-minute limit clears within this, the daily one does not
_TEMPORARY = (408, 429, 500, 502, 503, 504, 529)


class OpenRouterProvider:
    """One free model, with no tools, plugins or web search.

    Only `:free` models are accepted, and each request sets a maximum price of zero, so a key
    with credit on it cannot be charged.
    """

    def __init__(self, model: str, key: str, timeout: float, url: str = URL) -> None:
        if not model.endswith(":free"):
            raise ProviderError(f"model {model!r} is not free; use an ID that ends in :free")
        self._url = url
        self._timeout = timeout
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
        if "structured_outputs" not in entry.get("supported_parameters", []):
            raise ProviderError(f"model {model!r} does not support structured outputs")
        self._model = model
        # The dated name shows when OpenRouter starts serving another version.
        version = entry.get("canonical_slug") or model
        self.identity = f"openrouter/{version} {json.dumps(OPTIONS, sort_keys=True)}"

    @classmethod
    def from_env(cls) -> "OpenRouterProvider":
        model = os.environ.get("APP_MODEL", "").strip()
        key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        if not model or len(key.split()) != 1:  # a broken header error would show the key
            raise ProviderError("set OPENROUTER_API_KEY, and APP_MODEL to a free OpenRouter model")
        return cls(model, key, float(os.environ.get("OPENROUTER_TIMEOUT_SECONDS", "120")))

    def chat(self, messages: list[Message], schema: dict[str, Any]) -> str:
        """Return the reply text, constrained to a JSON schema but not yet trusted."""
        reply = self._request(
            "/chat/completions",
            OPTIONS
            | {
                "model": self._model,
                "messages": messages,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "reply", "strict": True, "schema": schema},
                },
                "provider": {
                    "require_parameters": True,  # never drop the schema silently
                    "max_price": {"prompt": 0, "completion": 0},
                },
            },
        )
        choice = (reply.get("choices") or [{}])[0]
        content = (choice.get("message") or {}).get("content")
        if not isinstance(content, str) or not content or choice.get("finish_reason") == "error":
            raise ProviderError("OpenRouter returned no completed message")
        return content

    def _request(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        """Send one request, waiting out short rate limits and provider outages."""
        for attempt in range(1, ATTEMPTS + 1):
            status, headers, reply = self._send(path, body)
            if status == 200:
                return reply
            wait = _wait(headers, attempt)
            if status not in _TEMPORARY or attempt == ATTEMPTS or wait > LONGEST_WAIT:
                break
            time.sleep(wait)
        detail = str(reply.get("error", reply))[:500]
        raise ProviderError(f"OpenRouter returned HTTP {status}: {detail}")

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
                text = error.read(2000).decode(errors="replace")
                return error.code, error.headers, {"error": text}
        # Unreachable, timed out, cut off, or not JSON.
        except (OSError, ValueError, http.client.HTTPException) as error:
            raise ProviderError(f"OpenRouter request failed: {error}") from error
        if not isinstance(reply, dict):
            raise ProviderError("OpenRouter returned an unexpected reply")
        # An upstream failure can arrive as a successful response that holds only an error.
        if isinstance(failure := reply.get("error"), dict):
            code = failure.get("code")
            return code if isinstance(code, int) and code != 200 else 502, headers, reply
        return status, headers, reply


def _wait(headers: Any, attempt: int) -> float:
    """Return the seconds to wait before a retry: the server's hint, or a doubling delay."""
    try:
        if hint := headers.get("Retry-After"):
            return max(float(hint), 1.0)
        if reset := headers.get("X-RateLimit-Reset"):  # milliseconds since 1970
            return max(float(reset) / 1000 - time.time(), 1.0)
    except ValueError:
        pass
    return 2.0**attempt
