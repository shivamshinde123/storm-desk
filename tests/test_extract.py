"""Extraction runner with a scripted provider. All reports are synthetic."""

import dataclasses
import datetime as dt
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.ingestion import extract
from backend.ingestion.extract import extract_report, run_reports
from backend.llm.openrouter import ProviderError
from backend.schemas.extraction import Identity, RawExtraction
from backend.schemas.storm import SourceReport

TEXT = (
    "An EF-1 tornado with estimated winds of 80 to 90 knots hit a barn.\n"
    "No injuries were reported. Hail ranged from quarter to DVD-size. The path was 2 miles long."
)
REPORT = SourceReport(
    id="T-1",
    state="Testland",
    county="Example",
    date=dt.date(2025, 1, 2),
    time=dt.time(3, 4),
    lat=None,
    lon=None,
    text=TEXT,
)


def reply(**changes):
    return json.dumps(
        {
            "id": "T-1",
            "event_quote": "An EF-1 tornado",
            "event_type": "Tornado",
            "wind": [
                {
                    "quote": "estimated winds of 80 to 90 knots",
                    "raw_value": "80",
                    "raw_high": "90",
                    "raw_unit": "knots",
                    "qualifier": "estimated",
                    "context": "observed",
                }
            ],
            "hail": [
                {
                    "quote": "Hail ranged from quarter to DVD-size",
                    "raw_value": "quarter",
                    "raw_high": "DVD",
                    "raw_unit": None,
                    "qualifier": None,
                    "context": "observed",
                }
            ],
            "deaths": [],
            "injuries": [
                {"quote": "No injuries were reported", "raw_value": "No", "qualifier": None}
            ],
            "property_damage": [],
            "tornado_rating": [{"quote": "An EF-1 tornado", "raw_value": "EF-1"}],
            "damaged": [{"quote": "hit a barn", "category": "farm buildings"}],
            "no_damage_quote": None,
            "remaining_spans": ["The path was 2 miles long."],
            "summary": "An EF-1 tornado hit a barn.",
        }
        | changes
    )


BAD_QUOTE = reply(event_quote="an EF1 tornado")


def is_second_reading(messages):
    return messages[-1]["content"].startswith("The record so far:")


class FakeProvider:
    """Return scripted replies in order. Raise a scripted exception.

    A second reading changes nothing and is not in `calls`, unless `second` holds its reply.
    """

    identity = "fake/model@1"

    def __init__(self, *replies, second=None):
        self.replies, self.second = list(replies), second
        self.calls, self.schemas = [], []

    def chat(self, messages, schema):
        if is_second_reading(messages):
            self.request = messages[-1]["content"]
            return self.second or self.request.splitlines()[1]
        self.calls.append(messages)
        self.schemas.append(schema)
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def saved(tmp_path):
    [path] = tmp_path.glob("*.json")
    return path


def test_builds_a_scored_record_and_keeps_unresolved_wording(tmp_path):
    provider = FakeProvider(reply())
    result = extract_report(REPORT, provider, tmp_path)
    assert json.loads(result.record.model_dump_json()) == {
        "id": "T-1",
        "event_type": {"value": "Tornado", "quote": "An EF-1 tornado"},
        "deaths": {"value": None, "quote": None},
        "injuries": {"value": 0, "quote": "No injuries were reported"},
        "property_damage_usd": {"value": None, "quote": None},
        "hail_size_in": {"value": None, "quote": None},
        "wind_speed_mph": {"value": 103.5, "quote": "estimated winds of 80 to 90 knots"},
        "tornado_rating": {"value": "EF1", "quote": "An EF-1 tornado"},
        "damaged": [{"value": "farm buildings", "quote": "hit a barn"}],
        "summary": "An EF-1 tornado hit a barn.",
    }
    assert result.status == "partial"  # the hail maximum is unsupported
    assert result.attempts == 2  # with the second reading
    assert {n: f.status for n, f in result.fields.items() if f.status != "known"} == {
        "deaths": "not_stated",
        "property_damage_usd": "not_stated",
        "hail_size_in": "unsupported_normalization",
    }
    assert result.remaining_information == (
        "The path was 2 miles long.\nHail ranged from quarter to DVD-size"
    )


