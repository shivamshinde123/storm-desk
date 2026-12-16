"""Hosted model adapter, exercised against a stub server on this machine."""

import json
import threading
import time
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from backend.llm import openrouter
from backend.llm.openrouter import (
    MAX_PRICE,
    MODEL,
    LimitReached,
    NoCredit,
    OpenRouterProvider,
    ProviderError,
)
from backend.llm.provider import for_extraction, from_env

SONNET = "anthropic/claude-sonnet-5.5"
MODELS = [
    {
        "id": MODEL,
        "canonical_slug": "anthropic/claude-haiku-5.5-20260101",
        "supported_parameters": ["structured_outputs"],
    },
    {"id": SONNET, "supported_parameters": ["structured_outputs"]},
    {"id": "anthropic/claude-sonnet-4.5", "supported_parameters": ["response_format"]},
]
DONE = {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}
LIMIT = {"error": {"code": 429, "message": "Rate limit exceeded"}}


@pytest.fixture
def server(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, headers, body):
            server.keys.append(self.headers["Authorization"])
            data = json.dumps(body).encode()
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self._send(*server.listing)

        def do_POST(self):
            server.body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            # The last reply repeats.
            self._send(*(server.replies.pop(0) if len(server.replies) > 1 else server.replies[0]))

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.listing = (200, {}, {"data": MODELS})
    server.replies = [(200, {}, DONE)]
    server.keys, server.waits = [], []
    server.url = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(openrouter.time, "sleep", server.waits.append)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def connect(server, model=MODEL, embedding_model=""):
    provider = OpenRouterProvider(model, "secret", 5, server.url, embedding_model)
    provider.may_pay = lambda: True
    return provider


def test_sends_a_paid_schema_constrained_request_without_tools(server):
    provider = connect(server)
    assert provider.identity.startswith("openrouter/anthropic/claude-haiku-5.5-20260101 ")
    messages = [{"role": "user", "content": "hi"}]
    server.replies = [(200, {}, DONE | {"usage": {"cost": 0.0004}})]
    assert provider.chat(messages, {"type": "object"}) == "{}"
    assert server.keys == ["Bearer secret"] * 2
    assert server.body["model"] == MODEL
    assert server.body["messages"] == messages
    assert server.body["response_format"]["json_schema"]["schema"] == {"type": "object"}
    assert server.body["provider"] == {"require_parameters": True, "max_price": MAX_PRICE["haiku"]}
    assert server.body["plugins"] == [{"id": "web", "enabled": False}]
    assert not {"tools", "models", "temperature", "seed"} & server.body.keys()
    assert (provider.spent, provider.settled) == (pytest.approx(0.0004), True)


def test_sends_nothing_unless_the_caller_agrees(server):
    provider = OpenRouterProvider(MODEL, "secret", 5, server.url)
    with pytest.raises(ProviderError, match="stopped"):
        provider.chat([], {})
    assert len(server.keys) == 1  # the model list only


def test_embeds_in_batches_and_restores_the_order(server, monkeypatch):
    monkeypatch.setattr(openrouter, "EMBEDDING_BATCH", 2)
    provider = connect(server, embedding_model="maker/embed")
    assert provider.embedding == "openrouter/maker/embed"
    second, first = {"index": 1, "embedding": [0, 2]}, {"index": 0, "embedding": [1, 0]}
    server.replies = [(200, {}, {"data": [second, first]}), (200, {}, {"data": [first]})]
    assert provider.embed(["a", "b", "c"]) == [[1, 0], [0, 1], [1, 0]]
    assert (server.body["input"], server.body["input_type"]) == (["c"], "search_query")
    assert server.body["provider"]["max_price"] == {"prompt": 0.2, "request": 0}
    for items in ([first], [first, second, first]):
        server.replies = [(200, {}, {"data": items})]
        with pytest.raises(ProviderError, match="incomplete"):
            provider.embed(["a", "b"])


def test_a_long_limit_on_embeddings_does_not_block_answers(server):
    provider = connect(server, embedding_model="maker/embed")
    server.replies = [(429, {"Retry-After": "3600"}, {}), (200, {}, DONE)]
    with pytest.raises(ProviderError, match="HTTP 429"):
        provider.embed(["a"])
    assert provider.chat([], {}) == "{}"


def test_refuses_a_free_or_missing_embedding_model(server):
    with pytest.raises(ProviderError, match="leave out :free"):
        connect(server, embedding_model="maker/embed:free")
    provider = connect(server)
    assert provider.chat([], {}) == "{}" and provider.embedding is None
    with pytest.raises(ProviderError, match="EMBED_MODEL"):
        provider.embed(["a"])


