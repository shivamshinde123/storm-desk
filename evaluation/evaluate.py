"""Run the app on the frozen benchmark, and score what it returns.

Code compares numbers, reports, quotes and statuses. Model C judges only what code cannot:
whether passages answer a question and whether quotes and summaries support a record.
"""

import argparse
import atexit
import json
import logging
import math
import sys
import time
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import patch

from backend import store
from backend.analytics import engine
from backend.ingestion.extract import Provider
from backend.ingestion.load import load_reports
from backend.ingestion.prepare import read_export
from backend.llm.openrouter import (
    LimitReached,
    Message,
    NoCredit,
    NotSent,
    OpenRouterProvider,
    ProviderError,
)
from backend.retrieval import semantic
from backend.schemas.api import Turn
from backend.schemas.storm import StormRecord
from backend.workflow import ask as workflow
from backend.workflow import planner
from backend.workflow.ask import TOP_K, EvidenceError, ask
from backend.workflow.planner import PlanError
from evaluation import benchmark, reference
from evaluation.benchmark import outcome_json, read_lines
from evaluation.models import (
    ROOT,
    WORK,
    AnswerVerdict,
    Intent,
    Model,
    RecordVerdicts,
    allow,
    different,
    prompt,
    spent,
)
from evaluation.reference import UNSETTLED, Row

log = logging.getLogger(__name__)
ROUTES = {
    "calculation": {"analytical"},
    "complete": {"analytical"},
    "clear": {"analytical"},
    "both": {"hybrid"},
    "text": {"retrieval"},
    "unanswerable": {"unsupported", "retrieval"},  # a search that finds nothing is right too
    "ambiguous": {"clarification"},
    "ask_back": {"clarification"},
}
CALCULATED = ("calculation", "complete", "both", "clear")
ANSWERS = ("answerable", "partially_answerable")
STATUSES = (*ANSWERS, "unanswerable", "needs_clarification")
FAILED = "failed"  # no answer at all, for whatever reason
COUNTS = {"count_reports", "count_known", "list_reports"}  # a list also states its length
RECORD_BATCH = 10
# A cost that OpenRouter did not report would not count against --credits.
UNKNOWN_COST = "a request's cost is unknown; check https://openrouter.ai/activity, then run again"

type Case = dict[str, Any]


# --- Run the app -------------------------------------------------------------------------


class Noted:
    """A provider that remembers a limit, since a partial answer does not name its cause."""

    def __init__(self, provider: Provider) -> None:
        self._provider = provider
        self.limit: ProviderError | None = None
        self.paid_chat = 0.0  # apart from the search by meaning, which has its own paid model

    def __getattr__(self, name: str) -> Any:
        return getattr(self._provider, name)

    def _call(self, name: str, *args: Any) -> Any:
        if not getattr(self._provider, "settled", True):  # stop before paying again
            self.limit = LimitReached(UNKNOWN_COST, None)
        if self.limit:  # the answer is lost anyway, so nothing more is paid for it
            raise NotSent(str(self.limit))
        try:
            return getattr(self._provider, name)(*args)
        except (LimitReached, NoCredit) as error:
            self.limit = error
            raise
        except NotSent:  # not an answer: a later run with more credits asks again
            self.limit = LimitReached("the dollars given with --credits are spent", None)
            raise

    def chat(self, messages: list[Message], schema: dict[str, Any]) -> str:
        before = getattr(self._provider, "spent", 0.0)
        try:
            return self._call("chat", messages, schema)
        finally:
            self.paid_chat += getattr(self._provider, "spent", 0.0) - before

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return self._call("embed", texts)


class Kept(Exception):
    """A question that paid and then met a limit: keep its failure, then stop the run."""

    def __init__(self, result: Case, limit: ProviderError) -> None:
        super().__init__(str(limit))
        self.result, self.limit = result, limit


@contextmanager
def _planned() -> Iterator[list[engine.Query]]:
    """Collect the plans that the app makes, since an answer holds its filters only as text."""
    plans: list[engine.Query] = []

    def make_query(*args: Any) -> engine.Query:
        plans.append(planner.make_query(*args))
        return plans[-1]

    with patch.object(workflow, "make_query", make_query):
        yield plans


def _filters(query: engine.Query) -> dict[str, list]:
    def plain(value: Any) -> Any:
        return value if value is None else list(map(str, value)) if isinstance(value, list) else (
            str(value)
        )

    return {
        name: [[item.field, item.op, plain(item.value)] for item in items]
        for name, items in (("filters", query.filters), ("share", query.percentage_of))
    }