def test_sends_one_report_and_only_source_text(tmp_path):
    provider = FakeProvider(reply())
    extract_report(REPORT, provider, tmp_path)
    [[system, user]] = provider.calls
    assert system == {"role": "system", "content": extract.PROMPT}
    assert user["content"] == f'<report id="T-1">\n{TEXT}\n</report>'


def test_a_correction_covers_only_the_open_fields(tmp_path):
    fixed = json.dumps(
        {
            "id": "T-1",
            "event_quote": "An EF-1 tornado",
            "event_type": "Tornado",
            "injuries": [],  # already settled, so this is ignored
        }
    )
    provider = FakeProvider(BAD_QUOTE, fixed)
    result = extract_report(REPORT, provider, tmp_path)
    assert (result.attempts, result.errors) == (3, [])
    assert result.record.event_type.value == "Tornado"
    assert result.record.injuries.value == 0
    _, _, earlier, request = provider.calls[1]
    assert json.loads(earlier["content"]) == json.loads(BAD_QUOTE)
    assert (
        "event_type: event_quote 'an EF1 tornado': the quote is not an exact" in request["content"]
    )
    assert provider.schemas[0] == extract.SCHEMA
    assert list(provider.schemas[1]["properties"]) == ["id", "event_quote", "event_type"]
    assert provider.schemas[1]["required"] == ["id", "event_quote", "event_type"]


def test_an_unusable_first_reply_is_requested_again_in_full(tmp_path):
    provider = FakeProvider(reply(id="T-2"), reply())
    result = extract_report(REPORT, provider, tmp_path)
    assert (result.attempts, result.record.id) == (3, "T-1")
    assert provider.schemas[1] == extract.SCHEMA


def test_stops_after_a_few_corrections_and_nulls_only_the_unresolved_field(tmp_path):
    provider = FakeProvider(*[BAD_QUOTE] * 4, reply())
    result = extract_report(REPORT, provider, tmp_path)
    assert (len(provider.calls), result.attempts) == (4, 5)  # one corrects the second reading
    assert result.status == "partial"
    assert result.fields["event_type"].status == "failed"
    assert result.record.event_type.value is None
    assert result.record.wind_speed_mph.value == 103.5
    assert "event_type" in result.errors[0]


def test_keeps_the_best_reply_when_a_correction_is_worse(tmp_path):
    provider = FakeProvider(BAD_QUOTE, "{", reply(id="T-2"), "{")
    result = extract_report(REPORT, provider, tmp_path)
    assert result.attempts == 5
    assert result.record.injuries.value == 0


@pytest.mark.parametrize(
    "bad",
    [
        "not json",
        "{}",
        reply(id="T-2"),
        reply(extra=1),
        reply(event_type="Hurricane"),
        reply(damaged=[{"quote": "hit a barn", "category": "barns"}]),
    ],
)
def test_unusable_replies_fail_without_a_record(tmp_path, bad):
    result = extract_report(REPORT, FakeProvider(bad, bad, bad), tmp_path)
    assert (result.status, result.record, result.fields) == ("failed", None, {})
    assert result.errors


def test_drops_an_invented_residual_span(tmp_path):
    result = extract_report(
        REPORT, FakeProvider(reply(remaining_spans=["Roads closed."])), tmp_path
    )
    assert "Roads closed." not in result.remaining_information
    assert result.fields["remaining_information"].status == "failed"


def test_flags_a_judgement_that_wording_does_not_confirm(tmp_path):
    changes = {"hail": [], "event_type": "Flood"}
    report = dataclasses.replace(
        REPORT, text=TEXT.replace("Hail ranged from quarter to DVD-size.", "")
    )
    result = extract_report(report, FakeProvider(reply(**changes)), tmp_path)
    assert result.status == "review_required"
    assert result.record.event_type.value == "Flood"


# --- The second reading


def test_a_second_reading_adds_what_the_first_one_missed(tmp_path):
    provider = FakeProvider(reply(damaged=[]), second=reply())
    result = extract_report(REPORT, provider, tmp_path)
    assert [item.value for item in result.record.damaged] == ["farm buildings"]
    assert "- damaged has no farm buildings, but the narrative has: barn\n" in provider.request