@pytest.mark.parametrize(
    ("model", "message"),
    [
        ("maker/model:free", "Claude Haiku or Sonnet"),
        ("anthropic/claude-opus-5.5", "Claude Haiku or Sonnet"),
        ("anthropic/claude-fable-5.2", "Claude Haiku or Sonnet"),
        ("anthropic/claude-haiku-5.5:online", "Claude Haiku or Sonnet"),
        ("~anthropic/claude-haiku-latest", "Claude Haiku or Sonnet"),
        ("anthropic/claude-haiku-4.5", "not available"),
        ("anthropic/claude-sonnet-4.5", "structured outputs"),
    ],
)
def test_refuses_unsuitable_models(server, model, message):
    with pytest.raises(ProviderError, match=message):
        connect(server, model)


def test_never_sends_the_key_to_a_redirect_target(server):
    server.listing = (302, {"Location": server.url + "/elsewhere"}, {})
    with pytest.raises(ProviderError, match="HTTP 302"):
        connect(server)
    assert len(server.keys) == 1


@pytest.mark.parametrize(
    ("failure", "wait"),
    [
        ((429, {"Retry-After": "7"}, {"error": {"code": 429}}), 7),
        ((429, {"Retry-After": "nan"}, {}), 2),
        ((429, {"Retry-After": "Mon, 1 Jan 1900 00:00:00 -0000", "X-RateLimit-Reset": "0"}, {}), 1),
    ],
)
def test_waits_out_temporary_failures(server, failure, wait):
    provider = connect(server)
    server.replies = [failure, (200, {}, DONE)]
    assert provider.chat([], {}) == "{}"
    assert server.waits == [wait]


def test_waits_until_the_rate_limit_resets(server):
    provider = connect(server)
    reset = str(int((time.time() + 30) * 1000))
    server.replies = [(429, {"X-RateLimit-Reset": reset}, {}), (200, {}, DONE)]
    provider.chat([], {})
    assert 20 < server.waits[0] <= 30


def test_reads_a_date_as_the_end_of_the_wait(server):
    provider = connect(server)
    end = formatdate(time.time() + 60, usegmt=True)
    server.replies = [(429, {"Retry-After": end}, {}), (200, {}, DONE)]
    provider.chat([], {})
    assert 50 < server.waits[0] <= 60


def test_stops_sending_until_a_long_limit_resets(server):
    provider = connect(server)
    reset = str(int((time.time() + 3600) * 1000))
    server.replies = [(429, {"X-RateLimit-Reset": reset}, LIMIT), (200, {}, DONE)]
    with pytest.raises(LimitReached, match="HTTP 429"):
        provider.chat([], {})
    with pytest.raises(LimitReached, match="still in force") as blocked:
        provider.chat([], {})
    assert blocked.value.until == pytest.approx(int(reset) / 1000, abs=1)
    assert len(server.replies) == 1 and len(server.keys) == 2  # the listing and one attempt


@pytest.mark.parametrize(("headers", "wait"), [({"Retry-After": "60"}, 60), ({}, None)])
def test_a_lasting_short_limit_is_a_limit_too(server, headers, wait):
    provider = connect(server)
    server.replies = [(429, headers, LIMIT)] * openrouter.ATTEMPTS + [(200, {}, DONE)]
    with pytest.raises(LimitReached) as reached:
        provider.chat([], {})
    assert reached.value.until == (wait and pytest.approx(time.time() + wait, abs=5))
    assert provider.chat([], {}) == "{}"  # tried again at once


def test_a_refusal_for_lack_of_credit_costs_nothing(server):
    provider = connect(server)
    server.replies = [(402, {}, {"error": {"code": 402}})]
    with pytest.raises(NoCredit):
        provider.chat([], {})
    assert (provider.spent, provider.settled, len(server.keys)) == (0.0, True, 2)


LATE = {"error": {"code": 502, "message": "cut off"}}


@pytest.mark.parametrize(
    ("reply", "spent", "settled"),
    [
        ((200, {}, LATE | {"usage": {"cost": 0.0004}}), 0.0004, True),
        ((200, {}, LATE), 0.0, False),
        ((200, {}, {"error": {"code": 503, "message": "overloaded"}}), 0.0, False),
        ((200, {}, {"choices": [{"error": {"code": 502}, "finish_reason": "error"}]}), 0.0, False),
        ((429, {}, {"error": {"code": 429}, "usage": {"cost": 0.0004}}), 0.0004, True),
        ((429, {}, {"error": {"code": 429}, "id": "gen-1"}), 0.0, False),
        ((200, {}, {"choices": []}), 0.0, False),
    ],
)
def test_a_request_that_failed_late_is_counted_and_not_repeated(server, reply, spent, settled):
    provider = connect(server)
    server.replies = [reply]
    with pytest.raises(ProviderError):
        provider.chat([], {})
    assert (provider.spent, provider.settled) == (spent, settled)
    assert len(server.keys) == 2  # the listing and one request


def test_stops_paying_when_the_user_stops(server):
    provider = connect(server)
    answers = [True, False]  # the first request and its retry
    provider.may_pay = lambda: answers.pop(0)
    server.replies = [(429, {"Retry-After": "1"}, {})]
    with pytest.raises(ProviderError, match="stopped"):
        provider.chat([], {})
    assert len(server.keys) == 2 and provider.settled