def _ask(case: Case, done: dict[str, Case], prepared: store.Prepared, provider: Provider) -> Case:
    """Return the app's answer, or why there is none. Spent credits or a rate limit stop the run."""
    result: Case = {"id": case["id"], "answer": None, "error": None}
    history = []
    if "first" in case:
        first = done[case["first"]]["answer"]
        if first is None:
            return result | {"error": "the first question had no answer", "seconds": None}
        history = [Turn(question=first["question"], answer=first["answer"])]
    noted, before = Noted(provider), getattr(provider, "spent", 0.0)
    start, limit = time.perf_counter(), None
    try:
        with _planned() as plans:
            answer = ask(case["question"], prepared, noted, history=history)
        if noted.limit:
            raise noted.limit
        result["answer"] = answer.model_dump(mode="json")
        result["plan"] = _filters(plans[-1]) if plans else None
    except (ProviderError, PlanError, EvidenceError, ValueError) as error:
        # The planner can pass on the error itself, or hide it behind another one.
        limit = noted.limit or (error if isinstance(error, LimitReached | NoCredit) else None)
        paid = getattr(provider, "spent", 0.0) > before or not getattr(provider, "settled", True)
        if limit is error and not paid:
            raise
        if limit and not paid:  # a later run asks again, which costs nothing twice
            raise limit from error
        result["error"] = f"{type(error).__name__}: {error}"[:500]
    result |= {
        "seconds": round(time.perf_counter() - start, 2),
        "paid": getattr(provider, "spent", 0.0) - before,  # dollars, also for the search
        "paid_chat": noted.paid_chat,
    }
    if limit:  # it paid, so it is kept, and the run stops before the next question pays
        raise Kept(result, limit)
    return result


def rankings(question: str, prepared: store.Prepared, provider: Provider) -> dict[str, list[str]]:
    """Rank all reports for the plain question, by words, by meaning and by both."""
    ids = sorted(prepared.index.report_ids)
    words = [hit.report_id for hit in prepared.index.search(question, ids, TOP_K)]
    model = prepared.manifest.embedding_model
    if not model:
        return {"words": words}
    with prepared.connection.cursor() as connection:
        meaning = semantic.search(connection, provider, model, question, ids, TOP_K)
    return {"words": words, "meaning": meaning, "both": semantic.fuse(words, meaning)[:TOP_K]}


def run_app(cases: Sequence[Case], path: Path, provider: Provider) -> dict[str, Case]:
    """Ask every question once. A rerun continues after the last kept answer."""
    done = {item["id"]: item for item in _lines(path)} if path.exists() else {}
    with store.open_prepared() as prepared, path.open("a", encoding="utf-8") as file:
        for case in cases:
            if case["id"] in done:
                continue
            stop = None
            try:
                result = _ask(case, done, prepared, provider)
            except Kept as kept:
                result, stop = kept.result, kept.limit
            done[case["id"]] = result
            file.write(json.dumps(result, ensure_ascii=False) + "\n")
            file.flush()
            log.info("%s %s", case["id"], result["error"] or result["answer"]["status"])
            if stop:
                raise stop
            if not getattr(provider, "settled", True):
                raise LimitReached(UNKNOWN_COST, None)
            if not getattr(provider, "may_pay", lambda: True)():
                raise LimitReached("the dollars given with --credits are spent", None)
    return done


def run_rankings(cases: Sequence[Case], path: Path, provider: Provider) -> dict[str, Case]:
    """Rank the reports for each text question, apart from the answers of the app."""
    found = json.loads(path.read_text("utf-8")) if path.exists() else {}
    with store.open_prepared() as prepared:
        for case in cases:
            if case["category"] == "text" and case["id"] not in found:
                found[case["id"]] = rankings(case["question"], prepared, provider)
                partial = path.with_suffix(".tmp")
                partial.write_text(json.dumps(found), "utf-8")
                partial.replace(path)  # a rerun continues after the last one
                if not getattr(provider, "settled", True):
                    raise LimitReached(UNKNOWN_COST, None)
    return found


def denials() -> set[str]:
    """The reports that the app read as denying any damage, which the export does not show."""
    with store.open_prepared() as prepared:
        rows = prepared.connection.execute(
            "SELECT id FROM storm_reports"
            " WHERE json_extract_string(field_status, '$.damaged') = 'explicit_none'"
        ).fetchall()
    return {report_id for (report_id,) in rows}


