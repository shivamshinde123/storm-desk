"""Extract one report at a time with bounded repair and resumable checkpoints.

Pilot: uv run python -m backend.ingestion.extract [REPORT_ID ...]
"""

import argparse
import hashlib
import json
import os
import sys
import time
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, NamedTuple, Protocol
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, ValidationError

from backend.ingestion import normalize
from backend.ingestion.load import load_reports
from backend.llm.ollama import Message, ProviderError
from backend.llm.provider import for_extraction
from backend.schemas.extraction import (
    AssetCandidate,
    ExtractionResult,
    FieldResult,
    Identity,
    RawExtraction,
)
from backend.schemas.storm import SourceReport, StormRecord, validate_against_source

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "data" / "storm_reports.csv"
CHECKPOINTS = ROOT / "data" / "generated" / "extractions"
MAX_ATTEMPTS = 3  # the first call and at most two corrections
MAX_REVIEWS = 2  # the second reading and at most one correction of it
MAX_PROBLEMS = 10  # per correction, so that it fits the model context

PROMPT = (ROOT / "prompts" / "extraction.md").read_text(encoding="utf-8")
REVIEW = (ROOT / "prompts" / "extraction_review.md").read_text(encoding="utf-8")
SCHEMA = RawExtraction.model_json_schema()
# Content hashes, so that an edit cannot keep an old version by mistake.
PROMPT_VERSION = hashlib.sha256((PROMPT + REVIEW).encode()).hexdigest()[:16]
SCHEMA_VERSION = hashlib.sha256(json.dumps(SCHEMA, sort_keys=True).encode()).hexdigest()[:16]

# The representative cases in PROJECT_SPEC.md §2.3, plus a multi-rating tornado and a report
# with several dollar amounts.
PILOT_IDS = (
    "SD-0001",
    "SD-0002",
    "SD-0033",
    "SD-0044",
    "SD-0056",
    "SD-0086",
    "SD-0117",
    "SD-0281",
)


class Provider(Protocol):
    identity: str
    embedding_model: str  # as configured, or empty
    embedding: str | None  # its identity, or None if it is missing or cannot be used

    def chat(self, messages: list[Message], schema: dict[str, Any]) -> str: ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


# --- Assessing one reply -----------------------------------------------------------------


class _Assessment(NamedTuple):
    raw: RawExtraction | None
    repairs: list[str]
    fields: dict[str, FieldResult]
    record: StormRecord | None
    remaining: str | None


# The raw fields behind each result field. A correction returns only the ones still open, so
# it cannot lose a field that already passed, and it needs far less slow local generation.
_RAW_FIELDS = {
    "event_type": ("event_quote", "event_type"),
    "deaths": ("deaths",),
    "injuries": ("injuries",),
    "property_damage_usd": ("property_damage",),
    "hail_size_in": ("hail",),
    "wind_speed_mph": ("wind",),
    "tornado_rating": ("tornado_rating",),
    "damaged": ("damaged", "no_damage_quote"),
    "summary": ("summary",),
}


def _read(
    report: SourceReport, reply: str, earlier: RawExtraction | None, fields: list[str]
) -> RawExtraction:
    """Parse a reply, merging a correction into the earlier one. Raise ValueError if unusable."""
    data = json.loads(reply)
    if not isinstance(data, dict):
        raise ValueError("response: expected a JSON object")
    if data.get("id") != report.id:
        # Nothing in a reply about another report can be trusted for this one.
        raise ValueError(f"id: expected {report.id!r}, got {data.get('id')!r}")
    if earlier:
        data = earlier.model_dump() | {name: data[name] for name in fields if name in data}
    try:
        return RawExtraction.model_validate(data)
    except ValidationError as error:
        problems = (f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors())
        raise ValueError("; ".join(problems)) from error