def test_word_checks_ask_but_never_fill_in_a_value(tmp_path):
    provider = FakeProvider(reply(damaged=[]))
    assert extract_report(REPORT, provider, tmp_path).record.damaged == []
    assert "farm buildings, but the narrative has: barn" in provider.request
    empty = RawExtraction.model_validate_json(reply(damaged=[], injuries=[], wind=[]))
    assert extract.normalize.doubts(TEXT, empty) == [
        "damaged has no farm buildings, but the narrative has: barn",
        "wind is empty, but the narrative has: knots",
        "injuries is empty, but the narrative has: injuries",
    ]
    flood = RawExtraction.model_validate_json(reply(event_type="Flood"))
    assert extract.normalize.doubts(TEXT, flood) == [
        "event_type is Flood, but event_quote has no words for that"
    ]


def test_a_second_reading_cannot_drop_damage_that_a_quote_shows(tmp_path):
    report = dataclasses.replace(REPORT, text=TEXT + " It destroyed a shed. A car was seen.")
    shed = {"quote": "It destroyed a shed", "category": "farm buildings"}
    car = {"quote": "A car was seen", "category": "vehicles"}
    provider = FakeProvider(reply(damaged=[shed, car]), second=reply(damaged=[]))
    result = extract_report(report, provider, tmp_path)
    assert [item.value for item in result.record.damaged] == ["farm buildings"]
    both = dataclasses.replace(REPORT, text=TEXT + " It destroyed a barn and damaged two trucks.")
    barn = {"quote": "It destroyed a barn and damaged two trucks", "category": "farm buildings"}
    trucks = {"quote": "damaged two trucks", "category": "vehicles"}
    provider = FakeProvider(reply(damaged=[barn]), second=reply(damaged=[trucks]))
    result = extract_report(both, provider, tmp_path / "both")
    assert {item.value for item in result.record.damaged} == {"farm buildings", "vehicles"}
    moved = reply(damaged=[shed | {"category": "other"}])
    provider = FakeProvider(reply(damaged=[shed]), second=moved)
    result = extract_report(report, provider, tmp_path / "moved")
    assert [item.value for item in result.record.damaged] == ["other"]


@pytest.mark.parametrize("second", ["{", BAD_QUOTE, reply(id="T-2"), reply(summary="")])
def test_a_worse_second_reading_is_not_used(tmp_path, second):
    provider = FakeProvider(reply(), "{", second=second)
    result = extract_report(REPORT, provider, tmp_path)
    assert result.record == extract_report(REPORT, FakeProvider(reply()), tmp_path / "x").record


def test_a_stored_reply_answers_only_its_own_request(tmp_path, monkeypatch):
    extract_report(REPORT, FakeProvider(reply()), tmp_path)
    monkeypatch.setattr(extract.normalize, "doubts", lambda *_: ["another hint"])
    provider = FakeProvider(second=reply(damaged=[]))
    assert extract_report(REPORT, provider, tmp_path).record.damaged == []
    assert provider.calls == []  # the first reading was kept


def test_a_skipped_correction_does_not_ask_for_the_second_reading_again(tmp_path, monkeypatch):
    extract_report(REPORT, FakeProvider(BAD_QUOTE, reply()), tmp_path)
    path = saved(tmp_path)
    content = json.loads(path.read_text("utf-8"))
    content["replies"].insert(1, ["an earlier correction", "{}"])
    path.write_text(json.dumps(content), "utf-8")
    monkeypatch.setattr(FakeProvider, "chat", None)
    assert extract_report(REPORT, FakeProvider(), tmp_path).attempts == 3
    assert len(json.loads(path.read_text("utf-8"))["replies"]) == 3


# --- Checkpoints


def test_reuses_a_finished_checkpoint_without_inference(tmp_path):
    first = extract_report(REPORT, FakeProvider(BAD_QUOTE, reply()), tmp_path)
    idle = FakeProvider()
    assert extract_report(REPORT, idle, tmp_path) == first
    assert idle.calls == []


def test_resumes_an_interrupted_repair(tmp_path):
    with pytest.raises(ProviderError):
        extract_report(REPORT, FakeProvider(BAD_QUOTE, ProviderError("stopped")), tmp_path)
    assert json.loads(saved(tmp_path).read_text("utf-8"))["result"] is None
    provider = FakeProvider(reply())
    result = extract_report(REPORT, provider, tmp_path)
    assert (len(provider.calls), result.attempts) == (1, 3)


