"""Chat and embed with models that run on this machine."""

import json
import math
import os
import urllib.error
import urllib.request
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlsplit

# Deterministic decoding. The context must hold the prompt, the longest supplied narrative
# (4,495 characters), one earlier reply, its corrections and a new reply. A larger one costs
# memory that a 16 GB laptop needs for the model. These options are part of the model
# identity, so changing them retires earlier checkpoints.
OPTIONS = {"temperature": 0, "seed": 0, "num_ctx": 10240, "num_predict": 2560}

type Message = dict[str, str]


class ProviderError(RuntimeError):
    """Inference could not run. This says nothing about the report."""


def checked_vectors(vectors: Any, count: int) -> list[list[float]]:
    """Return the vectors, or raise ProviderError unless all of them can be compared."""
    if (
        not isinstance(vectors, list)
        or len(vectors) != count
        or not all(isinstance(v, list) and v and len(v) == len(vectors[0]) for v in vectors)
        or not all(isinstance(x, int | float) and math.isfinite(x) for v in vectors for x in v)
        or not all(map(any, vectors))  # a zero vector has no direction
    ):
        raise ProviderError("the provider returned no usable embeddings")
    return vectors


class NoRedirects(urllib.request.HTTPRedirectHandler):
    """Keep every request at the configured address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class OllamaProvider:
    """One installed model on a loopback Ollama server, with no tools.

    Ollama can proxy a "cloud" model to a remote host through the same local address, so a
    loopback URL alone does not keep narratives on this machine. Such models are refused.
    """

    def __init__(
        self, model: str, base_url: str, timeout: float, embedding_model: str = ""
    ) -> None:
        parsed = urlsplit(base_url)
        if parsed.scheme not in ("http", "https") or parsed.hostname not in (
            "localhost", "127.0.0.1", "::1"
        ):
            raise ProviderError(f"{base_url} is not a loopback address")
        self._url = base_url.rstrip("/")
        self._timeout = timeout
        # An empty proxy map keeps a configured HTTP proxy from seeing loopback traffic.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirects())

        installed = self._request("/api/tags").get("models", [])
        self._model, version = self._local(installed, model)
        self.identity = f"ollama/{version} {json.dumps(OPTIONS, sort_keys=True)}"
        self.embedding = None
        if embedding_model:
            self._embedding_model, version = self._local(installed, embedding_model)
            self.embedding = f"ollama/{version}"

    @staticmethod
    def _local(installed: list[dict[str, Any]], model: str) -> tuple[str, str]:
        """Return the installed name and exact version, or refuse a model that runs elsewhere."""
        names = (model, f"{model}:latest")
        entry = next((m for m in installed if m.get("name") in names), None)
        if entry is None:
            raise ProviderError(f"model {model!r} is not installed; run: ollama pull {model}")
        if (
            entry["name"].lower().endswith(":cloud")
            or entry.get("remote_host")
            or entry.get("remote_model")
            or not entry.get("digest")
        ):
            raise ProviderError(f"model {model!r} does not run locally")
        return entry["name"], f"{entry['name']}@{entry['digest']}"

    @classmethod
    def from_env(cls) -> "OllamaProvider":
        model = os.environ.get("APP_MODEL", "").strip()
        if not model:
            raise ProviderError("set APP_MODEL to an installed local Ollama model")
        return cls(
            model,
            os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
            float(os.environ.get("OLLAMA_TIMEOUT_SECONDS", "900")),
            os.environ.get("EMBED_MODEL", "").strip(),
        )

    def chat(self, messages: list[Message], schema: dict[str, Any]) -> str:
        """Return the reply text, constrained to a JSON schema but not yet trusted."""
        reply = self._request(
            "/api/chat",
            {
                "model": self._model,
                "messages": messages,
                "format": schema,
                "options": OPTIONS,
                "stream": False,
                "think": False,
                "truncate": False,  # fail when the prompt does not fit; never drop its start
            },
        )
        content = (reply.get("message") or {}).get("content")
        if not isinstance(content, str) or not reply.get("done"):
            raise ProviderError("Ollama returned no completed message")
        return content

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one vector per text, in order."""
        if not self.embedding:
            raise ProviderError("set EMBED_MODEL to an installed local Ollama model")
        reply = self._request(
            "/api/embed", {"model": self._embedding_model, "input": [*texts], "truncate": False}
        )
        return checked_vectors(reply.get("embeddings"), len(texts))

    def _request(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        request = urllib.request.Request(
            self._url + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                reply = json.load(response)
        except urllib.error.HTTPError as error:
            detail = error.read(500).decode(errors="replace")
            raise ProviderError(f"Ollama returned HTTP {error.code}: {detail}") from error
        except (OSError, ValueError) as error:  # unreachable, timed out, or not JSON
            raise ProviderError(f"Ollama request failed: {error}") from error
        if not isinstance(reply, dict):
            raise ProviderError("Ollama returned an unexpected reply")
        return reply
