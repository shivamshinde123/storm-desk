import assert from "node:assert/strict";
import { test } from "node:test";
import { blocks, highlight, label, show, spent } from "./text.ts";

const marked = (text: string, quotes: string[]) =>
  highlight(text, quotes).map((part) => (part.quoted ? `[${part.text}]` : part.text)).join("");

test("highlights exact quotes and keeps the text unchanged", () => {
  assert.equal(marked("Winds of 60 mph hit.", ["60 mph"]), "Winds of [60 mph] hit.");
  assert.equal(
    marked("roof of a house and a barn", ["roof of a house", "a house and a barn"]),
    "[roof of a house and a barn]",
  );
  assert.equal(marked("hail, then hail", ["hail"]), "[hail], then [hail]");
  assert.equal(marked("No such words.", ["missing", ""]), "No such words.");
  assert.deepEqual(highlight("", ["x"]), []);
});

test("splits an answer into lines and lists", () => {
  assert.deepEqual(blocks("Reports by state:\n- Ohio: 6\n- Iowa: 3\n\nFilters: none."), [
    { kind: "line", text: "Reports by state:" },
    { kind: "list", items: ["Ohio: 6", "Iowa: 3"] },
    { kind: "line", text: "Filters: none." },
  ]);
});

test("shows values with units, and dates without a time zone shift", () => {
  assert.equal(show("property_damage_usd", 25000000), "$25,000,000");
  assert.equal(show("wind_speed_mph", 0), "0 mph");
  assert.equal(show("hail_size_in", 1.75), "1.75 in");
  assert.equal(show("date", "2025-03-01"), "Mar 1, 2025");
  assert.equal(label("wind_speed_mph"), "Wind");
  assert.equal(label("county"), "County");
});

test("tells what a question cost, and what is not known about it", () => {
  assert.equal(spent(null), "");
  assert.equal(spent({ usd: 0, complete: true }), "");
  assert.equal(spent({ usd: 0.0003028, complete: true }), "Paid credits used: $0.0003.");
  assert.match(spent({ usd: 0.00002, complete: false }), /at least \$0\.00002\. .*full cost/);
  assert.match(spent({ usd: 0, complete: false }), /may have been used/);
});