@pytest.mark.parametrize("change", ["text", "model", "prompt", "schema"])
def test_ignores_a_checkpoint_from_other_inputs(tmp_path, monkeypatch, change):
    extract_report(REPORT, FakeProvider(reply()), tmp_path)
    report, provider = REPORT, FakeProvider(reply())
    if change == "text":
        report = dataclasses.replace(REPORT, text=TEXT + " ")
    elif change == "model":
        provider.identity = "fake/model@2"
    else:
        monkeypatch.setattr(extract, f"{change.upper()}_VERSION", "other")
    extract_report(report, provider, tmp_path)
    assert len(provider.calls) == 1


@pytest.mark.parametrize("content", ["", "{", "[]", '{"identity": {}, "replies": []}'])
def test_ignores_a_damaged_checkpoint(tmp_path, content):
    extract_report(REPORT, FakeProvider(reply()), tmp_path)
    saved(tmp_path).write_text(content, "utf-8")
    provider = FakeProvider(reply())
    extract_report(REPORT, provider, tmp_path)
    assert len(provider.calls) == 1


def test_ignores_another_reports_checkpoint_under_this_name(tmp_path):
    extract_report(REPORT, FakeProvider(reply()), tmp_path)
    path = saved(tmp_path)
    content = json.loads(path.read_text("utf-8"))
    content["identity"]["report_id"] = "T-2"
    path.write_text(json.dumps(content), "utf-8")
    provider = FakeProvider(reply())
    extract_report(REPORT, provider, tmp_path)
    assert len(provider.calls) == 1


def test_does_not_trust_a_stored_result(tmp_path):
    first = extract_report(REPORT, FakeProvider(reply()), tmp_path)
    path = saved(tmp_path)
    content = json.loads(path.read_text("utf-8"))
    content["result"]["status"] = "validated"
    content["result"]["record"]["deaths"] = {"value": 9, "quote": "An EF-1 tornado"}
    path.write_text(json.dumps(content), "utf-8")
    assert extract_report(REPORT, FakeProvider(), tmp_path) == first


def test_checkpoint_writers_use_separate_temporary_files(tmp_path, monkeypatch):
    identity = Identity(
        report_id="T-1", source_hash="source", model="local", prompt_version="p", schema_version="s"
    )
    path = tmp_path / "checkpoint.json"
    both_ready = threading.Barrier(2)
    first_attempts = set()
    lock = threading.Lock()
    replace = extract.os.replace

    def synchronized_replace(source, destination):
        with lock:
            first_attempt = source not in first_attempts
            first_attempts.add(source)
        if first_attempt:
            both_ready.wait(timeout=3)
        replace(source, destination)

    monkeypatch.setattr(extract.os, "replace", synchronized_replace)
    with ThreadPoolExecutor(max_workers=2) as workers:
        writes = [
            workers.submit(extract._save, path, identity, [("request", reply)], None)
            for reply in ("a", "b")
        ]
        for write in writes:
            write.result()

    assert extract._load_replies(path, identity) in ([("request", "a")], [("request", "b")])
    assert list(tmp_path.iterdir()) == [path]


def test_retries_temporary_windows_checkpoint_contention(tmp_path, monkeypatch):
    source, destination = tmp_path / "source.tmp", tmp_path / "checkpoint.json"
    source.write_text("complete checkpoint", encoding="utf-8")
    replace = extract.os.replace
    attempts = 0

    def briefly_busy(source, destination):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            error = PermissionError("destination in use")
            error.winerror = 32
            raise error
        replace(source, destination)

    monkeypatch.setattr(extract.os, "replace", briefly_busy)
    extract._replace_checkpoint(source, destination)

    assert attempts == 2
    assert destination.read_text(encoding="utf-8") == "complete checkpoint"


def test_a_provider_failure_leaves_the_report_pending(tmp_path):
    other = dataclasses.replace(REPORT, id="T-2")
    provider = FakeProvider(ProviderError("timed out"), reply(id="T-2"))
    pending, done = run_reports([REPORT, other], provider, tmp_path)
    assert (pending.report_id, pending.result, pending.error) == ("T-1", None, "timed out")
    assert (done.report_id, done.result.record.id) == ("T-2", "T-2")
    assert len(list(tmp_path.iterdir())) == 1