def test_repeats_only_the_free_listing_after_a_dropped_connection(server, monkeypatch):
    opener = openrouter.urllib.request.OpenerDirector
    real, failures = opener.open, [BrokenPipeError("reset")]

    def fail_once(self, *args, **kwargs):
        if failures:
            raise failures.pop(0)
        return real(self, *args, **kwargs)

    monkeypatch.setattr(opener, "open", fail_once)
    provider = connect(server)
    assert server.waits == [2]
    for error in (BrokenPipeError("reset"), TimeoutError("slow secret")):
        failures.append(error)
        with pytest.raises(ProviderError) as raised:
            provider.chat([], {})
        assert "secret" not in str(raised.value)
    assert server.waits == [2] and len(server.keys) == 1  # no paid request was sent again


@pytest.mark.parametrize("key", ["secret\nmore", "secret\n", " secret", "sécret"])
def test_refuses_a_key_with_spaces_before_sending_it(server, key):
    with pytest.raises(ProviderError, match="the key alone") as raised:
        OpenRouterProvider(MODEL, key, 5, server.url)
    assert "secret" not in str(raised.value) and not server.keys


@pytest.mark.parametrize(
    ("reply", "message", "waits"),
    [
        ((401, {}, {"error": "bad key"}), "HTTP 401.*bad key", 0),
        ((429, {"Retry-After": "172800"}, {"error": "daily"}), "429.*daily", 0),
        # No limit lasts that long, so the header is ignored.
        (
            (429, {"X-RateLimit-Reset": "99999999999999"}, {"error": "odd"}),
            "429.*odd",
            openrouter.ATTEMPTS - 1,
        ),
        # It may have run and cost, so a paid request is not repeated after an outage.
        ((503, {}, {"error": "down"}), "HTTP 503.*down", 0),
        ((502, {}, {"error": {"code": 502}}), "HTTP 502", 0),
        ((429, {}, {"error": "busy", "usage": None}), "429.*busy", 0),  # it may have cost
        ((401, {}, {"error": "Bearer secret"}), r"Bearer \[key\]", 0),
        ((200, {}, {"choices": []}), "no completed message", 0),
        ((200, {}, {"choices": [None]}), "no completed message", 0),
        ((200, {}, {"choices": [{"message": {"content": ""}}]}), "no completed message", 0),
        (
            (200, {}, {"choices": [{"message": {"content": "{"}, "finish_reason": "error"}]}),
            "no completed message",
            0,
        ),
        ((200, {}, []), "unexpected reply", 0),
    ],
)
def test_reports_lasting_failures(server, reply, message, waits):
    provider = connect(server)
    server.replies = [reply]
    with pytest.raises(ProviderError, match=message):
        provider.chat([], {})
    assert len(server.waits) == waits


# --- The configuration


@pytest.fixture
def configured(server, monkeypatch):
    """Configure a key, and connect to the stub server."""
    for name in ("APP_MODEL", "EXTRACTION_MODEL", "EMBED_MODEL", "OPENROUTER_TIMEOUT_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "secret")
    monkeypatch.setattr(OpenRouterProvider.__init__, "__defaults__", (server.url, ""))
    return server


def test_the_app_pays_with_claude_haiku_by_default(configured):
    provider = from_env()
    assert provider.may_pay()  # the owner pays for the app with their credit
    provider.chat([], {})
    assert configured.body["model"] == MODEL == "anthropic/claude-haiku-5.5"


def test_the_configuration_can_choose_sonnet_for_questions_or_extraction(configured, monkeypatch):
    monkeypatch.setenv("EXTRACTION_MODEL", SONNET)
    for_extraction().chat([], {})
    assert configured.body["model"] == SONNET
    assert configured.body["provider"]["max_price"] == MAX_PRICE["sonnet"]
    from_env().chat([], {})  # the questions keep their own model
    assert configured.body["model"] == MODEL
    monkeypatch.delenv("EXTRACTION_MODEL")
    monkeypatch.setenv("APP_MODEL", SONNET)
    for_extraction().chat([], {})  # the extraction uses the model of the questions
    assert configured.body["model"] == SONNET


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"OPENROUTER_API_KEY": ""}, "OPENROUTER_API_KEY"),
        ({"OPENROUTER_TIMEOUT_SECONDS": "abc"}, "invalid OpenRouter setting"),
        ({"APP_MODEL": "anthropic/claude-opus-5.5"}, "Claude Haiku or Sonnet"),
        ({"EXTRACTION_MODEL": "anthropic/claude-fable-5.2"}, "Claude Haiku or Sonnet"),
        ({"EXTRACTION_MODEL": "maker/model:free"}, "Claude Haiku or Sonnet"),
    ],
)
def test_refuses_an_unusable_configuration(configured, monkeypatch, settings, message):
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ProviderError, match=message):
        for_extraction() if "EXTRACTION_MODEL" in settings else from_env()


def test_never_shows_a_malformed_key(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-secret\nrest")
    with pytest.raises(ProviderError) as caught:
        from_env()
    assert "secret" not in str(caught.value)