def _assess(report: SourceReport, raw: RawExtraction) -> _Assessment:
    text = report.text
    damaged, assets = normalize.normalize_damaged(text, raw.damaged, raw.no_damage_quote)
    fields = {
        "event_type": normalize.normalize_event(text, raw.event_type, raw.event_quote),
        "deaths": normalize.normalize_count(text, raw.deaths, "deaths"),
        "injuries": normalize.normalize_count(text, raw.injuries, "injuries"),
        "property_damage_usd": normalize.normalize_money(text, raw.property_damage),
        "hail_size_in": normalize.normalize_maximum(text, raw.hail, "hail"),
        "wind_speed_mph": normalize.normalize_maximum(text, raw.wind, "wind"),
        "tornado_rating": normalize.normalize_rating(text, raw.tornado_rating),
        "damaged": damaged,
        "summary": normalize.normalize_summary(text, raw.summary),
    }
    repairs = [f"{name}: {problem}" for name, field in fields.items() for problem in field.repairs]

    # Residual wording: the model's valid excerpts, then evidence that no exported value holds.
    residual = [s for s in raw.remaining_spans if not normalize.quote_problem(text, s)]
    if len(residual) < len(raw.remaining_spans):
        dropped = len(raw.remaining_spans) - len(residual)
        fields["remaining_information"] = FieldResult(
            status="partial" if residual else "failed",
            notes=[f"dropped {dropped} excerpt(s) that the narrative does not contain"],
        )
    residual += [
        reading.quote
        for field in fields.values()
        for reading in field.candidates
        if reading.status != "rejected" and reading.quote != field.quote
    ]
    if damaged.quote:
        residual.append(damaged.quote)
    record = _record(report, fields, assets)
    return _Assessment(raw, repairs, fields, record, "\n".join(dict.fromkeys(residual)) or None)


def _record(
    report: SourceReport, fields: dict[str, FieldResult], assets: list[AssetCandidate]
) -> StormRecord | None:
    summary = fields["summary"].value
    if summary is None:
        return None
    data: dict[str, Any] = {
        "id": report.id,
        "damaged": [{"value": a.category, "quote": a.quote} for a in assets],
        "summary": summary,
    }
    for name in StormRecord.model_fields.keys() - data.keys():
        field = fields[name]
        known = field.status == "known"
        value = field.value
        if name in ("property_damage_usd", "hail_size_in", "wind_speed_mph") and known:
            value = float(value)  # the only lossy step; `fields` keeps the exact Decimal
        data[name] = {"value": value if known else None, "quote": field.quote if known else None}
    record = StormRecord.model_validate(data)
    validate_against_source(record, report)
    return record


def _status(assessment: _Assessment) -> str:
    if assessment.record is None:
        return "failed"
    if any(
        f.status in ("ambiguous", "unsupported_normalization", "partial", "failed")
        for f in assessment.fields.values()
    ):
        return "partial"
    if any(f.review for f in assessment.fields.values()):
        return "review_required"
    return "validated"


# --- Checkpoints -------------------------------------------------------------------------


class _Checkpoint(BaseModel):
    """Only `identity` and `replies` are read back. `result` is for people to inspect.

    Each reply is kept with a hash of its request, so it only ever answers the same request again.
    Replies are assessed again on every run, so an edited, partial or outdated result cannot
    be reused. A changed normalization rule asks the model again only where a request differs.
    """

    model_config = ConfigDict(extra="ignore")
    identity: Identity
    replies: list[tuple[str, str]]


def _path(directory: Path, identity: Identity) -> Path:
    key = hashlib.sha256(identity.model_dump_json().encode()).hexdigest()[:16]
    return directory / f"{quote(identity.report_id, safe='')}.{key}.json"


def _load_replies(path: Path, identity: Identity) -> list[tuple[str, str]]:
    try:
        checkpoint = _Checkpoint.model_validate_json(path.read_bytes())
    except (FileNotFoundError, ValidationError):  # absent, truncated or malformed
        return []
    return checkpoint.replies if checkpoint.identity == identity else []


def _replace_checkpoint(temporary: Path, path: Path) -> None:
    # Concurrent readers or writers can briefly hold the destination open on Windows.
    for delay in (0.025, 0.05, 0.1):
        try:
            os.replace(temporary, path)
            return
        except PermissionError as error:
            if getattr(error, "winerror", None) not in (5, 32):
                raise
            time.sleep(delay)
    os.replace(temporary, path)


