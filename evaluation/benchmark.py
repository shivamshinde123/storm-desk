"""Make the reference set with models B and C, and freeze it before the app is scored.

A reference counts only if both models reach it on their own. Code compares their labels and
calculates every number. What they do not agree on is quarantined and counted.
"""

import argparse
import atexit
import datetime as dt
import json
import logging
import math
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any, get_args

from backend.ingestion.load import load_reports
from backend.llm.openrouter import ProviderError
from backend.schemas.storm import DamagedAsset, EventType, SourceReport
from backend.store import SOURCE, bytes_hash, file_hash
from evaluation import reference
from evaluation.models import (
    WORK,
    FollowUps,
    Intent,
    LabelBatch,
    Labels,
    Meaning,
    Meanings,
    Model,
    Proposal,
    Proposals,
    RelevantBatch,
    allow,
    different,
    prompt,
    spent,
)
from evaluation.reference import UNSETTLED, Outcome, Row, Unsettled

log = logging.getLogger(__name__)
LABELS, QUESTIONS, QUARANTINE = "labels.jsonl", "questions.jsonl", "quarantine.jsonl"
FROZEN = "frozen.json"
# Every label as B reads it where the models disagree, and the same with C.
# ponytail: a result that only a mix of both could change is missed; that takes several disputes.
type Views = tuple[dict[str, Row], dict[str, Row]]
LABEL_BATCH, SCAN_BATCH, WORKERS = 10, 50, 2

# How many questions are kept, and how many B writes at a time. It writes more until enough pass.
ASK = {
    "calculation": (48, 20, "Each is a calculation. Vary the operation, the fact, the condition "
        "and the wording. Use one to three conditions. Some ask for hail or wind in the "
        "units of the rules, such as golf ball or knots."),
    "complete": (12, 12, "Each is a calculation of a total or an average of property_damage_usd, "
        "deaths or injuries, and insists on the exact or complete figure for every report, also "
        "those that do not state it. Vary the state, month, event type and wording."),
    "both": (28, 15, "Each combines a calculation and a description, such as which report or state "
        "has the highest value, and what happened or was damaged there."),
    "text": (30, 14, "Each needs the texts and not the facts: how something happened, who was "
        "affected, what people did, unusual objects, or causes. Base them on the sample below, but "
        "do not mention a report id, and do not copy its wording. Most name no place."),
    "unanswerable": (32, 14, "Each sounds reasonable for an underwriter, but no storm report could "
        "answer it. Vary the reason: insurance and claims, forecasts and future risk, population "
        "and prices, separate storms, other years or countries, people and companies."),
    "ambiguous": (16, 10, "Each uses a measure that can mean several things, such as worst or "
        "biggest, so that the app should ask back."),
}  # fmt: skip
FOCUS = (
    "counts and shares",
    "totals and averages of deaths, injuries or property damage",
    "the highest or lowest wind, hail, damage or casualties",
    "rankings by state, month, event type, tornado rating or damaged thing",
    "lists of reports, or the top few reports",
    "two or three conditions at once, such as a state, a period and a damaged thing",
)
ROUNDS = 8
TALKS = 10  # conversations that B continues at a time
FOLLOW_UPS, ASK_BACK = 32, 12


def _parallel[A, B](work: Callable[[A], B], items: Iterable[A]) -> list[B]:
    with ThreadPoolExecutor(WORKERS) as pool:
        return list(pool.map(work, items))


