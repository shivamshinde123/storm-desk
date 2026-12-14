"""Hosted model adapter, exercised against a stub server on this machine."""

import json
import threading
import time
from copy import copy
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from backend.llm import openrouter
from backend.llm.ollama import LimitReached, NoCredit, ProviderError
from backend.llm.openrouter import MAX_PRICE, PAID_MODEL, OpenRouterProvider
from backend.llm.provider import for_extraction, from_env

MODEL = "maker/model:free"
MODELS = [
    {
        "id": MODEL,
        "canonical_slug": "maker/model-20260101",
        "supported_parameters": ["structured_outputs"],
    },
    {"id": "maker/loose:free", "supported_parameters": ["response_format"]},
]
USED_UP = {
    "error": {
        "code": 429,
        "message": "Rate limit exceeded: free-models-per-day-high-balance. ",
        "metadata": {"limit_source": "openrouter_free_tier_daily"},
    }
}
DONE = {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]}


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


def connect(server, model=MODEL):
    return OpenRouterProvider(model, "secret", 5, server.url)


def test_sends_a_free_schema_constrained_request_without_tools(server):
    provider = connect(server)
    assert provider.identity.startswith("openrouter/maker/model-20260101 ")
    messages = [{"role": "user", "content": "hi"}]
    assert provider.chat(messages, {"type": "object"}) == "{}"
    assert server.keys == ["Bearer secret"] * 2
    assert server.body["model"] == MODEL
    assert server.body["messages"] == messages
    assert server.body["response_format"]["json_schema"]["schema"] == {"type": "object"}
    assert server.body["provider"]["max_price"] == {"prompt": 0, "completion": 0, "request": 0}
    assert server.body["provider"]["require_parameters"] is True
    assert server.body["plugins"] == [{"id": "web", "enabled": False}]
    assert not {"tools", "models"} & server.body.keys()


def test_embeds_in_batches_and_restores_the_order(server, monkeypatch):
    monkeypatch.setattr(openrouter, "EMBEDDING_BATCH", 2)
    provider = OpenRouterProvider(MODEL, "secret", 5, server.url, "maker/embed:free")
    assert provider.embedding == "openrouter/maker/embed:free"
    second, first = {"index": 1, "embedding": [0, 2]}, {"index": 0, "embedding": [1, 0]}
    server.replies = [(200, {}, {"data": [second, first]}), (200, {}, {"data": [first]})]
    assert provider.embed(["a", "b", "c"]) == [[1, 0], [0, 1], [1, 0]]
    assert (server.body["input"], server.body["input_type"]) == (["c"], "search_query")
    assert server.body["provider"]["max_price"] == {"prompt": 0, "request": 0}
    for items in ([first], [first, second, first]):
        server.replies = [(200, {}, {"data": items})]
        with pytest.raises(ProviderError, match="incomplete"):
            provider.embed(["a", "b"])


def test_a_long_limit_on_embeddings_does_not_block_answers(server):
    provider = OpenRouterProvider(MODEL, "secret", 5, server.url, "maker/embed:free")
    server.replies = [(429, {"Retry-After": "3600"}, {}), (200, {}, DONE)]
    with pytest.raises(ProviderError, match="HTTP 429"):
        provider.embed(["a"])
    assert provider.chat([], {}) == "{}"


def test_refuses_a_paid_or_missing_embedding_model(server):
    for name in ("maker/embed", ""):
        provider = OpenRouterProvider(MODEL, "secret", 5, server.url, name)
        assert provider.chat([], {}) == "{}" and provider.embedding is None
        with pytest.raises(ProviderError, match="EMBED_MODEL"):
            provider.embed(["a"])


