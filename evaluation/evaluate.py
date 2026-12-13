"""Run the app on the frozen benchmark, and score what it returns.

Code compares numbers, reports, quotes and statuses. Model C judges only what code cannot:
whether passages answer a question and whether quotes and summaries support a record.
"""

import argparse
import json
import logging
import math
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

from backend import store
from backend.ingestion.extract import Provider
from backend.ingestion.load import load_reports
from backend.ingestion.prepare import read_export
from backend.llm.ollama import LimitReached, ProviderError
from backend.llm.provider import from_env
from backend.retrieval import semantic
from backend.schemas.api import Turn
from backend.schemas.storm import StormRecord
from backend.workflow.ask import TOP_K, EvidenceError, ask
from backend.workflow.planner import PlanError
from evaluation import benchmark, reference
from evaluation.benchmark import outcome_json, read_lines
from evaluation.models import WORK, AnswerVerdict, Intent, Model, RecordVerdicts, prompt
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
RECORD_BATCH = 10

type Case = dict[str, Any]


# --- Run the app -------------------------------------------------------------------------


def _ask(case: Case, done: dict[str, Case], prepared: store.Prepared, provider: Provider) -> Case:
    """Return the app's answer, or why there is none. A used-up free limit stops the run."""
    result: Case = {"id": case["id"], "answer": None, "error": None}
    history = []
    if "first" in case:
        first = done[case["first"]]["answer"]
        if first is None:
            return result | {"error": "the first question had no answer", "seconds": None}
        history = [Turn(question=first["question"], answer=first["answer"])]
    start = time.perf_counter()
    try:
        answer = ask(case["question"], prepared, provider, history=history)
        if any("free request limit" in note for note in answer.limitations):
            raise LimitReached("a part of the answer met the free limit", None)
        result["answer"] = answer.model_dump(mode="json")
    except LimitReached:
        raise
    except (ProviderError, PlanError, EvidenceError, ValueError) as error:
        result["error"] = f"{type(error).__name__}: {error}"[:500]
    return result | {"seconds": round(time.perf_counter() - start, 2)}


def _rankings(question: str, prepared: store.Prepared, provider: Provider) -> dict[str, list[str]]:
    """Rank all reports for the plain question, by words, by meaning and by both."""
    ids = sorted(prepared.index.report_ids)
    words = [hit.report_id for hit in prepared.index.search(question, ids, TOP_K)]
    model = prepared.manifest.embedding_model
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
            result = _ask(case, done, prepared, provider)
            if case["category"] == "text":
                result["rankings"] = _rankings(case["question"], prepared, provider)
            done[case["id"]] = result
            file.write(json.dumps(result, ensure_ascii=False) + "\n")
            file.flush()
            log.info("%s %s", case["id"], result["error"] or result["answer"]["status"])
    return done


def _lines(path: Path) -> list[Case]:
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


# --- Judge -------------------------------------------------------------------------------


def described(answer: Case) -> list[Case]:
    """The passages that the app quoted to describe something."""
    return [s for s in answer["sources"] if s["field_or_claim"] == "description"]


