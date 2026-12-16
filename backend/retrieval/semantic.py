"""Ranking by meaning over stored report vectors, and its fusion with the word ranking."""

from collections import defaultdict
from collections.abc import Collection, Sequence

import duckdb

from backend.ingestion.extract import Provider
from backend.llm.openrouter import ProviderError

RRF_K = 60


def search(
    connection: duckdb.DuckDBPyConnection,
    provider: Provider,
    model: str | None,
    query: str,
    eligible_ids: Collection[str],
    limit: int,
) -> list[str]:
    """Return the eligible reports closest to the query, best first.

    Every report has some similarity, so a hit does not show that the report is relevant.
    `model` is the one that embedded the reports. Vectors of another one cannot be compared.
    Raise ProviderError if this search cannot run.
    """
    if not model or provider.embedding != model:
        raise ProviderError(f"the reports were embedded by {model}, not {provider.embedding}")
    [vector] = provider.embed([query])
    try:
        rows = connection.execute(
            "SELECT id FROM report_embeddings WHERE id IN (SELECT unnest(?::VARCHAR[]))"
            " ORDER BY list_cosine_similarity(embedding, ?::FLOAT[]) DESC, id LIMIT ?",
            [list(eligible_ids), vector, limit],
        ).fetchall()
    except duckdb.Error as error:  # the query vector has another number of dimensions
        raise ProviderError(f"the stored vectors do not fit the query: {error}") from error
    return [row[0] for row in rows]


def fuse(*rankings: Sequence[str]) -> list[str]:
    """Merge rankings by reciprocal rank, since their scores are not comparable."""
    scores: defaultdict[str, float] = defaultdict(float)
    for ranking in rankings:
        for rank, report_id in enumerate(ranking, start=1):
            scores[report_id] += 1 / (RRF_K + rank)
    return sorted(scores, key=lambda report_id: (-scores[report_id], report_id))