@pytest.mark.parametrize(
    ("model", "message"),
    [
        ("maker/model", "not free"),
        ("openrouter/free", "not free"),
        ("maker/other:free", "not available"),
        ("maker/loose:free", "structured outputs"),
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
        ((502, {}, {"error": {"code": 502}}), 2),
        # An upstream failure can arrive as a success.
        ((200, {}, {"error": {"code": 503, "message": "overloaded"}}), 2),
        ((200, {}, {"error": {"message": "no code"}}), 2),
        ((200, {}, {"choices": [{"error": {"code": 502}, "finish_reason": "error"}]}), 2),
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


def test_stops_sending_until_the_daily_limit_resets(server):
    provider = connect(server)
    reset = str(int((time.time() + 3600) * 1000))
    server.replies = [(429, {"X-RateLimit-Reset": reset}, USED_UP), (200, {}, DONE)]
    with pytest.raises(ProviderError, match="HTTP 429"):
        provider.chat([], {})
    with pytest.raises(LimitReached, match="still in force") as blocked:
        provider.chat([], {})
    assert blocked.value.until == pytest.approx(int(reset) / 1000, abs=1)
    assert len(server.replies) == 1 and len(server.keys) == 2  # the listing and one attempt


@pytest.mark.parametrize(("headers", "wait"), [({"Retry-After": "60"}, 60), ({}, None)])
def test_a_lasting_short_limit_is_a_limit_too(server, headers, wait):
    provider = connect(server)
    server.replies = [(429, headers, USED_UP)] * openrouter.ATTEMPTS + [(200, {}, DONE)]
    with pytest.raises(LimitReached) as reached:
        provider.chat([], {})
    assert reached.value.until == (wait and pytest.approx(time.time() + wait, abs=5))
    assert provider.chat([], {}) == "{}"  # tried again at once


def test_pays_claude_haiku_only_at_the_free_limit(server):
    provider = connect(server)
    paid = copy(provider)
    paid.may_pay = lambda: True
    paid.chat([], {})
    assert (server.body["model"], paid.spent) == (MODEL, 0.0)  # free requests come first
    reset = {"X-RateLimit-Reset": str(int((time.time() + 3600) * 1000))}
    done = DONE | {"usage": {"cost": 0.0004}}
    server.replies = [(429, reset, USED_UP), (200, {}, done), (200, {}, done)]
    paid.chat([], {})
    assert server.body["model"] == PAID_MODEL == "anthropic/claude-haiku-5.5"
    assert server.body["provider"] == {"require_parameters": True, "max_price": MAX_PRICE["haiku"]}
    assert not {"temperature", "seed"} & server.body.keys()
    assert server.body["plugins"] == [{"id": "web", "enabled": False}]
    paid.chat([], {})  # the free model is not asked again
    assert paid.spent == pytest.approx(0.0008)
    with pytest.raises(LimitReached):  # the other questions still may not pay
        provider.chat([], {})
    assert (len(server.keys), provider.spent) == (5, 0.0)


@pytest.mark.parametrize(
    ("status", "headers", "kind"),
    [(402, {}, NoCredit), (429, {"Retry-After": "3600"}, ProviderError)],
)
def test_a_refused_payment_is_not_a_free_limit(server, status, headers, kind):
    provider = connect(server)
    provider.may_pay = lambda: True
    server.replies = [(429, {"Retry-After": "3600"}, USED_UP), (status, headers, {})]
    with pytest.raises(ProviderError) as refused:
        provider.chat([], {})
    assert type(refused.value) is kind
    assert (provider.spent, provider.settled) == (0.0, True)


LATE = {"error": {"code": 502, "message": "cut off"}}


@pytest.mark.parametrize(
    ("reply", "spent", "settled"),
    [
        ((200, {}, LATE | {"usage": {"cost": 0.0004}}), 0.0004, True),
        ((200, {}, LATE), 0.0, False),
        ((503, {}, {}), 0.0, False),
        ((429, {}, {"error": {"code": 429}, "usage": {"cost": 0.0004}}), 0.0004, True),
        ((429, {}, {"error": {"code": 429}, "id": "gen-1"}), 0.0, False),
        ((200, {}, {"choices": []}), 0.0, False),
    ],
)
def test_a_failed_paid_request_is_counted_and_not_repeated(server, reply, spent, settled):
    provider = connect(server)
    provider.may_pay = lambda: True
    server.replies = [(429, {"Retry-After": "3600"}, USED_UP), reply]
    with pytest.raises(ProviderError):
        provider.chat([], {})
    assert (provider.spent, provider.settled) == (spent, settled)
    assert len(server.keys) == 3  # the listing, the free request and one paid request


@pytest.mark.parametrize(
    "busy",
    [
        (429, {"Retry-After": "3600"}, {"error": {"message": "Provider returned error"}}),
        (429, {}, USED_UP | {"id": "gen-1"}),  # accepted, and failed later
        (200, {}, {"error": {"code": 429, "message": "late"}}),
    ],
)
def test_only_a_used_up_free_limit_leads_to_payment(server, busy):
    provider = connect(server)
    provider.may_pay = lambda: True
    server.replies = [busy]
    with pytest.raises(ProviderError) as failed:
        provider.chat([], {})
    assert type(failed.value) is ProviderError
    assert server.body["model"] == MODEL
    server.replies = [(200, {}, DONE)]
    assert provider.chat([], {}) == "{}"  # nothing was remembered


def test_stops_paying_when_the_user_stops(server):
    provider = connect(server)
    answers = [True, True, False]  # before the fallback, the first paid request and its retry
    provider.may_pay = lambda: answers.pop(0)
    server.replies = [(429, {"Retry-After": "3600"}, USED_UP), (429, {"Retry-After": "1"}, {})]
    with pytest.raises(ProviderError, match="stopped"):
        provider.chat([], {})
    assert len(server.keys) == 3 and provider.settled


@pytest.mark.parametrize(
    "name",
    [
        "anthropic/claude-opus-5.5", "anthropic/claude-fable-5.2", "maker/model",
        "anthropic/claude-haiku-5.5:online", "~anthropic/claude-haiku-latest",
    ],
)  # fmt: skip
def test_refuses_any_other_paid_model(server, name):
    with pytest.raises(ProviderError, match="Claude Haiku or Sonnet"):
        OpenRouterProvider(MODEL, "secret", 5, server.url, paid_model=name)


def test_the_configuration_can_choose_sonnet_or_never_pay(server, monkeypatch):
    monkeypatch.setattr(openrouter.OpenRouterProvider.__init__, "__defaults__", (
        server.url, "", PAID_MODEL,
    ))  # fmt: skip
    monkeypatch.setenv("APP_MODEL", MODEL)
    monkeypatch.setenv("EMBED_MODEL", "maker/embed:free")
    monkeypatch.setenv("OPENROUTER_API_KEY", "secret")
    monkeypatch.setenv("PAID_MODEL", "anthropic/claude-sonnet-5.5")
    limit = (429, {"Retry-After": "3600"}, USED_UP)
    provider = OpenRouterProvider.from_env()
    provider.may_pay = lambda: True
    server.replies = [limit, (200, {}, DONE)]
    provider.chat([], {})
    assert server.body["model"] == "anthropic/claude-sonnet-5.5"
    assert server.body["provider"]["max_price"] == MAX_PRICE["sonnet"]
    monkeypatch.setenv("PAID_MODEL", "none")
    provider = OpenRouterProvider.from_env()
    provider.may_pay = lambda: True
    server.replies = [limit]
    for send in (lambda: provider.chat([], {}), lambda: provider.embed(["a"])):
        with pytest.raises(LimitReached):
            send()


def test_a_paid_search_caps_the_fees(server):
    provider = OpenRouterProvider(MODEL, "secret", 5, server.url, "maker/embed:free")
    provider.may_pay = lambda: True
    reply = {"data": [{"index": 0, "embedding": [1, 0]}], "usage": {"cost": 0.0001}}
    server.replies = [(429, {"Retry-After": "3600"}, USED_UP), (200, {}, reply)]
    provider.embed(["a"])
    assert (server.body["model"], provider.spent) == ("maker/embed", 0.0001)
    assert server.body["input_type"] == "search_query"  # like the free one, or nothing matches
    assert server.body["provider"]["max_price"] == {"prompt": 0.2, "request": 0}


def test_retries_a_dropped_connection_but_not_a_timeout(server, monkeypatch):
    provider = connect(server)
    failures = [BrokenPipeError("reset"), TimeoutError("slow")]

    def fail(*args, **kwargs):
        raise failures.pop(0)

    monkeypatch.setattr(provider._opener, "open", fail)
    with pytest.raises(ProviderError, match="slow"):
        provider.chat([], {})
    assert server.waits == [2]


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
        ((503, {}, {"error": "down"}), "HTTP 503.*down", openrouter.ATTEMPTS - 1),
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


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({}, "installed local Ollama model"),  # nothing leaves the machine by default
        ({"LLM_PROVIDER": "OpenRouter", "APP_MODEL": MODEL}, "OPENROUTER_API_KEY"),
        ({"LLM_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "x"}, "APP_MODEL"),
        ({"LLM_PROVIDER": "other"}, "must be ollama or openrouter"),
        (
            {
                "LLM_PROVIDER": "openrouter",
                "APP_MODEL": MODEL,
                "OPENROUTER_API_KEY": "x",
                "OPENROUTER_TIMEOUT_SECONDS": "abc",
            },
            "invalid openrouter setting",
        ),
    ],
)
def test_chooses_the_configured_provider(monkeypatch, settings, message):
    for name in ("LLM_PROVIDER", "APP_MODEL", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ProviderError, match=message):
        from_env()


def test_never_shows_a_malformed_key(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("APP_MODEL", MODEL)
    monkeypatch.setenv("EMBED_MODEL", "maker/embed:free")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-secret\nrest")
    with pytest.raises(ProviderError) as caught:
        from_env()
    assert "secret" not in str(caught.value)


# --- The extraction model


CLAUDE = {"id": PAID_MODEL, "supported_parameters": ["structured_outputs"]}


@pytest.fixture
def extraction(server, monkeypatch):
    """Configure a paid extraction model, and connect to the stub server."""
    server.listing = (200, {}, {"data": [*MODELS, CLAUDE]})
    for name, value in {
        "LLM_PROVIDER": "openrouter",
        "OPENROUTER_API_KEY": "secret",
        "APP_MODEL": MODEL,
        "EXTRACTION_MODEL": PAID_MODEL,
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(OpenRouterProvider.__init__, "__defaults__", (server.url, "", PAID_MODEL))
    return server


def test_a_paid_extraction_uses_the_paid_model_at_once(extraction):
    extraction.replies = [(200, {}, DONE | {"usage": {"cost": 0.3}})]
    provider = for_extraction()
    assert provider.chat([], {}) == "{}"
    assert extraction.body["model"] == PAID_MODEL
    assert extraction.body["provider"]["max_price"] == MAX_PRICE["haiku"]
    assert not {"temperature", "seed"} & extraction.body.keys()
    assert provider.spent == pytest.approx(0.3)


def test_a_paid_extraction_does_not_pay_for_embeddings(extraction, monkeypatch):
    monkeypatch.setenv("EMBED_MODEL", "maker/embed:free")
    provider = for_extraction()
    extraction.replies = [(429, {"Retry-After": "3600"}, USED_UP)]
    with pytest.raises(LimitReached):
        provider.embed(["a"])
    assert extraction.body["model"] == "maker/embed:free"
    assert extraction.body["provider"]["max_price"]["prompt"] == 0
    extraction.replies = [(200, {}, DONE)]
    assert provider.chat([], {}) == "{}"  # the extraction still pays
    assert extraction.body["model"] == PAID_MODEL


def test_a_free_extraction_model_never_pays(extraction, monkeypatch):
    monkeypatch.setenv("EXTRACTION_MODEL", MODEL)
    provider = for_extraction()
    extraction.replies = [(429, {"Retry-After": "3600"}, USED_UP)]
    with pytest.raises(LimitReached, match="free-models"):
        provider.chat([], {})
    assert provider.spent == 0
    monkeypatch.delenv("EXTRACTION_MODEL")
    assert type(for_extraction()) is OpenRouterProvider  # like the questions, which never pay here


@pytest.mark.parametrize(
    "model", ["anthropic/claude-opus-5.5", "anthropic/claude-fable-5.2", "maker/model"]
)
def test_refuses_other_paid_extraction_models(extraction, monkeypatch, model):
    monkeypatch.setenv("EXTRACTION_MODEL", model)
    with pytest.raises(ProviderError, match="Claude Haiku or Sonnet"):
        for_extraction()


def test_an_extraction_model_needs_openrouter(extraction, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    with pytest.raises(ProviderError, match="LLM_PROVIDER=openrouter"):
        for_extraction()
