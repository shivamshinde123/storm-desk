import assert from "node:assert/strict";
import { test } from "node:test";
import { blocks, cost, highlight, label, show } from "./text.ts";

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
  assert.equal(cost(0.00062), "$0.0006");
  assert.equal(cost(0.00002), "less than $0.0001");
});
