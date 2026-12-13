"""BM25 ranking over original narratives, one entry per report."""

import json
import math
import re
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping
from typing import NamedTuple, Self

from pydantic import NonNegativeInt, PositiveInt

from backend.schemas.storm import Contract

K1 = 1.5
B = 0.75


class Hit(NamedTuple):
    report_id: str
    score: float


class _Content(Contract):
    lengths: dict[str, NonNegativeInt]
    postings: dict[str, dict[str, PositiveInt]]


def tokenize(text: str) -> list[str]:
    """Return search terms. The stored narrative and its quotes are never changed."""
    text = re.sub(r"\bef[\s-]*([0-5u])\b", r"ef\1", text.lower())  # EF-2 and EF 2 match EF2
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text)  # 10,000 matches 10000
    return [_singular(term) for term in re.findall(r"\d+\.\d+|[^\W_]+", text)]


def _singular(term: str) -> str:
    # ponytail: plural folding only, so "flooded" does not match "flooding". Use a stemmer or
    # the planned embeddings if the retrieval evaluation shows missed reports.
    if len(term) < 4 or not term.endswith("s") or term.endswith(("ss", "us", "is")):
        return term
    if term.endswith("ies") and len(term) > 4:
        return term[:-3] + "y"
    return term[:-2] if term.endswith(("sses", "shes", "ches", "xes")) else term[:-1]


class LexicalIndex:
    """Term counts for a fixed set of reports. Statistics always cover the whole set."""

    def __init__(self, lengths: dict[str, int], postings: dict[str, dict[str, int]]) -> None:
        self._lengths = lengths
        self._postings = postings
        self._average = sum(lengths.values()) / len(lengths) or 1.0 if lengths else 1.0

    @classmethod
    def build(cls, narratives: Mapping[str, str]) -> Self:
        lengths: dict[str, int] = {}
        postings: defaultdict[str, dict[str, int]] = defaultdict(dict)
        for report_id, text in narratives.items():
            terms = tokenize(text)
            lengths[report_id] = len(terms)
            for term, count in Counter(terms).items():
                postings[term][report_id] = count
        return cls(lengths, dict(postings))

    @classmethod
    def from_json(cls, data: bytes) -> Self:
        """Load stored content, or raise ValueError if a search could not use it."""
        content = _Content.model_validate_json(data)
        if any(counts.keys() - content.lengths.keys() for counts in content.postings.values()):
            raise ValueError("a term refers to a report without a length")
        return cls(content.lengths, content.postings)

    def to_json(self) -> bytes:
        content = {"lengths": self._lengths, "postings": self._postings}
        return json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode()

    @property
    def report_ids(self) -> set[str]:
        return set(self._lengths)

    def search(
        self, query: str, eligible_ids: Collection[str] | None = None, limit: int = 10
    ) -> list[Hit]:
        """Return the best eligible reports that share a term with the query.

        `None` searches every report and an empty collection searches none. A filter never
        changes a score. Hits are a ranked sample: do not count them, and do not read a miss
        as proof of absence. Equal scores are ordered by report ID.
        """
        if limit < 1:
            raise ValueError("limit must be at least 1")
        eligible = self.report_ids if eligible_ids is None else set(eligible_ids)
        if unknown := eligible - self._lengths.keys():
            raise ValueError(f"not in the search index: {', '.join(sorted(unknown)[:5])}")
        scores: defaultdict[str, float] = defaultdict(float)
        for term in dict.fromkeys(tokenize(query)):
            counts = self._postings.get(term, {})
            # The +1 keeps the weight of a term in most reports above zero.
            weight = math.log(1 + (len(self._lengths) - len(counts) + 0.5) / (len(counts) + 0.5))
            for report_id in eligible & counts.keys():
                count = counts[report_id]
                length = self._lengths[report_id] / self._average
                scores[report_id] += (
                    weight * count * (K1 + 1) / (count + K1 * (1 - B + B * length))
                )
        ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
        return [Hit(*item) for item in ranked[:limit]]
