"""The HTTP API, over the synthetic reports and scripted model of the question tests."""

import datetime as dt
import re
import threading
import time
from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient
from test_ask import FIRST, PLAN, Script, claims, prepared, where  # noqa: F401

from backend import main
from backend.llm.openrouter import LimitReached, NoCredit, NotSent, ProviderError
from backend.store import ArtifactError

COUNT = PLAN | {"operation": "count_reports", "filters": [where("state", "eq", "Kansas")]}


@pytest.fixture
def api(prepared, monkeypatch):  # noqa: F811
    """A client. `api.model(...)` scripts the replies, and without it there is no model."""

    def offline():
        raise ProviderError("no server at C:/private")

    monkeypatch.setattr(main.store, "open_prepared", lambda: nullcontext(prepared))
    monkeypatch.setattr(main, "from_env", offline)
    monkeypatch.setattr(main, "inference", main.Inference())
    client = TestClient(main.app, raise_server_exceptions=False)
    client.model = lambda *replies: monkeypatch.setattr(main, "from_env", lambda: Script(*replies))
    return client


def stale():
    raise ArtifactError("C:/private/data does not match")


def post(api, question="How many reports are from Kansas?"):
    return api.post("/ask", json={"question": question})


def settle():
    """Wait for the background check of the provider."""
    for thread in threading.enumerate():
        if thread is not threading.current_thread() and thread.daemon:
            thread.join(0.5)


def assert_failure(response, status, code):
    assert response.status_code == status
    body = response.json()
    assert body["error"]["code"] == code
    assert len(body["trace_id"]) == 32
    assert "private" not in response.text
    return body["error"]["message"]


def test_answers_with_typed_results_and_map_points(api):
    api.model(COUNT)
    response = post(api, "  How many reports are from Kansas? ")
    assert response.status_code == 200
    body = response.json()
    assert (body["status"], body["route"], body["match_scope"]) == (
        "answerable", "analytical", "exact",
    )
    assert body["computed"]["value"] == 2
    assert body["matching_report_ids"] == body["contributing_report_ids"] == ["T-1", "T-2"]
    assert body["map_points"] == [{"report_id": "T-1", "lat": 39.0, "lon": -97.0}]
    assert body["sources"][0] == {
        "report_id": "T-1", "field_or_claim": "state", "quote": None, "evidence_kind": "metadata",
    }
    assert len(body["trace_id"]) == 32


def test_measurements_are_json_numbers(api):
    api.model(PLAN | {"operation": "sum", "metric": "property_damage_usd"})
    assert post(api, "What is the total damage?").json()["computed"]["value"] == 350000.5


def test_answers_a_question_that_needs_a_calculation_and_a_description(api):
    plan = PLAN | {
        "route": "hybrid", "operation": "maximum", "metric": "wind_speed_mph",
        "retrieval_query": "damage", "filters": [where("state", "eq", "Kansas")],
    }
    api.model(plan, claims(("T-1", FIRST)))
    body = post(api, "What was the highest wind in Kansas, and what was damaged?").json()
    assert (body["status"], body["route"], body["computed"]["value"]) == (
        "answerable", "hybrid", 69.0,
    )
    assert FIRST in body["answer"]


def test_answers_a_follow_up_from_the_earlier_turns(api):
    api.model(COUNT, {"question": "How many reports are from Texas?", "clarification": None},
              COUNT | {"filters": [where("state", "eq", "Texas")]})
    first = post(api).json()
    turn = {"question": first["question"], "answer": first["answer"]}  # as the API returned them
    body = api.post("/ask", json={"question": "And Texas?", "history": [turn]}).json()
    assert body["question"] == "How many reports are from Texas?"
    assert body["matching_report_ids"] == ["T-3", "T-4"]


@pytest.mark.parametrize("history", [[{"question": "x"}], [{"question": "x", "answer": "y"}] * 6])
def test_refuses_an_invalid_history(api, history):
    response = api.post("/ask", json={"question": "And Texas?", "history": history})
    assert_failure(response, 422, "invalid_request")


@pytest.mark.parametrize(
    ("plan", "status"),
    [
        ({"route": "unsupported", "unsupported_reason": "not_in_reports"}, "unanswerable"),
        ({"route": "clarification", "clarification": "Which measure?"}, "needs_clarification"),
    ],
)
def test_an_abstention_is_a_completed_answer(api, plan, status):
    api.model(PLAN | plan)
    response = post(api, "How bad was it?")
    assert (response.status_code, response.json()["status"]) == (200, status)