def same_setup(path: Path, setup: Case) -> None:
    """Keep what a run was made with. Raise ValueError if a later part would differ."""
    if not path.exists():
        path.write_text(json.dumps(setup, indent=1), "utf-8")
    # A key that this code no longer writes, like "paid" before 2026-12-16, is passed over.
    elif changed := [
        k for k, v in json.loads(path.read_text("utf-8")).items() if setup.get(k, v) != v
    ]:
        raise ValueError(f"changed since this run began: {', '.join(changed)}; use another --run")


def app_code() -> str:
    """Hash the code and prompts that answer questions."""
    files = sorted([*(ROOT / "backend").rglob("*.py"), *(ROOT / "prompts").glob("*.md")])
    names = ("benchmark_", "evaluation_", "agent_log")
    parts = [
        f"{path.relative_to(ROOT).as_posix()}\n{path.read_text('utf-8')}"
        for path in files
        if not path.name.startswith(names)
    ]
    return store.bytes_hash("".join(parts).encode())


def _lines(path: Path) -> list[Case]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


# --- Judge -------------------------------------------------------------------------------


def described(answer: Case) -> list[Case]:
    """The passages that the app quoted to describe something."""
    return [s for s in answer["sources"] if s["field_or_claim"] == "description"]


def judge_answer(judge: Model, case: Case, answer: Case, texts: dict[str, str]) -> Case:
    """Judge the passages of an answer. A verdict that skips one is asked for again, once."""
    passages = described(answer)
    numbers = range(1, len(passages) + 1)
    listed = "\n".join(f"{n}. {s['report_id']}: {s['quote']}" for n, s in enumerate(passages, 1))
    user = f"Question: {case['question']}\n\nAnswer:\n{answer['answer']}\n\nPassages:\n{listed}"
    for key in dict.fromkeys(s["report_id"] for s in passages):
        user += f'\n\n<report id="{key}">\n{texts[key]}\n</report>'
    given: dict[int, Any] = {}
    for again in ("", f"\n\nGive a verdict for every passage from 1 to {len(passages)}."):
        verdict = judge.ask(prompt("evaluation_judge"), user + again, AnswerVerdict)
        given = {p.passage: p for p in verdict.passages if p.passage in numbers} | given
        if len(given) == len(passages):
            break
    return {
        "id": case["id"],
        "answers": verdict.answers_question,
        "passages": len(passages),
        "judged": len(given),
        "helpful": sum(p.helps for p in given.values()),
        "faithful": sum(p.faithful for p in given.values()),
        "reason": verdict.reason,
    }


def _record_text(record: StormRecord, text: str) -> str:
    shown = {
        name: {"value": field.value, "quote": field.quote}
        for name in reference.SCALARS
        if (field := getattr(record, name)).value is not None
    }
    shown["damaged"] = [item.model_dump() for item in record.damaged]
    values = json.dumps(shown, ensure_ascii=False)
    return f'<report id="{record.id}">\n{text}\n</report>\n{values}\nSummary: {record.summary}'


def judge_records(judge: Model, records: dict[str, StormRecord], texts: dict[str, str]) -> Case:
    """Count the supported values and summaries over all records."""

    def check(ids: Sequence[str]) -> list[Any]:
        found: dict[str, Any] = {}
        for _ in range(2):  # a record that the reply skips is sent again, once
            rest = [key for key in ids if key not in found]
            if rest:
                user = "\n\n".join(_record_text(records[key], texts[key]) for key in rest)
                reply = judge.ask(prompt("evaluation_records"), user, RecordVerdicts).records
                found |= {item.id: item for item in reply if item.id in rest}
        return list(found.values())

    batches = benchmark._parallel(check, benchmark._chunks(sorted(records), RECORD_BATCH))
    verdicts = {item.id: item for batch in batches for item in batch}
    result: Case = {"values": 0, "supported": 0, "summaries": 0, "grounded": 0, "failed": []}
    for key, verdict in verdicts.items():
        record = records[key]
        names = {n for n in reference.SCALARS if getattr(record, n).value is not None}
        names |= {f"damaged: {item.value}" for item in record.damaged}
        wrong = names & set(verdict.unsupported_fields)
        result["values"] += len(names)
        result["supported"] += len(names - wrong)
        result["summaries"] += 1
        result["grounded"] += verdict.summary_supported
        if wrong or not verdict.summary_supported:
            parts = sorted(wrong) + ([] if verdict.summary_supported else ["summary"])
            result["failed"].append({"id": key, "fields": parts, "reason": verdict.reason})
    return result


