"""Write a local page on which a person checks a random sample of the records.

uv run python -m evaluation.hand_check

The page keeps the marks in the browser and saves them as a CSV file. It sends nothing anywhere.
"""

import html
import json
import random
import sys
from collections.abc import Iterable

from backend import store
from backend.ingestion.load import load_reports
from backend.ingestion.prepare import read_export
from backend.schemas.storm import Extracted, SourceReport, StormRecord
from evaluation.models import WORK

SAMPLE, SEED = 30, 38
PAGE = WORK / "hand-check.html"
NAMES = {
    "event_type": "Event type",
    "deaths": "Deaths",
    "injuries": "Injuries",
    "property_damage_usd": "Property damage, dollars",
    "hail_size_in": "Largest hail, inches",
    "wind_speed_mph": "Highest wind, mph",
    "tornado_rating": "Tornado rating",
}
HEAD = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Check 30 storm records</title>
<style>
body{font:16px/1.5 system-ui,sans-serif;color:#1c1c1c;
max-width:60rem;margin:2rem auto;padding:0 1rem}
section{border-top:1px solid #bbb;padding:1rem 0}
.text{background:#f5f5f2;padding:1rem;border-radius:6px;white-space:pre-wrap}
table{border-collapse:collapse;width:100%}
td{padding:.3rem .5rem;border-bottom:1px solid #ddd;vertical-align:top}
td:last-child{white-space:nowrap}
mark{background:#ffe58a}
textarea{width:100%;box-sizing:border-box;font:inherit}
button{font:inherit;padding:.5rem 1rem}
header{position:sticky;top:0;background:#fff;padding:.5rem 0;border-bottom:1px solid #bbb}
</style></head><body>
<h1>Check 30 storm records</h1>
<p>Read each report and compare it with what the AI wrote down. Mark each line as right or wrong.
"Not stated" is right if the report does not say it. Write down damage that is missing.
A road that is only flooded or closed is not damaged. Yellow words are the AI's evidence.</p>
<header><span id="left"></span> <button id="save">Save as CSV</button></header>
"""
TAIL = """<script>
const key = "storm-desk-hand-check-" + document.body.dataset.version;
const marks = JSON.parse(localStorage.getItem(key) || "{}");
const inputs = [...document.querySelectorAll("input, textarea")];
const names = [...new Set(inputs.filter(i => i.type === "radio").map(i => i.name))];
function show() {
  document.getElementById("left").textContent =
    `${names.filter(n => marks[n]).length} of ${names.length} lines checked`;
}
for (const input of inputs) {
  if (input.type === "radio") input.checked = marks[input.name] === input.value;
  else input.value = marks[input.name] || "";
  input.addEventListener("input", () => {
    marks[input.name] = input.value;
    localStorage.setItem(key, JSON.stringify(marks));
    show();
  });
}
document.getElementById("save").addEventListener("click", () => {
  const cell = text => `"${text.replaceAll('"', '""')}"`;
  const all = [...new Set(inputs.map(i => i.name))];
  const lines = all.map(n => [...n.split("|"), marks[n] || ""].map(cell).join(","));
  const link = document.createElement("a");
  const file = new Blob(["id,field,mark\\n" + lines.join("\\n")], {type: "text/csv"});
  link.href = URL.createObjectURL(file);
  link.download = "hand-check.csv";
  link.click();
});
show();
</script></body></html>
"""


def _marked(text: str, quotes: Iterable[str]) -> str:
    """Escape the report, and highlight each quote in it."""
    spans = sorted((start, start + len(q)) for q in quotes if (start := text.find(q)) >= 0)
    parts, end = [], 0
    for start, stop in spans:
        if stop > end:
            start = max(start, end)
            parts += [html.escape(text[end:start]), f"<mark>{html.escape(text[start:stop])}</mark>"]
            end = stop
    return "".join(parts) + html.escape(text[end:])


def _section(number: int, report: SourceReport, record: StormRecord) -> str:
    facts = [(name, getattr(record, name)) for name in NAMES]
    rows = [(NAMES[name], "Not stated" if f.value is None else f.value) for name, f in facts]
    rows += [(f"Damaged: {item.value}", item.quote) for item in record.damaged]
    rows.append(("Summary", record.summary))
    lines = []
    for name, value in rows:
        key = html.escape(f"{report.id}|{name}")
        choices = " ".join(
            f'<label><input type="radio" name="{key}" value="{choice}"> {choice}</label>'
            for choice in ("right", "wrong")
        )
        lines.append(
            f"<tr><td>{html.escape(name)}</td><td>{html.escape(str(value))}</td><td>{choices}</td>"
        )
    quotes = [f.quote for _, f in facts if isinstance(f, Extracted) and f.quote]
    quotes += [item.quote for item in record.damaged]
    return (
        f"<section><h2>{number}. {html.escape(report.id)}</h2>"
        f'<p class="text">{_marked(report.text, quotes)}</p><table>{"".join(lines)}</table>'
        f"<p><label>Missing damage, or the right value: "
        f'<textarea name="{html.escape(report.id)}|Notes"></textarea></label></p></section>'
    )


def page(reports: list[SourceReport], records: dict[str, StormRecord], version: str) -> str:
    sections = [_section(n, r, records[r.id]) for n, r in enumerate(reports, start=1)]
    head = HEAD.replace("<body>", f"<body data-version={json.dumps(version)}>")
    return head + "".join(sections) + TAIL


def main() -> int:
    try:
        reports = sorted(load_reports(store.SOURCE), key=lambda report: report.id)
        data = store.EXPORT.read_bytes()
        records = read_export(data, reports)
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    sample = sorted(random.Random(SEED).sample(reports, SAMPLE), key=lambda report: report.id)
    PAGE.parent.mkdir(parents=True, exist_ok=True)
    PAGE.write_text(page(sample, records, store.bytes_hash(data)[:12]), "utf-8")
    print(PAGE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
