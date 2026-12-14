"""Write a local page on which a person checks every record.

uv run python -m evaluation.hand_check

The page keeps the marks in the browser, and saves and loads them as a CSV file. It sends nothing
anywhere. A mark belongs to one value, so after a new extraction only changed lines are open again.
"""

import html
import sys
from collections.abc import Iterable

from backend import store
from backend.ingestion.extract import PROMPT
from backend.ingestion.load import load_reports
from backend.ingestion.prepare import read_export
from backend.schemas.storm import Extracted, SourceReport, StormRecord
from evaluation.models import WORK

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
<html lang="en"><head><meta charset="utf-8"><title>Check the storm records</title>
<style>
body{font:16px/1.5 system-ui,sans-serif;color:#1c1c1c;
max-width:60rem;margin:2rem auto;padding:0 1rem}
.text{background:#f5f5f2;padding:1rem;border-radius:6px;white-space:pre-wrap}
table{border-collapse:collapse;width:100%}
td{padding:.3rem .5rem;border-bottom:1px solid #ddd;vertical-align:top}
td:last-child{white-space:nowrap}
pre{white-space:pre-wrap}
mark{background:#ffe58a}
textarea{width:100%;box-sizing:border-box;font:inherit}
button,select,.file{font:inherit;padding:.5rem 1rem}
.file{border:1px solid #777;border-radius:3px;cursor:pointer}
.file:focus-within{outline:2px solid}
.file input{position:absolute;opacity:0;width:0}
header{position:sticky;top:0;background:#fff;padding:.5rem 0;border-bottom:1px solid #bbb;
display:flex;flex-wrap:wrap;gap:.5rem;align-items:center}
tr:has([value=wrong]:checked){background:#fde3df}
</style></head><body>
<h1>Check the storm records</h1>
<p>Read the report and compare it with what the AI wrote down. Mark a line as wrong if it is, and
write the right value below. Then press the first button: it marks all other lines as right.
"Not stated" is right if the report does not say it. Also write down damage that is missing.
A road that is only flooded or closed is not damaged. Yellow words are the AI's evidence.</p>
<details><summary>The rules that the AI got</summary><pre>RULES</pre></details>
<header><button id="next">The rest is right, next</button> <button id="back">Back</button>
<select id="jump" aria-label="Report"></select> <span id="left" role="status"></span>
<button id="save">Save as CSV</button>
<label class="file">Load a saved CSV<input id="load" type="file" accept=".csv"></label></header>
"""
TAIL = """<script>
const key = "storm-desk-hand-check";
const read = () => JSON.parse(localStorage.getItem(key) || "{}");
let marks = read();
const get = id => document.getElementById(id);
const inputs = [...document.querySelectorAll("section input, textarea")];
const known = new Set(inputs.map(i => i.name));  // marks of earlier records stay, but do not count
const sections = [...document.querySelectorAll("section")];
const lines = sections.map(s =>
  [...new Set([...s.querySelectorAll("input")].map(i => i.name))]);
const open = n => lines[n].some(name => !marks[name]);
let at = 0;
for (const s of sections) get("jump").add(new Option(s.id));
function show(n) {
  at = n;
  sections.forEach((s, i) => { s.hidden = i !== at; });
  for (const i of inputs) {
    if (i.type === "radio") i.checked = marks[i.name] === i.value;
    else i.value = marks[i.name] || "";
  }
  [...get("jump").options].forEach((o, i) => {
    o.textContent = sections[i].id + (open(i) ? "" : " \\u2713");
  });
  get("jump").selectedIndex = at;
  get("back").disabled = at === 0;
  const done = sections.filter((s, i) => !open(i)).length;
  get("left").textContent = `${done} of ${sections.length} reports checked`;
}
function keep(changes) {  // reads first, since another tab may have added marks
  marks = {...read(), ...changes};
  localStorage.setItem(key, JSON.stringify(marks));
  show(at);
}
function nextOpen() {
  const order = sections.map((s, i) => (at + i) % sections.length);
  show(order.find(open) ?? at);
  scrollTo(0, 0);
}
for (const i of inputs) i.addEventListener("input", () => keep({[i.name]: i.value}));
addEventListener("focus", () => { marks = read(); show(at); });
get("next").addEventListener("click", () => {
  marks = read();
  keep(Object.fromEntries(lines[at].filter(n => !marks[n]).map(n => [n, "right"])));
  nextOpen();
});
get("back").addEventListener("click", () => { show(at - 1); scrollTo(0, 0); });
get("jump").addEventListener("change", () => { show(get("jump").selectedIndex); scrollTo(0, 0); });
get("save").addEventListener("click", () => {
  const cell = text => `"${text.replaceAll('"', '""')}"`;
  marks = read();
  const rows = [...known].filter(name => marks[name]).map(name => {
    const [id, field, ...value] = name.split("|");
    return [id, field, value.join("|"), marks[name]].map(cell).join(",");
  });
  const link = document.createElement("a");
  const file = new Blob(["id,field,value,mark\\n" + rows.join("\\n")], {type: "text/csv"});
  link.href = URL.createObjectURL(file);
  link.download = "hand-check.csv";
  link.click();
});
get("load").addEventListener("change", async () => {
  const cells = [...(await get("load").files[0].text()).matchAll(/"((?:[^"]|"")*)"/g)]
    .map(c => c[1].replaceAll('""', '"'));
  marks = read();
  const loaded = {};
  let kept = 0;
  for (let n = 0; n + 3 < cells.length; n += 4) {
    const name = cells.slice(n, n + 3).join("|");
    if (!known.has(name)) continue;
    if (!(name in marks)) loaded[name] = cells[n + 3];
    else if (marks[name] !== cells[n + 3]) kept += 1;
  }
  get("load").value = "";
  keep(loaded);
  alert(`${Object.keys(loaded).length} marks loaded.`
    + (kept ? ` ${kept} differ from the marks in this browser, which were kept.` : ""));
  nextOpen();
});
nextOpen();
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


def _section(report: SourceReport, record: StormRecord) -> str:
    facts = [(name, getattr(record, name)) for name in NAMES]
    rows = [(NAMES[name], "Not stated" if f.value is None else f.value) for name, f in facts]
    rows += [(f"Damaged: {item.value}", item.quote) for item in record.damaged]
    rows.append(("Summary", record.summary))
    lines = []
    for name, value in rows:
        key = html.escape(f"{report.id}|{name}|{value}")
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
        f'<section id="{html.escape(report.id)}"><h2>{html.escape(report.id)}</h2>'
        f'<p class="text">{_marked(report.text, quotes)}</p><table>{"".join(lines)}</table>'
        f"<p><label>Missing damage, or the right value: "
        f'<textarea name="{html.escape(report.id)}|Notes|"></textarea></label></p></section>'
    )


def page(reports: list[SourceReport], records: dict[str, StormRecord]) -> str:
    rules = PROMPT[PROMPT.index("EVENT TYPES\n") : PROMPT.index("EXAMPLE\n")]
    head = HEAD.replace("RULES", html.escape(rules))
    return head + "".join(_section(report, records[report.id]) for report in reports) + TAIL


def main() -> int:
    try:
        reports = sorted(load_reports(store.SOURCE), key=lambda report: report.id)
        records = read_export(store.EXPORT.read_bytes(), reports)
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    PAGE.parent.mkdir(parents=True, exist_ok=True)
    PAGE.write_text(page(reports, records), "utf-8")
    print(PAGE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