@pytest.mark.parametrize(
    "body",
    [{}, {"question": " \n"}, {"question": "x" * 1001}, {"question": 5}, {"question": "x", "n": 1}],
)
def test_refuses_an_invalid_question_before_using_the_model(api, body):
    assert "body." in assert_failure(api.post("/ask", json=body), 422, "invalid_request")
    assert main.inference.status == "unknown"


@pytest.mark.parametrize("content", [b"{", b'{"question": "\xff"}'])
def test_refuses_invalid_json(api, content):
    response = api.post("/ask", content=content, headers={"Content-Type": "application/json"})
    assert_failure(response, 422, "invalid_request")


def test_a_processing_failure_is_not_an_abstention(api):
    assert_failure(post(api), 503, "inference_unavailable")  # no model at all
    api.model(ProviderError("private reply"), "no plan", "no plan", COUNT)  # and then one
    assert_failure(post(api), 503, "inference_unavailable")
    assert main.inference.status == "unavailable"
    assert_failure(post(api), 500, "question_not_understood")
    assert post(api).status_code == 200
    assert main.inference.status == "available"


@pytest.mark.parametrize(
    ("second", "when"),
    [
        (0, r"after 07:00 PM \(.+\) on December 13\."),
        (59, "after 07:01 PM"),  # never too early
        (None, "in a few minutes"),
    ],
)
def test_says_when_a_used_up_limit_ends(api, second, when):
    end = second is not None and dt.datetime(2026, 12, 13, 19, 0, second).timestamp()  # local
    api.model(LimitReached("private", end or None))
    assert re.search(when, assert_failure(post(api), 503, "inference_limit_reached"))


def test_a_limit_during_setup_is_remembered(api, monkeypatch):
    calls = []

    def limited():
        calls.append(1)
        raise LimitReached("private", time.time() + 3600)

    monkeypatch.setattr(main, "from_env", limited)
    for _ in range(2):
        assert "after" in assert_failure(post(api), 503, "inference_limit_reached")
    assert len(calls) == 1


class Paying(Script):
    may_pay = staticmethod(lambda: False)

    def chat(self, messages, schema):
        if not self.may_pay():
            raise LimitReached("private", 0)
        self.spent += 0.0005
        return super().chat(messages, schema)


def test_pays_by_itself_and_tells_only_the_log(api, monkeypatch, caplog):
    script = Paying(COUNT, COUNT, "no plan", "no plan")
    monkeypatch.setattr(main, "from_env", lambda: script)
    for _ in range(2):  # the cost is that of one question
        caplog.clear()
        response = post(api)
        assert response.json()["computed"]["value"] == 2
        assert "credit" not in response.text and "paid" not in response.text
        assert "paid $0.00050" in caplog.text
    assert_failure(post(api), 500, "question_not_understood")
    assert "paid $0.00100" in caplog.text


def test_does_not_pay_for_a_question_that_was_stopped(api, monkeypatch, caplog):
    async def gone(request):
        return True

    monkeypatch.setattr(main, "from_env", lambda: Paying(COUNT))
    monkeypatch.setattr(main.Request, "is_disconnected", gone)
    assert_failure(post(api), 503, "inference_limit_reached")
    assert "paid" not in caplog.text


def test_an_empty_account_is_named_only_in_the_log(api, caplog):
    plan = PLAN | {
        "route": "hybrid", "operation": "maximum", "metric": "wind_speed_mph",
        "retrieval_query": "damage",
    }
    api.model(plan, NoCredit("private"), NoCredit("private"))
    response = post(api, "What was the highest wind, and what was damaged?")
    assert any("description step failed" in text for text in response.json()["limitations"])
    assert "credit" not in response.text and "private" in caplog.text
    assert "credit" not in assert_failure(post(api), 503, "inference_unavailable")


def test_status_follows_the_last_model_call_not_the_answer(api):
    plan = PLAN | {
        "route": "hybrid", "operation": "maximum", "metric": "wind_speed_mph",
        "retrieval_query": "damage",
    }
    api.model(plan, ProviderError("private"), "no plan", "no plan")
    assert post(api, "What was the highest wind, and what was damaged?").status_code == 200
    assert main.inference.status == "unavailable"
    assert_failure(post(api), 500, "question_not_understood")  # the model did respond
    assert main.inference.status == "available"
    api.model(NotSent("the page closed"))  # never sent, so the status stays
    post(api)
    assert main.inference.status == "available"


def test_one_background_check_at_a_time(api, monkeypatch):
    release, tries = threading.Event(), []

    def slow():
        tries.append(1)
        release.wait(5)
        raise ProviderError("private")

    monkeypatch.setattr(main, "from_env", slow)
    for _ in range(4):
        assert api.get("/health").json()["inference_status"] == "unknown"
    release.set()
    settle()
    assert len(tries) == 1