# --- Score -------------------------------------------------------------------------------


def ratio(part: float, whole: int) -> str:
    return f"{100 * part / whole:.1f}% ({part:g} of {whole})" if whole else "N/A (0 cases)"


def f1(hits: int, found: int, wanted: int) -> float | None:
    """2PR / (P + R), or None if neither side has anything."""
    return 2 * hits / (found + wanted) if found + wanted else None


def close(one: Any, two: Any) -> bool:
    """Equal, apart from the rounding of a stored decimal fraction."""
    numbers = (int, float, Decimal)
    if isinstance(one, numbers) and isinstance(two, numbers):
        return math.isclose(one, two, rel_tol=1e-6, abs_tol=1e-6)
    return one == two


def scalar_scores(pairs: Sequence[tuple[Any, Any]]) -> dict[str, tuple[int, int]]:
    """Score (reference, app) pairs of one field. Each score is a numerator and a denominator."""
    right = [close(one, two) for one, two in pairs]
    known = [one is not None for one, _ in pairs]
    given = [two is not None for _, two in pairs]
    both_null = sum(not k and not g for k, g in zip(known, given, strict=True))
    return {
        "all": (sum(right), len(pairs)),
        "known": (sum(r and k for r, k in zip(right, known, strict=True)), sum(known)),
        "null_recall": (both_null, len(pairs) - sum(known)),
        "null_precision": (both_null, len(pairs) - sum(given)),
    }


def macro_f1(pairs: Sequence[tuple[Any, Any]]) -> float | None:
    """The mean F1 of the classes that occur in the reference."""
    wanted = Counter(one for one, _ in pairs if one is not None)
    found = Counter(two for _, two in pairs if two is not None)
    hits = Counter(one for one, two in pairs if one == two)
    scores = [f1(hits[name], found[name], count) for name, count in wanted.items()]
    return sum(s for s in scores if s is not None) / len(scores) if scores else None


def _ordered(values: Sequence[Any], rank: str | None) -> bool:
    """Whether a ranking runs in the asked direction. Without one, any order is right."""
    ranked = sorted(values, reverse=rank == "highest")
    return rank is None or all(close(one, two) for one, two in zip(values, ranked, strict=True))


def _same_values(found: dict[str, Any], wanted: dict[str, Any], rank: str | None) -> bool:
    return (
        found.keys() == wanted.keys()
        and all(close(found[name], wanted[name]) for name in found)
        and _ordered(list(found.values()), rank)
    )


def correct(answer: Case, intent: Intent, wanted: Case) -> bool:
    """Whether the calculated part of an answer is the expected result."""
    computed = answer["computed"]
    if not computed:
        return False
    operation, rank = reference.simple(intent).operation, intent.rank
    asked = COUNTS if operation in ("count", "list") else {operation}
    if computed["operation"] not in asked:
        return False
    if operation not in ("count", "list", "percentage") and computed["metric"] != intent.field:
        return False
    if wanted["groups"]:
        found = {
            ", ".join(group["key"].values()): group["value"]
            for group in computed["groups"]
            if group["value"] is not None
        }
        if found:
            # A longer ranking also tells which groups lead, if those come first.
            if rank and intent.top and _ordered(list(found.values()), rank):
                found = dict(list(found.items())[: len(wanted["groups"])])
            return _same_values(found, wanted["groups"], rank)
        # "Which state had the highest wind" is also answered by the value and its reports.
        return (
            operation in ("maximum", "minimum")
            and bool(rank and intent.top)
            and all(close(computed["value"], other) for other in wanted["groups"].values())
            and _uses(answer, wanted)
        )
    if computed["groups"]:
        return False
    rows = {row["report_id"]: row["value"] for row in computed["reports"]}
    if operation == "list":
        if not wanted["listed"]:
            return rows.keys() == set(wanted["used"]) and computed["operation"] == "list_reports"
        rows = {key: value for key, value in rows.items() if value is not None}
        return _same_values(rows, wanted["listed"], rank)
    if operation == "count" and computed["operation"] == "list_reports":
        return len(rows) == wanted["value"]
    if operation in ("maximum", "minimum") and not _uses(answer, wanted):
        return False  # a tie was left out
    return close(computed["value"], wanted["value"])