def judge_answer(judge: Model, case: Case, answer: Case) -> Case:
    passages = described(answer)
    listed = "\n".join(f"{n}. {s['report_id']}: {s['quote']}" for n, s in enumerate(passages, 1))
    user = f"Question: {case['question']}\n\nAnswer:\n{answer['answer']}\n\nPassages:\n{listed}"
    verdict = judge.ask(prompt("evaluation_judge"), user, AnswerVerdict)
    helps = {item.passage: item.helps for item in verdict.passages}
    return {
        "id": case["id"],
        "answers": verdict.answers_question,
        "passages": len(passages),
        "judged": sum(n in helps for n in range(1, len(passages) + 1)),
        "helpful": sum(helps.get(n, False) for n in range(1, len(passages) + 1)),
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
        user = "\n\n".join(_record_text(records[i], texts[i]) for i in ids)
        found = judge.ask(prompt("evaluation_records"), user, RecordVerdicts).records
        return [item for item in found if item.id in ids]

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


def _found(computed: Case) -> dict[str, Any]:
    """The app's groups by the names that the reference uses."""
    return {", ".join(group["key"].values()): group["value"] for group in computed["groups"]}


def correct(answer: Case, operation: str, wanted: Case) -> bool:
    """Whether the calculated part of an answer is the expected result."""
    computed = answer["computed"]
    if not computed:
        return False
    ids = [row["report_id"] for row in computed["reports"]]
    value, used = computed["value"], set(wanted["used"])
    if not wanted["groups"]:
        if operation == "list":
            return set(ids) == used
        if operation == "count" and computed["operation"] == "list_reports":
            return len(ids) == wanted["value"]  # a list also states how many reports match
        return value is not None and close(value, wanted["value"])
    if computed["groups"]:
        # A full ranking also answers which groups lead, if those come first.
        first = dict(list(_found(computed).items())[: len(wanted["groups"])])
        ranked = len(first) == len(computed["groups"]) or wanted.get("ranked", False)
        return (
            ranked
            and first.keys() == wanted["groups"].keys()
            and all(close(first[name], wanted["groups"][name]) for name in first)
        )
    # "Which state had the highest wind" is also answered by the value and its reports.
    return (
        operation in ("maximum", "minimum")
        and all(close(value, other) for other in wanted["groups"].values())
        and set(answer["contributing_report_ids"]) == used
    )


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
    """Count (expected, actual) statuses. Asking back is neither an abstention nor an answer."""
    counts = Counter()
    for expected, actual in pairs:
        if expected == "unanswerable":
            counts["tp" if actual == "unanswerable" else "fn"] += 1
        elif expected == "answerable":
            name = {"unanswerable": "fp", "needs_clarification": "asked"}.get(actual, "tn")
            counts[name] += 1
    return {name: counts[name] for name in ("tp", "fn", "fp", "tn", "asked")}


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
    app: dict[str, Row], texts: dict[str, str],
) -> str:  # fmt: skip
    answered = [(case, done[case["id"]]["answer"]) for case in cases if done[case["id"]]["answer"]]
    failures = [(case, done[case["id"]]["error"]) for case in cases if done[case["id"]]["error"]]
    failed: list[Sequence[str]] = [(c["id"], c["question"], f"failed: {e}") for c, e in failures]
    parts = [f"Questions: {len(cases)}. Operational failures: {ratio(len(failures), len(cases))}."]
    if not answered:
        return parts[0]

    rows = []
    for category in dict.fromkeys(case["category"] for case in cases):
        group = [(c, a) for c, a in answered if c["category"] == category]
        total = sum(case["category"] == category for case in cases)
        right = sum(a["route"] in ROUTES[category] for _, a in group)
        status = sum(a["status"] == c["status"] for c, a in group)
        plans = ends = judged = "-"
        if category in CALCULATED:
            own = {
                c["id"]: _wanted(outcome_json(reference.calculate(_intent(c), app)), c)
                for c, _ in group
            }
            operation = {c["id"]: _operation(c) for c, _ in group}
            good = {c["id"]: correct(a, operation[c["id"]], own[c["id"]]) for c, a in group}
            end = {
                c["id"]: correct(a, operation[c["id"]], _wanted(c["result"], c)) for c, a in group
            }
            plans, ends = ratio(sum(good.values()), total), ratio(sum(end.values()), total)
            for case, _ in group:
                key = case["id"]
                if not end[key]:
                    why = "other records" if good[key] else "other calculation"
                    failed.append((key, case["question"], f"wrong result: {why}"))
        if category in ("text", "both"):
            found = [verdicts[c["id"]]["answers"] for c, _ in group if c["id"] in verdicts]
            judged = ratio(found.count("yes"), total)
        for case, answer in group:
            if answer["status"] != case["status"] or answer["route"] not in ROUTES[category]:
                failed.append(
                    (
                        case["id"],
                        case["question"],
                        f"{answer['route']}, {answer['status']} instead of {case['status']}",
                    )
                )
        rows.append(
            [category, total, ratio(right, total), ratio(status, total), plans, ends, judged]
        )
    parts.append(
        table(
            [
                "Category",
                "Cases",
                "Route",
                "Status",
                "Right calculation",
                "Right result",
                "Judged complete",
            ],
            rows,
        )
    )

    counts = abstention((c["status"], a["status"]) for c, a in answered)
    tp, fn, fp, tn, asked = counts.values()
    score = f1(tp, tp + fp, tp + fn)
    parts.append(
        table(
            ["Trust", "Result"],
            [
                ["Abstention recall", ratio(tp, tp + fn)],
                ["Abstention precision", ratio(tp, tp + fp)],
                ["Abstention F1", "N/A" if score is None else f"{score:.3f}"],
                ["Declined an answerable question", ratio(fp, fp + tn + asked)],
                ["Asked back without need", ratio(asked, fp + tn + asked)],
                [
                    "Asked back when needed",
                    ratio(
                        sum(
                            a["status"] == "needs_clarification"
                            for c, a in answered
                            if c["status"] == "needs_clarification"
                        ),
                        sum(c["status"] == "needs_clarification" for c, _ in answered),
                    ),
                ],
            ],
        )
    )
    matrix = Counter((c["status"], a["status"]) for c, a in answered)
    parts.append(
        table(
            ["Expected / actual", *STATUSES],
            ([one, *(matrix[one, two] for two in STATUSES)] for one in STATUSES),
        )
    )

    searches = [(c, done[c["id"]]) for c in cases if c["category"] == "text"]
    ways: dict[str, Callable[[Case], list[str]]] = {
        "The app": lambda item: item["answer"]["matching_report_ids"] if item["answer"] else [],
        "Words only": lambda item: item["rankings"]["words"],
        "Meaning only": lambda item: item["rankings"]["meaning"],
        "Words and meaning": lambda item: item["rankings"]["both"],
    }
    rows = []
    for name, get in ways.items():
        scores = [
            retrieval_scores(get(item), set(case["relevant"]), set(case["disputed"]))
            for case, item in searches
        ]
        mean = {k: sum(s[k] for s in scores) / len(scores) for k in scores[0]} if scores else {}
        rows.append([name, *(f"{mean[k]:.3f}" if mean else "N/A" for k in
                     ("recall", "possible", "precision", "rank"))])  # fmt: skip
    parts.append(
        table(["Search", "Recall@10", "Highest possible", "Precision@10", "MRR"], rows)
        + f"\n\nText questions: {len(searches)}"
    )

    valid, quotes = map(sum, zip(*(citations(a, texts) for _, a in answered), strict=True))
    passages = sum(v["judged"] for v in verdicts.values())
    helpful = sum(v["helpful"] for v in verdicts.values())
    times = [done[c["id"]]["seconds"] for c, _ in answered]
    parts.append(
        table(
            ["Evidence and time", "Result"],
            [
                ["Quotes found word for word in the named report", ratio(valid, quotes)],
                ["Passages that help to answer (judge)", ratio(helpful, passages)],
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


def _operation(case: Case) -> str:
    """A list of one is the report with the extreme value, as in the reference."""
    intent = _intent(case)
    if intent.operation == "list" and intent.rank and intent.top == 1 and not intent.group_by:
        return "maximum" if intent.rank == "highest" else "minimum"
    return intent.operation


def _wanted(result: Case, case: Case) -> Case:
    return result | {"ranked": bool(case["intent"]["rank"])}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run", default="first", help="a name; a known one is continued")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    try:
        frozen = benchmark.check_frozen()
        directory = WORK / "runs" / f"{args.run}-{frozen['files'][benchmark.QUESTIONS][:8]}"
        directory.mkdir(parents=True, exist_ok=True)
        reports = load_reports(store.SOURCE)
        records = read_export(store.EXPORT.read_bytes(), reports)
        provider = from_env()
        cases = read_lines(benchmark.QUESTIONS)
        done = run_app(cases, directory / "answers.jsonl", provider)
        judge = Model.named("EVALUATOR_MODEL")
        judged = [
            (case, done[case["id"]]["answer"])
            for case in cases
            if case["category"] in ("text", "both") and done[case["id"]]["answer"]
        ]
        verdicts = {
            case["id"]: judge_answer(judge, case, answer)
            for case, answer in judged
            if described(answer)
        }
        texts = {report.id: report.text for report in reports}
        support = judge_records(judge, records, texts)
    except (OSError, ValueError, ProviderError, store.ArtifactError) as error:
        print(f"error: {error}", file=sys.stderr)  # kept answers and replies are used again
        return 1
    gold = benchmark.load_rows(reports)
    app = {r.id: reference.metadata(r) | reference.exported(records[r.id]) for r in reports}
    text = "\n\n".join(
        [
            f"App: {provider.identity}\n\nB: {frozen['benchmark_model']}\n\n"
            f"C: {frozen['evaluator_model']}\n\nJudge: {judge.identity}\n\n"
            f"Frozen at {frozen['frozen_at']}, questions {frozen['files'][benchmark.QUESTIONS]}",
            f"## Records\n\nValid records with exact quotes: {ratio(len(records), len(reports))}",
            extraction_report(gold, app, len(read_lines(benchmark.LABELS))),
            f"Values that their quote supports (judge): "
            f"{ratio(support['supported'], support['values'])}\n\n"
            f"Summaries without unsupported statements (judge): "
            f"{ratio(support['grounded'], support['summaries'])}",
            f"## Questions\n\n{question_report(cases, done, verdicts, app, texts)}",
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