def test_a_wrong_method_names_the_allowed_one(api):
    response = api.post("/dataset")
    assert_failure(response, 405, "method_not_allowed")
    assert response.headers["allow"] == "GET"


@pytest.mark.parametrize("second", [("T-1", "Nothing like this."), None])
def test_unverified_evidence_is_not_shown(api, second):
    wrong = claims(("T-1", "Nothing like this."))
    repaired = claims(second) if second else claims()  # an emptied list is no answer either
    api.model(PLAN | {"route": "retrieval", "retrieval_query": "homes"}, wrong, repaired)
    assert_failure(post(api, "What happened to homes?"), 500, "evidence_not_verified")


def test_hides_the_details_of_an_unexpected_error(api, monkeypatch):
    def broken(*args):
        raise RuntimeError("private")

    api.model(COUNT)
    monkeypatch.setattr(main, "ask", broken)
    assert_failure(post(api), 500, "internal_error")


def test_returns_a_report_with_values_quotes_and_unresolved_fields(api):
    body = api.get("/reports/T-3").json()
    assert body["original_text"].startswith("Golf ball size hail broke windows.")
    assert (body["state"], body["date"], body["time"]) == ("Texas", "2025-03-01", "03:04:00")
    assert body["hail_size_in"] == {"value": 1.75, "quote": "Golf ball size hail"}
    assert body["property_damage_usd"]["value"] == 250000.5
    assert body["injuries"] == {"value": None, "quote": None}
    assert (body["field_status"]["injuries"], body["field_status"]["damaged"]) == (
        "not_stated", "failed",
    )
    assert api.get("/reports/T-1").json()["damaged"] == [
        {"value": "homes", "quote": "destroyed two homes"},
        {"value": "farm buildings", "quote": "a barn"},
    ]
    assert api.get("/reports/T-5").json()["no_damage_quote"] == "No damage was reported"
    assert_failure(api.get("/reports/T-9"), 404, "not_found")


def test_lists_every_report_for_the_table(api):
    rows = {row["id"]: row for row in api.get("/reports").json()}
    assert list(rows) == ["T-1", "T-2", "T-3", "T-4", "T-5"]
    assert rows["T-1"] == {
        "id": "T-1", "state": "Kansas", "county": "Clay", "date": "2025-03-31",
        "time": "03:04:00", "lat": 39.0, "lon": -97.0,
        "event_type": "Tornado", "tornado_rating": None,
        "wind_speed_mph": 69.0, "hail_size_in": None, "property_damage_usd": None,
        "injuries": None, "deaths": 0, "damaged": ["homes", "farm buildings"],
        "summary": "A storm was reported.", "unsettled": [],
    }
    assert (rows["T-3"]["lat"], rows["T-3"]["lon"]) == (None, None)  # latitude 95
    assert rows["T-4"]["unsettled"] == ["injuries"]
    assert rows["T-5"]["unsettled"] == ["event_type"]
    assert (rows["T-4"]["damaged"], rows["T-5"]["damaged"]) == (None, [])  # silent, and denied


def test_summarizes_the_dataset(api):
    assert api.get("/dataset").json() == {
        "report_count": 5,
        "first_date": "2025-03-01",
        "last_date": "2025-05-02",
        "with_coordinates": 3,  # T-2 has none and T-3 has latitude 95
        "without_coordinates": 2,
        "extraction_status": {"validated": 5},
    }


def test_health_reports_data_and_model_separately(api, monkeypatch):
    first = api.get("/health")
    assert (first.status_code, first.json()["data_status"]) == (200, "ready")
    settle()
    assert api.get("/health").json()["inference_status"] == "unavailable"
    assert api.get("/reports/T-1").status_code == 200  # reading needs no model
    settle()
    api.model(COUNT)
    api.get("/health")
    settle()
    assert api.get("/health").json() == {"data_status": "ready", "inference_status": "available"}

    monkeypatch.setattr(main.store, "open_prepared", stale)
    broken = api.get("/health")
    assert (broken.status_code, broken.json()["data_status"]) == (503, "not_ready")


def test_unusable_data_stops_every_other_endpoint(api, monkeypatch):
    api.model(COUNT)
    monkeypatch.setattr(main.store, "open_prepared", stale)
    for response in (post(api), api.get("/dataset"), api.get("/reports"), api.get("/reports/T-1")):
        assert_failure(response, 503, "data_not_ready")