def _uses(answer: Case, wanted: Case) -> bool:
    """Whether the number rests on the expected reports. Descriptions can add others."""
    found, used = set(answer["contributing_report_ids"]), set(wanted["used"])
    return used <= found if answer["route"] == "hybrid" else used == found


def filter_score(case: Case, plan: Case | None, dates: Sequence[Any]) -> tuple[int, int, int]:
    """Count the right, found and wanted filters of a calculation.

    Both models reached the same result, so the reading that is closer to the plan counts.
    """

    def form(parts: dict[str, list], implied: set) -> set[tuple]:
        return {
            (kind, *item) for kind, items in parts.items()
            for item in reference.constraints(items, dates, implied)
        }  # fmt: skip

    scores = []
    for name in ("intent", "intent_c"):
        if name in case:
            intent = Intent.model_validate(case[name])
            # A percentage is of all matching reports, whatever its field.
            measured = None if intent.operation == "percentage" else intent.field
            implied = {measured, intent.group_by}
            found = form(plan or {}, implied)
            parts = {"filters": intent.conditions, "share": intent.share}
            wanted = form(
                {k: [(i.field, i.op, i.value) for i in v] for k, v in parts.items()}, implied
            )
            scores.append((len(found & wanted), len(found), len(wanted)))
    return max(scores, key=lambda s: 2 * s[0] - s[1] - s[2])


def likely(part: int, whole: int) -> str:
    """The 95% range (Wilson) that a share of so few cases leaves open."""
    if not whole:
        return "N/A"
    z, p = 1.96, part / whole
    middle = p + z * z / (2 * whole)
    wide = z * math.sqrt(p * (1 - p) / whole + (z / whole / 2) ** 2)
    low, high = ((middle + side * wide) / (1 + z * z / whole) for side in (-1, 1))
    return f"{max(low, 0):.0%} to {min(high, 1):.0%}"


def retrieval_scores(ranked: Sequence[str], relevant: set[str], disputed: set[str]) -> Case:
    """Score a ranking. A report that only one reference model found counts neither way."""
    top = [key for key in dict.fromkeys(ranked) if key not in disputed][:TOP_K]
    hits = [key in relevant for key in top]
    return {
        "recall": sum(hits) / len(relevant),
        "possible": min(1.0, TOP_K / len(relevant)),
        "precision": sum(hits) / len(top) if top else 0.0,
        "rank": 1 / (hits.index(True) + 1) if any(hits) else 0.0,
    }


def abstention(pairs: Iterable[tuple[str, str]]) -> dict[str, int]:
    """Count (expected, actual) statuses. Asking back is neither an abstention nor an answer.

    A failure on an unanswerable question is a miss, since nothing told the user why.
    """
    counts = Counter()
    for expected, actual in pairs:
        if expected == "unanswerable":
            counts["tp" if actual == "unanswerable" else "fn"] += 1
        elif expected == "answerable":
            name = {
                "unanswerable": "fp", "needs_clarification": "asked", FAILED: FAILED
            }.get(actual, "tn")  # fmt: skip
            counts[name] += 1
    return {name: counts[name] for name in ("tp", "fn", "fp", "tn", "asked", FAILED)}


def percentile(values: Sequence[float], share: float) -> float:
    return sorted(values)[max(0, math.ceil(share * len(values)) - 1)]


def citations(answer: Case, texts: dict[str, str]) -> tuple[int, int]:
    """Count the quotes that stand word for word in the named report."""
    quotes = [(s["report_id"], s["quote"]) for s in answer["sources"] if s["quote"]]
    return sum(quote in texts.get(key, "") for key, quote in quotes), len(quotes)


# --- Report ------------------------------------------------------------------------------


