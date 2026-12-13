"""BM25 index. All narratives are synthetic."""

import pytest

from backend.retrieval.lexical import LexicalIndex, tokenize

NARRATIVES = {
    "T-1": "An EF-2 tornado damaged two homes and a church.",
    "T-2": "A tornado crossed open fields. A home lost its roof and the home flooded.",
    "T-3": "Hail of 1.75 inches fell. Damage was $10,000.",
    "T-4": "Hail fell.",
    "T-5": "Hail fell.",
}
INDEX = LexicalIndex.build(NARRATIVES)


def ids(hits):
    return [hit.report_id for hit in hits]


def test_tokens_fold_ratings_amounts_and_plurals():
    assert tokenize("EF-2, EF 2 and ef2") == ["ef2", "ef2", "and", "ef2"]
    assert tokenize("$10,000; 1.75 in.") == ["10000", "1.75", "in"]
    assert tokenize("homes churches businesses properties roads") == (
        ["home", "church", "business", "property", "road"]
    )
    assert tokenize("glass debris bus was") == ["glass", "debris", "bus", "was"]


def test_ranks_matching_reports_and_breaks_ties_by_id():
    assert ids(INDEX.search("ef2 tornado")) == ["T-1", "T-2"]
    assert ids(INDEX.search("home")) == ["T-2", "T-1"]
    assert ids(INDEX.search("hail fell")) == ["T-4", "T-5", "T-3"]
    assert ids(INDEX.search("hail fell", limit=1)) == ["T-4"]
    assert INDEX.search("blizzard") == INDEX.search("") == []


def test_filters_before_the_limit_without_changing_scores():
    everything = {hit.report_id: hit.score for hit in INDEX.search("hail fell")}
    [hit] = INDEX.search("hail fell", {"T-3", "T-1"}, limit=1)
    assert (hit.report_id, hit.score) == ("T-3", everything["T-3"])
    assert INDEX.search("hail", []) == []


def test_rejects_an_id_from_another_dataset_and_a_bad_limit():
    with pytest.raises(ValueError, match="T-9"):
        INDEX.search("hail", {"T-1", "T-9"})
    with pytest.raises(ValueError, match="limit"):
        INDEX.search("hail", limit=0)


def test_survives_storage():
    loaded = LexicalIndex.from_json(INDEX.to_json())
    assert loaded.report_ids == NARRATIVES.keys()
    assert loaded.search("hail damage") == INDEX.search("hail damage")


@pytest.mark.parametrize(
    "stored",
    [
        b"not json",
        b"[]",
        b'{"lengths": {"T-1": 1}}',
        b'{"lengths": ["T-1"], "postings": {}}',
        b'{"lengths": {"T-1": 1}, "postings": {"hail": {"T-1": "1"}}}',
        b'{"lengths": {"T-1": 1}, "postings": {"hail": {"T-2": 1}}}',
    ],
)
def test_rejects_unusable_storage(stored):
    with pytest.raises(ValueError):
        LexicalIndex.from_json(stored)