def _save(
    path: Path,
    identity: Identity,
    replies: list[tuple[str, str]],
    result: ExtractionResult | None,
) -> None:
    content = {
        "identity": identity.model_dump(),
        "replies": replies,
        "result": result and result.model_dump(mode="json"),  # null until extraction finishes
    }
    write_atomic(path, json.dumps(content, ensure_ascii=False, indent=1).encode())


def write_atomic(path: Path, data: bytes) -> None:
    """Replace a file so that a reader or an interruption sees the old or the new one whole."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as file:
            temporary = Path(file.name)
            file.write(data)
        _replace_checkpoint(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


# --- Running -----------------------------------------------------------------------------


def _rank(assessment: _Assessment) -> tuple[bool, int]:
    return assessment.record is None, len(assessment.repairs)


def _correction(
    opening: list[Message],
    reply: str,
    raw: RawExtraction | None,
    open_fields: list[str],
    problems: list[str],
) -> tuple[list[Message], dict[str, Any]]:
    """Ask for the open fields only, or for the whole object if no reply was usable yet."""
    schema, wanted = SCHEMA, "the complete corrected JSON object"
    if raw:
        reply = raw.model_dump_json()
        names = ["id", *open_fields]
        schema = SCHEMA | {
            "properties": {name: SCHEMA["properties"][name] for name in names},
            "required": names,
        }
        wanted = f"a JSON object with only {', '.join(names)}"
    request = (
        "Deterministic checks found these problems:\n"
        + "".join(f"- {problem}\n" for problem in problems[:MAX_PROBLEMS])
        + f"Return {wanted} for the same report. Copy quotes exactly from the narrative. "
        "Remove a candidate that the narrative does not support. Do not invent a value to "
        "satisfy a check."
    )
    messages = [
        *opening,
        {"role": "assistant", "content": reply},
        {"role": "user", "content": request},
    ]
    return messages, schema


def _second_reading(report: SourceReport, best: _Assessment) -> str:
    """Ask for a check of the record. Doubts are pointed out, and never change a value."""
    request = f"The record so far:\n{best.raw.model_dump_json()}\n\n{REVIEW}"
    if hints := normalize.doubts(report.text, best.raw):
        request += (
            "\nA search for words found these points. Often the record is right, because the "
            "narrative only mentions the thing. Check each one:\n"
        ) + "".join(f"- {hint}\n" for hint in hints)
    return request


def _keep_damage(raw: RawExtraction, first: StormRecord | None) -> RawExtraction:
    """Put back damage that a second reading left out although its quote shows it.

    An entry that moved to another category with its quote is not put back.
    """
    items = [*raw.damaged]
    for old in first.damaged if first else []:
        moved = any(
            old.value == new.category or old.quote in new.quote or new.quote in old.quote
            for new in raw.damaged
        )
        if not moved and normalize.shows_damage(old.value, old.quote):
            items.append(AssetCandidate(quote=old.quote, category=old.value))
    return raw.model_copy(update={"damaged": items})


def extract_report(
    report: SourceReport, provider: Provider, checkpoints: Path = CHECKPOINTS
) -> ExtractionResult:
    """Return the best outcome for one report, or raise ProviderError if inference fails."""
    identity = Identity(
        report_id=report.id,
        source_hash=hashlib.sha256(report.text.encode()).hexdigest(),
        model=provider.identity,
        prompt_version=PROMPT_VERSION,
        schema_version=SCHEMA_VERSION,
    )
    path = _path(checkpoints, identity)
    stored = _load_replies(path, identity)
    replies: list[tuple[str, str]] = []  # those of this run, in order
    opening = [
        {"role": "system", "content": PROMPT},
        {"role": "user", "content": f'<report id="{report.id}">\n{report.text}\n</report>'},
    ]

    def ask(messages: list[Message], schema: dict[str, Any]) -> str:
        """Take the stored reply to this request, or ask the model and store its reply."""
        request = hashlib.sha256(json.dumps([messages, schema]).encode()).hexdigest()[:16]
        # A changed rule can skip a request, so look beyond the next reply.
        if found := next((item for item in stored if item[0] == request), None):
            stored.remove(found)
            replies.append(found)
        else:
            replies.append((request, provider.chat(messages, schema)))
            _save(path, identity, [*replies, *stored], None)
        return replies[-1][1]

    def attempts(
        messages: list[Message], limit: int, best: _Assessment | None
    ) -> tuple[_Assessment | None, list[str]]:
        """Ask at most `limit` times, until nothing is left to correct."""
        start, schema, first = messages, SCHEMA, best
        raw: RawExtraction | None = None
        open_fields: list[str] = []
        problems: list[str] = []
        for _ in range(limit):
            reply = ask(messages, schema)
            try:
                raw = _read(report, reply, raw, open_fields)
            except ValueError as error:
                problems = [str(error)]
            else:
                if first:
                    raw = _keep_damage(raw, first.record)
                assessment = _assess(report, raw)
                problems = assessment.repairs
                open_fields = [
                    name
                    for field, names in _RAW_FIELDS.items()
                    if assessment.fields[field].repairs
                    for name in names
                ]
                # Prefer a usable record, then the fewest open problems, then the latest reply.
                if best is None or _rank(assessment) <= _rank(best):
                    best = assessment
            if not problems:
                break
            messages, schema = _correction(start, reply, raw, open_fields, problems)
        return best, problems

    best, problems = attempts(opening, MAX_ATTEMPTS, None)
    if best is None:
        best = _Assessment(None, problems, {}, None, None)
    else:
        second = {"role": "user", "content": _second_reading(report, best)}
        best, _ = attempts([*opening, second], MAX_REVIEWS, best)
    result = ExtractionResult(
        identity=identity,
        status=_status(best),
        record=best.record,
        fields=best.fields,
        remaining_information=best.remaining,
        attempts=len(replies),
        errors=best.repairs,
    )
    _save(path, identity, replies, result)
    return result


class Run(NamedTuple):
    report_id: str
    seconds: float
    result: ExtractionResult | None  # None when inference failed, so the report is pending
    error: str | None


def run_reports(
    reports: Iterable[SourceReport], provider: Provider, checkpoints: Path = CHECKPOINTS
) -> Iterator[Run]:
    """Extract reports in order. A provider failure leaves that report pending for a rerun."""
    for report in reports:
        start = time.perf_counter()
        result, error = None, None
        try:
            result = extract_report(report, provider, checkpoints)
        except ProviderError as failure:
            error = str(failure)
        yield Run(report.id, time.perf_counter() - start, result, error)


def describe(run: Run) -> dict[str, Any]:
    """Return the progress line for one report."""
    line: dict[str, Any] = {"id": run.report_id, "seconds": round(run.seconds, 1)}
    if run.result is None:
        return line | {"status": "pending", "error": run.error}
    return line | {
        "status": run.result.status,
        "attempts": run.result.attempts,
        "fields": {n: f.status for n, f in run.result.fields.items()},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract selected reports.")
    parser.add_argument("ids", nargs="*", default=PILOT_IDS, metavar="REPORT_ID")
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--checkpoints", type=Path, default=CHECKPOINTS)
    args = parser.parse_args(argv)

    reports = {report.id: report for report in load_reports(args.source)}
    if unknown := [i for i in args.ids if i not in reports]:
        parser.error(f"unknown report IDs: {', '.join(unknown)}")
    try:
        provider = for_extraction()
    except ProviderError as error:
        parser.error(str(error))

    incomplete = False
    for run in run_reports((reports[i] for i in args.ids), provider, args.checkpoints):
        line = describe(run)
        incomplete |= line["status"] in ("pending", "failed")
        print(json.dumps(line), flush=True)
    print(json.dumps({"spent": round(getattr(provider, "spent", 0.0), 4)}))
    return int(incomplete)


if __name__ == "__main__":
    sys.exit(main())
