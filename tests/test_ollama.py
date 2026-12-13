"""Local model adapter, exercised against a stub server on this machine."""

import http.client
import io
import json
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from backend.llm.ollama import OllamaProvider, ProviderError

MODELS = [
    {"name": "local:7b", "digest": "abc"},
    {"name": "hosted:cloud", "digest": "def", "remote_host": "https://example.invalid"},
    {"name": "alias:cloud", "digest": "ghi"},
]


@pytest.fixture
def server(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, body):
            data = json.dumps(body).encode()
            self.send_response(server.status)
            if server.redirect:
                self.send_header("Location", server.redirect)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            server.paths.append(self.path)
            self._send({"models": MODELS})

        def do_POST(self):
            server.body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self._send(server.reply)

        def log_message(self, *args):
            pass

    # A configured proxy must not receive the request.
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.status, server.reply = 200, {"message": {"content": "{}"}, "done": True}
    server.redirect = None
    server.paths = []
    server.url = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def test_sends_a_schema_constrained_request_without_tools(server):
    provider = OllamaProvider("local:7b", server.url, 5)
    assert provider.identity.startswith("ollama/local:7b@abc ")
    messages = [{"role": "user", "content": "hi"}]
    assert provider.chat(messages, {"type": "object"}) == "{}"
    assert server.body["messages"] == messages
    assert server.body["format"] == {"type": "object"}
    assert server.body["options"]["temperature"] == 0
    assert "tools" not in server.body


def test_embeds_with_an_installed_model_only(server):
    provider = OllamaProvider("local:7b", server.url, 5, "local:7b")
    assert provider.embedding == "ollama/local:7b@abc"
    server.reply = {"embeddings": [[3.0, 4.0]]}
    assert provider.embed(["hail"]) == [[0.6, 0.8]]
    assert server.body == {"model": "local:7b", "input": ["hail"], "truncate": False}
    for name, problem in (
        ("hosted:cloud", "does not run locally"),
        ("other", "not installed"),
        ("", "EMBED_MODEL"),
    ):
        provider = OllamaProvider("local:7b", server.url, 5, name)
        assert provider.embedding is None  # questions still work
        with pytest.raises(ProviderError, match=problem):
            provider.embed(["hail"])


@pytest.mark.parametrize(
    ("model", "message"),
    [
        ("hosted:cloud", "does not run locally"),
        ("alias:cloud", "does not run locally"),
        ("other", "not installed"),
    ],
)
def test_refuses_remote_and_missing_models(server, model, message):
    with pytest.raises(ProviderError, match=message):
        OllamaProvider(model, server.url, 5)


@pytest.mark.parametrize("url", ["https://ollama.com", "http://192.168.1.2:11434", "nonsense"])
def test_refuses_other_hosts(url):
    with pytest.raises(ProviderError, match="not a loopback address"):
        OllamaProvider("local:7b", url, 5)


def test_refuses_redirects_from_the_local_endpoint(server):
    server.status = 302
    server.redirect = server.url + "/unexpected"
    with pytest.raises(ProviderError, match="HTTP 302"):
        OllamaProvider("local:7b", server.url, 5)
    assert server.paths == ["/api/tags"]


@pytest.mark.parametrize(
    ("status", "reply", "message"),
    [
        (500, {"error": "out of memory"}, "HTTP 500.*out of memory"),
        (200, {"done": True}, "no completed message"),
        (200, {"message": {"content": "{"}, "done": False}, "no completed message"),
        (200, [], "unexpected reply"),
    ],
)
def test_reports_provider_failures(server, status, reply, message):
    provider = OllamaProvider("local:7b", server.url, 5)
    server.status, server.reply = status, reply
    with pytest.raises(ProviderError, match=message):
        provider.chat([], {})


def test_reports_an_error_reply_that_is_cut_off(server, monkeypatch):
    provider = OllamaProvider("local:7b", server.url, 5)

    class CutOff(io.BytesIO):
        def read(self, *args):
            raise http.client.IncompleteRead(b"")

    def fail(*args, **kwargs):
        raise urllib.error.HTTPError(server.url, 500, "error", {}, CutOff())

    monkeypatch.setattr(provider._opener, "open", fail)
    with pytest.raises(ProviderError, match="request failed"):
        provider.chat([], {})


def test_requires_a_configured_model(monkeypatch):
    monkeypatch.delenv("APP_MODEL", raising=False)
    with pytest.raises(ProviderError, match="APP_MODEL"):
        OllamaProvider.from_env()