def _chunks[T](items: Sequence[T], size: int) -> list[Sequence[T]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def shown(report: SourceReport) -> str:
    return (
        f'<report id="{report.id}" state="{report.state}" county="{report.county}"'
        f' date="{report.date}">\n{report.text}\n</report>'
    )


# --- Labels ------------------------------------------------------------------------------


def _label(model: Model, batch: Sequence[SourceReport], hints: dict[str, str]) -> list[Labels]:
    """Label a few reports. A quote that a report does not contain is sent back once."""
    system = prompt("benchmark_labels")
    user = "\n\n".join(shown(report) for report in batch)
    if hints:
        user += (
            "\n\nAnother reader labelled some facts of these reports differently. Either of you "
            "can be wrong. Read these facts again with care, and return all labels again:\n"
        ) + "\n".join(f"- {key}: {text}" for key, text in hints.items())
    problem = ""
    for _ in range(2):
        reply = model.ask(system, user + problem, LabelBatch).reports
        counts = Counter(item.id for item in reply)
        found = {item.id: item for item in reply if counts[item.id] == 1}
        wrong = [f"{r.id} has {counts[r.id]} entries" for r in batch if r.id not in found] + [
            f"{r.id}, {name}: {quote!r} is not in the report"
            for r in batch
            if r.id in found
            for name, quote in reference.misquoted(found[r.id], r.text)
        ]
        if not wrong:
            break
        problem = "\n\nAn earlier attempt had these mistakes:\n" + "\n".join(wrong)
    return [found[report.id] for report in batch if report.id in found]


def _hint(row: Row, other: Row) -> str:
    """Tell one model what the other one found, without saying who is right."""
    parts = [
        f"{n} = {'no clear value' if other[n] is UNSETTLED else other[n]}"
        for n in reference.SCALARS
        if row[n] != other[n]
    ]
    for asset in reference.ASSETS:
        if row["damaged"][asset] != other["damaged"][asset]:
            verb = "not listed" if other["damaged"][asset] is False else "listed"
            parts.append(f"damaged: {asset} {verb}")
    return "the other reader has " + "; ".join(parts).replace("None", "null")


def make_labels(reports: Sequence[SourceReport], b: Model, c: Model) -> dict[str, Any]:
    """Return the settled labels, those agreed at first, and the last reading of each model."""
    texts = {report.id: report.text for report in reports}

    def both(batch: Sequence[SourceReport], hints: tuple[dict, dict] = ({}, {})) -> list[Labels]:
        return [*_label(b, batch, hints[0]), *_label(c, batch, hints[1])]

    def rows(batches: list[list[Labels]]) -> dict[str, list[Row]]:
        result: dict[str, list[Row]] = {}
        for item in (labels for batch in batches for labels in batch):
            result.setdefault(item.id, []).append(reference.values(item, texts[item.id]))
        return {key: pair for key, pair in result.items() if len(pair) == 2}

    first = rows(_parallel(both, _chunks(reports, LABEL_BATCH)))
    log.info("labelled %d reports", len(first))
    agreed = {key: reference.agree(*pair) for key, pair in first.items()}
    open_ = [r for r in reports if r.id in first and reference.disputed(agreed[r.id])]

    def again(batch: Sequence[SourceReport]) -> list[Labels]:
        pairs = {r.id: first[r.id] for r in batch}
        return both(
            batch,
            (
                {key: _hint(one, two) for key, (one, two) in pairs.items()},
                {key: _hint(two, one) for key, (one, two) in pairs.items()},
            ),
        )

    second = rows(_parallel(again, _chunks(open_, LABEL_BATCH)))
    log.info("labelled %d reports again after a disagreement", len(second))
    again_agreed = {key: reference.agree(*pair) for key, pair in second.items()}
    settled = {k: reference.repaired(row, again_agreed.get(k, row)) for k, row in agreed.items()}
    return {"settled": settled, "first": agreed, "read": first | second}


# --- Questions ---------------------------------------------------------------------------


def meaning_prompt(reports: Sequence[SourceReport]) -> str:
    dates = [report.date for report in reports]
    return (
        prompt("benchmark_meaning")
        .replace("{first}", str(min(dates)))
        .replace("{last}", str(max(dates)))
        .replace("{events}", ", ".join(get_args(EventType)))
        .replace("{assets}", ", ".join(get_args(DamagedAsset)))
        .replace("{states}", ", ".join(sorted({report.state for report in reports})))
    )


def _scan(
    model: Model, questions: Sequence[str], reports: Sequence[SourceReport]
) -> list[set[str]]:
    """Return the reports that answer each question, after reading all of them."""
    numbered = "\n".join(f"{n}. {text}" for n, text in enumerate(questions, 1))
    texts = {report.id: " ".join(report.text.split()) for report in reports}

    def read(batch: Sequence[SourceReport]) -> RelevantBatch:
        user = f"Questions:\n{numbered}\n\n" + "\n\n".join(map(shown, batch))
        return model.ask(prompt("benchmark_relevance"), user, RelevantBatch)

    result: list[set[str]] = [set() for _ in questions]
    for found in _parallel(read, _chunks(reports, SCAN_BATCH)):
        for item in found.relevant:
            if 1 <= item.question <= len(questions) and (
                " ".join(item.quote.split()) in texts.get(item.report_id, "\0")
            ):
                result[item.question - 1].add(item.report_id)
    return result


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    return value.isoformat() if isinstance(value, dt.date | dt.time) else value


def outcome_json(outcome: Outcome) -> dict[str, Any]:
    return {
        "value": _plain(outcome.value),
        "groups": {name: _plain(value) for name, value in outcome.groups.items()},
        "matching": sorted(outcome.matching),
        "used": sorted(outcome.used),
        "missing": outcome.missing,
        "undetermined": outcome.undetermined,
        "listed": {key: _plain(value) for key, value in outcome.listed.items()},
    }


def _insists(meaning: Meaning) -> bool:
    """A total, average or share can be incomplete. The highest known value is just that."""
    adds = meaning.intent and meaning.intent.operation in ("sum", "average", "percentage")
    return bool(adds and meaning.insists_on_complete)


def _agreed_result(one: Meaning, two: Meaning, views: Views) -> tuple[Intent, Outcome]:
    """Return the result of a question, or raise ValueError or Unsettled with the reason.

    It must be the same for both readings of the question and with the labels of either model.
    """
    if not one.intent or not two.intent:
        raise ValueError("one model gave no calculation")
    if any(reference.needs_denials(meaning.intent) for meaning in (one, two)):
        raise ValueError("the labels do not tell which reports deny damage")
    of_one, of_two = (
        [reference.calculate(meaning.intent, rows) for rows in views] for meaning in (one, two)
    )
    if any(not reference.same(x, y) or x.listed != y.listed for x, y in (of_one, of_two)):
        raise ValueError("the result depends on a label that the models dispute")
    results = [of_one[0], of_two[0]]
    if not reference.same(*results):
        raise ValueError("the two readings give different results")
    if not results[0].matching:
        raise ValueError("no report matches")
    if _insists(one) != _insists(two):
        raise ValueError("the models disagree on whether the question insists on completeness")
    gaps = {(result.missing, result.undetermined) for result in (*of_one, *of_two)}
    if _insists(one) and len(gaps) > 1:
        raise ValueError("the two readings cover different reports")
    return one.intent, results[0]


def _calculated(question: str, one: Meaning, two: Meaning, views: Views) -> dict[str, Any]:
    intent, outcome = _agreed_result(one, two, views)
    known = outcome.value is not None or outcome.groups
    partial = _insists(one) and known and (outcome.missing or outcome.undetermined)
    status = "partially_answerable" if partial else "answerable" if known else "unanswerable"
    return {
        "question": question,
        "status": status,
        "intent": intent.model_dump(),
        "intent_c": two.intent.model_dump(),  # the same result, maybe in other words
        "result": outcome_json(outcome),
    }


def make_questions(
    reports: Sequence[SourceReport], views: Views, b: Model, c: Model, used: Sequence[dict] = ()
) -> tuple[list[dict], list[dict]]:
    """Return the accepted questions and the rejected ones with a reason.

    B writes until enough pass. It sees what exists, also the `used` questions of earlier sets.
    """
    about = meaning_prompt(reports)
    write = prompt("benchmark_generation").replace("{meaning}", about)
    read = prompt("benchmark_audit").replace("{meaning}", about)
    accepted: list[dict] = []
    rejected: list[dict] = []
    known = [(case["category"], case["question"]) for case in used]

    def missing(category: str) -> int:
        return ASK[category][0] - sum(case["category"] == category for case in accepted)

    for turn in range(ROUNDS):
        proposals: list[tuple[str, Proposal]] = []
        for category, (_, count, task) in ASK.items():
            if missing(category) <= 0:
                continue
            user = f"Write {count} different questions. {task}"
            if category == "calculation":
                user += f" This time, most of them ask for {FOCUS[turn % len(FOCUS)]}."
            if category == "text":
                sample = "\n\n".join(shown(report) for report in reports[turn * 3 % 10 :: 10])
                user += f"\n\nSample of the reports:\n{sample}"
            if earlier := [text for kind, text in known if kind == category]:
                user += "\n\nThese questions exist. Write other ones, not the same in new words:\n"
                user += "\n".join(f"- {text}" for text in earlier)
            found = b.ask(write, user, Proposals).questions[:count]
            proposals += [(category, proposal) for proposal in found]
        if not proposals:
            break
        texts = [proposal.question for _, proposal in proposals]
        audits: list[Meaning | None] = []
        for batch in _chunks(texts, 10):
            numbered = "\n".join(f"{n}. {text}" for n, text in enumerate(batch, 1))
            found = c.ask(read, numbered, Meanings).meanings
            audits += found if len(found) == len(batch) else [None] * len(batch)

        scanned = [n for n, (kind, _) in enumerate(proposals) if kind in ("text", "unanswerable")]
        relevant = {}
        if scanned:
            scans = [_scan(model, [texts[n] for n in scanned], reports) for model in (b, c)]
            relevant = {n: (one, two) for n, one, two in zip(scanned, *scans, strict=True)}

        for n, ((category, proposal), audit) in enumerate(zip(proposals, audits, strict=True)):
            case = {"category": category, "question": proposal.question}
            try:
                if audit is None:
                    raise ValueError("the auditor skipped a question of this group")
                if proposal.question.casefold() in {text.casefold() for _, text in known}:
                    raise ValueError("repeated question")
                case |= _check(category, proposal, audit, views, relevant.get(n))
            except (Unsettled, ValueError, ArithmeticError, TypeError) as error:
                reason = f"unsettled label: {error}" if isinstance(error, Unsettled) else str(error)
                rejected.append(case | {"reason": reason})
                continue
            finally:
                known.append((category, proposal.question))
            if missing(category) > 0:
                accepted.append(case | {"id": f"{category[:4].upper()}-{len(known):03}"})
            else:
                rejected.append(case | {"reason": "accepted, but the category is full"})
        kept = Counter(case["category"] for case in accepted)
        log.info("round %d: kept %s", turn + 1, dict(kept))
    return accepted, rejected


def _check(
    category: str,
    proposal: Proposal,
    audit: Meaning,
    views: Views,
    relevant: tuple[set[str], set[str]] | None,
) -> dict[str, Any]:
    """Return the reference of one question, or raise with the reason against it."""
    if category in ("calculation", "complete", "both"):
        kind = "both" if category == "both" else "calculation"
        if audit.kind != kind:
            raise ValueError(f"the auditor reads it as {audit.kind}")
        return _calculated(proposal.question, proposal.meaning, audit, views)
    if category == "ambiguous":
        if audit.kind != "ambiguous":
            raise ValueError(f"the auditor reads it as {audit.kind}")
        return {"status": "needs_clarification"}
    one, two = relevant or (set(), set())
    if category == "unanswerable":
        if one or two:
            raise ValueError(f"{len(one | two)} reports may answer it")
        if audit.kind not in ("unanswerable", "text"):
            raise ValueError(f"the auditor reads it as {audit.kind}")
        return {"status": "unanswerable"}
    if audit.kind != "text":
        raise ValueError(f"the auditor reads it as {audit.kind}")
    if not one & two:
        raise ValueError("no report that both models find relevant")
    return {
        "status": "answerable",
        "relevant": sorted(one & two),
        "disputed": sorted(one ^ two),
    }


# --- Follow-ups --------------------------------------------------------------------------


def _told(case: dict) -> str:
    result = case["result"]
    found = result["groups"] or result["value"]
    ids = ", ".join(result["used"][:8])
    return f"User: {case['question']}\nApp: {json.dumps(found)} (reports: {ids})"


def make_follow_ups(
    questions: Sequence[dict], reports: Sequence[SourceReport], views: Views,
    b: Model, c: Model,
) -> tuple[list[dict], list[dict]]:  # fmt: skip
    about = meaning_prompt(reports)
    write = prompt("benchmark_generation").replace("{meaning}", about)
    read = prompt("benchmark_audit").replace("{meaning}", about)
    talks = [q for q in questions if q["category"] == "calculation"]
    accepted: list[dict] = []
    rejected: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for group in _chunks(talks, TALKS):
        _continue(group, (write, read), views, b, c, accepted, rejected, seen)
    return accepted, rejected


def _continue(
    talks: Sequence[dict], prompts: tuple[str, str], views: Views, b: Model, c: Model,
    accepted: list[dict], rejected: list[dict], seen: set[tuple[str, str]],
) -> None:  # fmt: skip
    """Add the follow-ups to a few conversations, until there are enough of a category."""
    write, read = prompts
    told = "\n\n".join(f"Conversation {n}\n{_told(case)}" for n, case in enumerate(talks, 1))
    tasks = {
        "clear": f"Write two follow-ups to each conversation, {2 * len(talks)} in total. Each is "
        "short, makes no sense without the conversation, and has one clear meaning that is a "
        "calculation: another state, period, event or fact, one more condition, or a question "
        "about the group in the answer. Its meaning is that of the complete question.",
        "ask_back": "Write one follow-up to each conversation that even a careful person could not "
        "understand with certainty, because it fits several things in the conversation equally. "
        "Its kind is ambiguous.",
    }
    for category, task in tasks.items():
        limit = FOLLOW_UPS if category == "clear" else ASK_BACK
        if sum(other["category"] == category for other in accepted) >= limit:
            continue
        found = b.ask(write, f"{task}\n\n{told}", FollowUps).follow_ups
        rejected += [
            {"category": category, "question": item.follow_up, "reason": "no such conversation"}
            for item in found
            if not 1 <= item.conversation <= len(talks)
        ]
        found = [item for item in found if 1 <= item.conversation <= len(talks)]
        for batch in _chunks(found, 8):
            user = "Each item is the last message of a conversation.\n\n" + "\n\n".join(
                f"{n}. {_told(talks[item.conversation - 1])}\nUser: {item.follow_up}"
                for n, item in enumerate(batch, 1)
            )
            audits = c.ask(read, user, Meanings).meanings
            if len(audits) != len(batch):
                rejected += [
                    {"category": category, "question": item.follow_up, "reason": "not audited"}
                    for item in batch
                ]
                continue
            for item, audit in zip(batch, audits, strict=True):
                first = talks[item.conversation - 1]
                case = {"category": category, "first": first["id"], "question": item.follow_up}
                try:
                    if (first["id"], item.follow_up.casefold()) in seen:
                        raise ValueError("repeated follow-up")
                    seen.add((first["id"], item.follow_up.casefold()))
                    if category == "ask_back":
                        if audit.kind != "ambiguous":
                            raise ValueError(f"the auditor reads it as {audit.kind}")
                        case |= {"status": "needs_clarification"}
                    else:
                        if audit.kind != "calculation":
                            raise ValueError(f"the auditor reads it as {audit.kind}")
                        case |= _calculated(item.follow_up, item.meaning, audit, views)
                except (Unsettled, ValueError, ArithmeticError, TypeError) as error:
                    rejected.append(case | {"reason": f"{type(error).__name__}: {error}"})
                    continue
                kept = [other for other in accepted if other["category"] == category]
                if len(kept) < limit:
                    accepted.append(case | {"id": f"FOLL-{len(accepted) + 1:03}"})
                else:
                    rejected.append(case | {"reason": "accepted, but the category is full"})


# --- Files -------------------------------------------------------------------------------


def _write(name: str, items: Iterable[dict]) -> None:
    lines = (json.dumps(item, ensure_ascii=False) + "\n" for item in items)
    (WORK / name).write_text("".join(lines), "utf-8")


def read_lines(name: str) -> list[dict]:
    return [json.loads(line) for line in (WORK / name).read_text("utf-8").splitlines()]


def label_json(report_id: str, row: Row, first: Row, read: Sequence[Row]) -> dict[str, Any]:
    """Keep the agreed labels, and what each model says where they differ."""
    return {
        "id": report_id,
        "values": {n: _plain(row[n]) for n in reference.SCALARS if row[n] is not UNSETTLED},
        "damaged": {a: v for a, v in row["damaged"].items() if v is not UNSETTLED},
        "disputed": reference.disputed(row),
        "disputed_at_first": reference.disputed(first),
        "read": [
            {
                "values": {
                    n: _plain(one[n])
                    for n in reference.SCALARS
                    if row[n] is UNSETTLED and one[n] is not UNSETTLED
                },
                "damaged": {
                    a: one["damaged"][a]
                    for a, v in row["damaged"].items()
                    if v is UNSETTLED and one["damaged"][a] is not UNSETTLED
                },
            }
            for one in read
        ],
    }


def load_rows(reports: Sequence[SourceReport], model: int | None = None) -> dict[str, Row]:
    """Read the labels back. A report that was not labelled is unsettled.

    With `model`, 0 for B or 1 for C, its reading fills in what the two dispute.
    """
    labels = {item["id"]: item for item in read_lines(LABELS)}
    empty: dict[str, Any] = {"values": {}, "damaged": {}, "read": [{}, {}]}
    rows = {}
    for report in reports:
        item = labels.get(report.id, empty)
        own = {} if model is None else item["read"][model]
        values = item["values"] | own.get("values", {})
        damaged = item["damaged"] | own.get("damaged", {})
        row = reference.metadata(report)
        for name in reference.SCALARS:
            value = values.get(name, UNSETTLED)
            row[name] = reference.number(value) if isinstance(value, float) else value
        row["damaged"] = {a: damaged.get(a, UNSETTLED) for a in reference.ASSETS}
        rows[report.id] = row
    return rows


def set_aside() -> list[dict]:
    """Move a frozen set to its own folder, and return the questions of all earlier sets."""
    if (WORK / FROZEN).exists():
        name = check_frozen()["files"][QUESTIONS][:8]
        folder = WORK / f"set-{name}"
        folder.mkdir(exist_ok=True)
        for file in (QUESTIONS, QUARANTINE, FROZEN):  # the last one ends it
            (WORK / file).replace(folder / file)
    return [
        json.loads(line)
        for path in sorted(WORK.glob(f"set-*/{QUESTIONS}"))
        for line in path.read_text("utf-8").splitlines()
    ]


def check_frozen() -> dict[str, Any]:
    """Return the manifest, or raise ValueError if a reference is missing or changed."""
    if not (WORK / FROZEN).exists():
        raise ValueError(
            f"there is no test set in {WORK}. Build one first:"
            " uv run --env-file .env python -m evaluation.benchmark --credits 4"
        )
    frozen = json.loads((WORK / FROZEN).read_text("utf-8"))
    for name, expected in frozen["files"].items():
        if not (WORK / name).exists():
            raise ValueError(
                f"{WORK / name} of the test set is missing. Restore it, or move {WORK} aside"
                " and build a new test set"
            )
        if file_hash(WORK / name) != expected:
            raise ValueError(f"{name} changed after the benchmark was frozen")
    if file_hash(SOURCE) != frozen["source_sha256"]:
        raise ValueError("the benchmark was made from another CSV")
    return frozen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sample", type=int, help="only the first reports, to try the models")
    parser.add_argument("--credits", type=float, required=True, help="dollars that may be spent")
    parser.add_argument(
        "--new-questions",
        action="store_true",
        help="keep the labels, set the frozen questions aside and write other ones",
    )
    args = parser.parse_args(argv)
    if not 0 < args.credits < math.inf:  # also refuses nan
        parser.error("--credits must be above 0: every request pays")
    if args.sample is not None and args.sample < 1:
        parser.error("--sample must be at least 1")
    if args.sample and args.new_questions:
        parser.error("--sample only labels, so it cannot write new questions")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if args.new_questions and not (WORK / LABELS).exists():
        parser.error("there are no labels yet: run it once without --new-questions")
    if (WORK / FROZEN).exists() and not args.new_questions:
        print("The benchmark is frozen. Use --new-questions to write other questions.")
        return 1
    try:
        b, c = Model.named("BENCHMARK_MODEL"), Model.named("EVALUATOR_MODEL")
        different(b, c)
        allow(args.credits, b, c)
        atexit.register(lambda: print(f"Spent: ${spent(b, c):.4f}", file=sys.stderr))
        reports = load_reports(SOURCE)[: args.sample]
        if args.new_questions:
            used, labelled = set_aside(), len(read_lines(LABELS))
        else:
            labels, used = make_labels(reports, b, c), []
            WORK.mkdir(parents=True, exist_ok=True)
            settled, first, read = labels["settled"], labels["first"], labels["read"]
            lines = (label_json(key, row, first[key], read[key]) for key, row in settled.items())
            _write(LABELS, lines)
            labelled = len(settled)
        if args.sample:
            print(f"{labelled} reports labelled in {WORK / LABELS}")
            return 0
        views = load_rows(reports, 0), load_rows(reports, 1)
        questions, rejected = make_questions(reports, views, b, c, used)
        follow_ups, more = make_follow_ups(questions, reports, views, b, c)
        kept = Counter(case["category"] for case in [*questions, *follow_ups])
        if empty := {*ASK, "clear", "ask_back"} - kept.keys():
            raise ValueError(f"no question was accepted for {', '.join(sorted(empty))}")
    except (ProviderError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)  # the replies so far are kept
        return 1
    _write(QUESTIONS, [*questions, *follow_ups])
    _write(QUARANTINE, [*rejected, *more])
    frozen = {
        "frozen_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "benchmark_model": b.identity,
        "evaluator_model": c.identity,
        "source_sha256": file_hash(SOURCE),
        "prompts": {
            path.name: bytes_hash(path.read_bytes())[:16]
            for path in sorted(Path("prompts").glob("benchmark_*.md"))
        },
        "questions": dict(kept),
        "rejected": dict(Counter(case["category"] for case in [*rejected, *more])),
        "files": {name: file_hash(WORK / name) for name in (LABELS, QUESTIONS, QUARANTINE)},
    }
    (WORK / FROZEN).write_text(json.dumps(frozen, indent=2), "utf-8")
    print(f"Frozen: {labelled} reports, {len(questions)} questions and {len(follow_ups)} more")
    return 0


if __name__ == "__main__":
    sys.exit(main())