def table(head: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    lines = [head, ["---"] * len(head), *rows]
    return "\n".join("| " + " | ".join(str(cell) for cell in line) + " |" for line in lines)


def extraction_report(gold: dict[str, Row], app: dict[str, Row], labelled: int) -> str:
    rows = []
    for name in reference.SCALARS:
        pairs = [
            (row[name], app[key][name]) for key, row in gold.items() if row[name] is not UNSETTLED
        ]
        scores = scalar_scores(pairs)
        rows.append([name, *(ratio(*scores[k]) for k in scores), len(gold) - len(pairs)])
    assets = [
        (key, asset, wanted, app[key]["damaged"][asset])
        for key, row in gold.items()
        for asset, wanted in row["damaged"].items()
        if wanted is not UNSETTLED
    ]
    hits = sum(wanted and found for *_, wanted, found in assets)
    wanted, found = sum(a[2] for a in assets), sum(a[3] for a in assets)
    event = [
        (row["event_type"], app[key]["event_type"])
        for key, row in gold.items()
        if row["event_type"] is not UNSETTLED
    ]
    macro, score = macro_f1(event), f1(hits, found, wanted)
    return "\n\n".join(
        [
            "The project owner checked every record by hand, so the records are the truth. This "
            "compares the AI labels, which wrote the questions, with them. "
            f"Reports with labels of both models: {labelled} of {len(gold)}",
            table(
                [
                    "Field",
                    "All values",
                    "Known values",
                    "Null recall",
                    "Null precision",
                    "Unsettled",
                ],
                rows,
            ),
            f"Event type macro F1: {'N/A' if macro is None else f'{macro:.3f}'}",
            f"Damaged categories: precision {ratio(hits, found)}, recall {ratio(hits, wanted)}, "
            f"F1 {'N/A' if score is None else f'{score:.3f}'}, "
            f"{len(gold) * len(reference.ASSETS) - len(assets)} unsettled",
        ]
    )


def question_report(
    cases: Sequence[Case], done: dict[str, Case], verdicts: dict[str, Case],
    app: dict[str, Row], texts: dict[str, str], searches: dict[str, Case],
) -> str:  # fmt: skip
    answered = [(case, done[case["id"]]["answer"]) for case in cases if done[case["id"]]["answer"]]
    failures = [(case, done[case["id"]]["error"]) for case in cases if done[case["id"]]["error"]]
    failed: list[Sequence[str]] = [(c["id"], c["question"], f"failed: {e}") for c, e in failures]
    parts = [f"Questions: {len(cases)}. Operational failures: {ratio(len(failures), len(cases))}."]
    if not answered:
        return parts[0]

    rows, sums = [], Counter()
    dates = [row["date"] for row in app.values()]
    for category in dict.fromkeys(case["category"] for case in cases):
        group = [(c, a) for c, a in answered if c["category"] == category]
        total = sum(case["category"] == category for case in cases)
        right = sum(a["route"] in ROUTES[category] for _, a in group)
        status = sum(a["status"] == c["status"] for c, a in group)
        plans = used = ends = judged = "-"
        good: dict[str, bool] = {}
        if category in CALCULATED:
            own = {c["id"]: outcome_json(reference.calculate(_intent(c), app)) for c, _ in group}
            good = {c["id"]: correct(a, _intent(c), own[c["id"]]) for c, a in group}
            end = {c["id"]: correct(a, _intent(c), c["result"]) for c, a in group}
            plans, ends = ratio(sum(good.values()), total), ratio(sum(end.values()), total)
            used = ratio(sum(_uses(a, own[c["id"]]) for c, a in group), total)
            sums["good"] += sum(good.values())
            sums["end"] += sum(end.values())
            sums["calculated"] += total
            for case in (case for case in cases if case["category"] == category):
                kept = done[case["id"]]
                if kept["answer"] is not None and "plan" not in kept:
                    sums["no plan"] += 1  # saved before plans were kept: not an empty plan
                    continue
                one = filter_score(case, kept.get("plan"), dates)
                sums["scored"] += 1
                sums.update(dict(zip(("hits", "found", "wanted"), one, strict=True)))
                sums["exact"] += one[0] == one[1] == one[2]
            for case, _ in group:
                key = case["id"]
                if not good[key]:  # the owner's checked records are the truth
                    failed.append((key, case["question"], "wrong result"))
        if category in ("text", "both"):
            # The judge does not check numbers, so a wrong one keeps the answer incomplete.
            full = [
                verdicts[c["id"]]["answers"] == "yes" and good.get(c["id"], True)
                for c, _ in group
                if c["id"] in verdicts
            ]
            judged = ratio(sum(full), total)
        sums["routes"] += right
        for case, answer in group:
            if answer["status"] != case["status"] or answer["route"] not in ROUTES[category]:
                failed.append(
                    (
                        case["id"],
                        case["question"],
                        f"{answer['route']}, {answer['status']}; expected {case['status']}",
                    )
                )
        rows.append(
            [category, total, ratio(right, total), ratio(status, total), plans, used, ends, judged]
        )
    parts.append(
        table(
            [
                "Category",
                "Cases",
                "Route",
                "Status",
                "Right result",
                "Same reports",
                "Same as AI labels",
                "Judged complete",
            ],
            rows,
        )
    )

    states = [
        (c["status"], (done[c["id"]]["answer"] or {"status": FAILED})["status"]) for c in cases
    ]
    tp, fn, fp, tn, asked, broken = abstention(states).values()
    calculated = sums["calculated"]
    main_rows = [
        ("Right kind of answer (route)", sums["routes"], len(cases)),
        ("Right result (checked records)", sums["good"], calculated),
        ("Same result as the AI labels", sums["end"], calculated),
        ("Filters, precision", sums["hits"], sums["found"]),
        ("Filters, recall", sums["hits"], sums["wanted"]),
        ("Questions with exactly the right filters", sums["exact"], sums["scored"]),
        ("Abstention recall", tp, tp + fn),
        ("Abstention precision", tp, tp + fp),
    ]
    parts.append(
        table(
            ["Main results", "Result", "95% range"],
            ([name, ratio(part, whole), likely(part, whole)] for name, part, whole in main_rows),
        )
    )
    if sums["no plan"]:
        parts.append(
            f"{sums['no plan']} answers were saved without their plan and are left out of the"
            " filter scores. Ask them again for a full score."
        )
    answerable = fp + tn + asked + broken
    unclear = [actual for expected, actual in states if expected == "needs_clarification"]
    score = f1(tp, tp + fp, tp + fn)
    parts.append(
        table(
            ["Trust", "Result"],
            [
                ["Abstention recall", ratio(tp, tp + fn)],
                ["Abstention precision", ratio(tp, tp + fp)],
                ["Abstention F1", "N/A" if score is None else f"{score:.3f}"],
                ["Declined an answerable question", ratio(fp, answerable)],
                ["Asked back without need", ratio(asked, answerable)],
                [
                    "Asked back when needed",
                    ratio(unclear.count("needs_clarification"), len(unclear)),
                ],
            ],
        )
    )
    matrix = Counter(states)
    parts.append(
        table(
            ["Expected / actual", *STATUSES, FAILED],
            ([one, *(matrix[one, two] for two in (*STATUSES, FAILED))] for one in STATUSES),
        )
    )

    # The app appends reports that it quotes without a search hit, so its row includes reading.
    text_cases = [case for case in cases if case["category"] == "text"]
    ways = {"The app, search and reading": {}} | {
        name: {key: found[kind] for key, found in searches.items() if kind in found}
        for name, kind in (
            ("Words only", "words"),
            ("Meaning only", "meaning"),
            ("Words and meaning", "both"),
        )
    }
    for case in text_cases:
        answer = done[case["id"]]["answer"]
        ways["The app, search and reading"][case["id"]] = (
            answer["matching_report_ids"] if answer and answer["route"] == "retrieval" else []
        )
    rows = []
    for name, ranked in ways.items():
        scores = [
            retrieval_scores(ranked[case["id"]], set(case["relevant"]), set(case["disputed"]))
            for case in text_cases
            if case["id"] in ranked
        ]
        mean = {k: sum(s[k] for s in scores) / len(scores) for k in scores[0]} if scores else {}
        names = ("recall", "possible", "precision", "rank")
        rows.append([name, *(f"{mean[k]:.3f}" if mean else "N/A" for k in names)])
    parts.append(
        table(["Search", "Recall@10", "Highest possible", "Precision@10", "MRR"], rows)
        + f"\n\nText questions: {len(text_cases)}"
    )

    valid, quotes = map(sum, zip(*(citations(a, texts) for _, a in answered), strict=True))
    passages = sum(v["judged"] for v in verdicts.values())
    quoted = sum(v["passages"] for v in verdicts.values())
    helpful = sum(v["helpful"] for v in verdicts.values())
    faithful = sum(v["faithful"] for v in verdicts.values())
    times = [done[c["id"]]["seconds"] for c, _ in answered]
    parts.append(
        table(
            ["Evidence and time", "Result"],
            [
                ["Quotes found word for word in the named report", ratio(valid, quotes)],
                ["Passages that help to answer (judge)", ratio(helpful, passages)],
                ["Passages that are true to their report (judge)", ratio(faithful, passages)],
                ["Passages with a verdict", ratio(passages, quoted)],
                ["Median time", f"{percentile(times, 0.5):.1f} s"],
                ["95th percentile time", f"{percentile(times, 0.95):.1f} s"],
            ],
        )
    )
    for case, _ in answered:
        verdict = verdicts.get(case["id"])
        if verdict and verdict["answers"] != "yes":
            note = f"judge: {verdict['answers']}"
            failed.append((case["id"], case["question"], note))
    parts.append(
        table(["Case", "Question", "Problem"], sorted(failed)) if failed else "No failures"
    )
    return "\n\n".join(parts)


def _intent(case: Case) -> Intent:
    return Intent.model_validate(case["intent"])


def check_roles(frozen: dict, app: str, judge: str) -> None:
    """Raise ValueError if the app plays a model that made the test set, or the judge wrote it."""
    wrote, labelled, app, judge = (
        identity.split(" ")[0]
        for identity in (frozen["benchmark_model"], frozen["evaluator_model"], app, judge)
    )
    if app in (wrote, labelled):
        raise ValueError(f"{app} made this test set, so it cannot be the app")
    if judge == wrote:
        raise ValueError(f"{judge} wrote this test set, so it cannot judge it")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run", default="first", help="a name; a known one is continued")
    parser.add_argument("--credits", type=float, required=True, help="dollars that may be spent")
    args = parser.parse_args(argv)
    if not 0 < args.credits < math.inf:  # also refuses nan
        parser.error("--credits must be above 0: every request pays")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    try:
        frozen = benchmark.check_frozen()
        directory = WORK / "runs" / f"{args.run}-{frozen['files'][benchmark.QUESTIONS][:8]}"
        directory.mkdir(parents=True, exist_ok=True)
        reports = load_reports(store.SOURCE)
        records = read_export(store.EXPORT.read_bytes(), reports)
        # Unlike the page, this provider pays only within --credits.
        provider, judge = OpenRouterProvider.from_env(), Model.named("EVALUATOR_MODEL")
        different(provider, judge, Model.named("BENCHMARK_MODEL"))
        check_roles(frozen, provider.identity, judge.identity)
        allow(args.credits, provider, judge)
        atexit.register(lambda: print(f"Spent: ${spent(provider, judge):.4f}", file=sys.stderr))
        setup = {
            "app": provider.identity,
            "embedding": provider.embedding,
            "judge": judge.identity,
            "code": app_code(),
            "export": store.file_hash(store.EXPORT),
            "benchmark": frozen["files"],
        }
        same_setup(directory / "setup.json", setup)
        cases = read_lines(benchmark.QUESTIONS)
        done = run_app(cases, directory / "answers.jsonl", provider)
        searches = run_rankings(cases, directory / "rankings.json", provider)
        judged = [
            (case, done[case["id"]]["answer"])
            for case in cases
            if case["category"] in ("text", "both") and done[case["id"]]["answer"]
        ]
        texts = {report.id: report.text for report in reports}
        verdicts = {
            case["id"]: judge_answer(judge, case, answer, texts)
            for case, answer in judged
            if described(answer)
        }
        support = judge_records(judge, records, texts)
        denied = denials()
    except (OSError, ValueError, ProviderError, store.ArtifactError) as error:
        print(f"error: {error}", file=sys.stderr)  # kept answers and replies are used again
        return 1
    gold = benchmark.load_rows(reports)
    app = {
        r.id: reference.metadata(r) | reference.exported(records[r.id], r.id in denied)
        for r in reports
    }
    text = "\n\n".join(
        [
            f"App: {provider.identity}\n\n"
            f"Paid for the questions, with the search: "
            f"${sum(d.get('paid', 0) for d in done.values()):.4f}\n\n"
            f"B: {frozen['benchmark_model']}\n\n"
            f"C: {frozen['evaluator_model']}\n\nJudge: {judge.identity}\n\n"
            f"Frozen at {frozen['frozen_at']}, questions {frozen['files'][benchmark.QUESTIONS]}",
            f"## Records\n\nValid records with exact quotes: {ratio(len(records), len(reports))}",
            extraction_report(gold, app, len(read_lines(benchmark.LABELS))),
            f"Values that their quote supports (judge): "
            f"{ratio(support['supported'], support['values'])}\n\n"
            f"Summaries without unsupported statements (judge): "
            f"{ratio(support['grounded'], support['summaries'])}\n\n"
            f"Records with a verdict: {ratio(support['summaries'], len(records))}",
            f"## Questions\n\n{question_report(cases, done, verdicts, app, texts, searches)}",
        ]
    )
    (directory / "judged.json").write_text(
        json.dumps({"answers": verdicts, "records": support}, indent=1, ensure_ascii=False), "utf-8"
    )
    (directory / "report.md").write_text(text + "\n", "utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
