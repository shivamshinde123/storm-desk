"""Search by meaning, with made-up vectors and reports."""

import datetime as dt
import json

import pytest

from backend import store
from backend.llm.openrouter import ProviderError, checked_vectors
from backend.retrieval.semantic import fuse
from backend.schemas.storm import SourceReport, StormRecord
from backend.workflow.ask import TOP_K, ask

EMPTY = {"value": None, "quote": None}
SCALARS = (
    "event_type deaths injuries property_damage_usd hail_size_in wind_speed_mph tornado_rating"
).split()
# T-01 shares the word "car" with the query. T-19 and T-20 share only the meaning, and T-20
# is the closest but lies in another state.
TEXTS = {f"T-{i:02}": f"Filler number {i}." for i in range(1, 21)} | {
    "T-01": "A car passed.",
    "T-19": "Ice fell and dented a truck.",
    "T-20": "Ice fell and dented a van.",
}
VECTORS = {i: [0.0, 1.0] for i in TEXTS} | {"T-19": [0.9, 0.1], "T-20": [1.0, 0.0]}


class Provider:
    identity = "fake/chat"
    embedding_model, embedding = "embed", "fake/embed"

    def __init__(self, *replies):
        self.replies, self.messages, self.embedded = list(replies), [], []

    def chat(self, messages, schema):
        self.messages.append(messages)
        return json.dumps(self.replies.pop(0))

    def embed(self, texts):
        self.embedded.append(texts)
        return [[1.0, 0.0] for _ in texts]


@pytest.fixture(scope="module")
def prepared(tmp_path_factory):
    root = tmp_path_factory.mktemp("semantic")
    source, export = root / "source.csv", root / "records.jsonl"
    source.write_text("source")
    export.write_text("export")
    day, time = dt.date(2025, 1, 2), dt.time(3, 4)
    reports = [
        SourceReport(i, "Ohio" if i == "T-20" else "Kansas", "Clay", day, time, None, None, text)
        for i, text in TEXTS.items()
    ]
    record = {"damaged": [], "summary": "A storm was reported."} | dict.fromkeys(SCALARS, EMPTY)
    manifest = store.build(
        root, reports, {i: StormRecord(id=i, **record) for i in TEXTS}, {},
        store.file_hash(source), store.file_hash(export), "fake/embed", list(VECTORS.values()),
    )
    (root / store.MANIFEST).write_text(manifest.model_dump_json())
    with store.open_prepared(root, source, export) as opened:
        yield opened


def search(prepared, provider_type=Provider):
    plan = {
        "route": "retrieval",
        "filters": [{"field": "state", "op": "eq", "value": "Kansas"}],
        "operation": None, "metric": None, "percentage_of": [], "group_by": [], "sort": None,
        "limit": None, "complete": False, "retrieval_query": "car damage",
        "clarification": None, "unsupported_reason": None,
    }
    quote = {"claims": [{"report_id": "T-01", "quote": "A car passed."}], "missing": None}
    provider = provider_type(plan, quote)
    return ask("Describe car damage in Kansas.", prepared, provider), provider


def test_finds_a_report_by_meaning_within_the_filters(prepared):
    answer, provider = search(prepared)
    assert set(answer.matching_report_ids[:2]) == {"T-01", "T-19"}
    assert len(answer.matching_report_ids) == TOP_K
    assert "T-20" not in answer.matching_report_ids
    assert "dented a truck" in provider.messages[1][1]["content"]
    assert provider.embedded == [["car damage"]]
    assert not any("unavailable" in note for note in answer.limitations)


class Offline(Provider):
    def embed(self, texts):
        raise ProviderError("offline")


class Longer(Provider):
    def embed(self, texts):
        return [[1.0, 0.0, 0.0] for _ in texts]


class Other(Provider):
    embedding = "fake/other"  # its vectors cannot be compared with the stored ones


class Unconfigured(Provider):
    embedding_model, embedding = "", None


@pytest.mark.parametrize("provider_type", [Offline, Longer, Other, Unconfigured])
def test_falls_back_to_words_and_says_so(prepared, provider_type):
    answer, provider = search(prepared, provider_type)
    assert answer.status == "answerable"
    assert answer.matching_report_ids == ["T-01"]
    assert any("search by meaning was unavailable" in note for note in answer.limitations)
    assert not provider.embedded


def test_keeps_tiny_and_huge_vectors_comparable():
    assert checked_vectors([[1e-50, 0.0], [1e40, 0.0]], 2) == [[1.0, 0.0], [1.0, 0.0]]


def test_fusion_favors_agreement():
    assert fuse(["a", "b", "c"], ["d", "b"]) == ["b", "a", "d", "c"]
    assert fuse([], ["x", "y"]) == ["x", "y"]


@pytest.mark.parametrize(
    "vectors",
    [None, [[1.0]], [[1.0], [1.0, 2.0]], [[1.0], []], [[1.0], [0.0]], [[1.0], [float("nan")]],
     [[1.0], ["x"]], [1.0, 2.0]],
)
def test_refuses_vectors_that_cannot_be_compared(vectors):
    with pytest.raises(ProviderError, match="no usable embeddings"):
        checked_vectors(vectors, 2)
