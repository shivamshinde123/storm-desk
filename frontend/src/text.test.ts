import assert from "node:assert/strict";
import { test } from "node:test";
import { blocks, highlight, label, parts, show } from "./text.ts";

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

test("labels a quote once, where its first copy ends", () => {
  const parts = highlight("winds of 90 mph, then 90 mph, roof off", ["90 mph", "roof off", "90 mph"], [
    "Wind", "Damaged", "Wind",
  ]);
  assert.deepEqual(
    parts.filter((part) => part.quoted).map((part) => [part.text, part.labels]),
    [["90 mph", ["Wind"]], ["90 mph", []], ["roof off", ["Damaged"]]],
  );
});

test("keeps the edges and labels of overlapping quotes", () => {
  const parts = highlight("90 mph winds tore the roof", ["90 mph winds", "winds tore the roof"], ["Wind", "Damaged"]);
  assert.deepEqual(
    parts.map((part) => [part.text, part.quoted, part.labels]),
    [["90 mph ", true, []], ["winds", true, ["Wind"]], [" tore the roof", true, ["Damaged"]]],
  );
});

test("puts both labels where two quotes end together", () => {
  const parts = highlight("90 mph winds", ["90 mph winds", "winds"], ["Wind", "Damaged"]);
  assert.deepEqual(
    parts.map((part) => [part.text, part.labels]),
    [["90 mph ", []], ["winds", ["Wind", "Damaged"]]],
  );
});

test("splits an answer into lines and lists", () => {
  assert.deepEqual(blocks("Reports by state:\n- Ohio: 6\n- Iowa: 3\n\nFilters: none."), [
    { kind: "line", text: "Reports by state:" },
    { kind: "list", items: ["Ohio: 6", "Iowa: 3"] },
    { kind: "line", text: "Filters: none." },
  ]);
});

test("takes the filter out of an answer", () => {
  assert.deepEqual(parts("56 reports match.\nFilters: event type is Tornado.\n\nThe reports say:"), {
    body: [
      { kind: "line", text: "56 reports match." },
      { kind: "line", text: "The reports say:" },
    ],
    filter: "Event type is Tornado.",
  });
  assert.equal(
    parts("300 reports match.\nCovers all supplied reports.").filter,
    "None. This covers all supplied reports.",
  );
  assert.equal(parts("Which state do you mean?").filter, undefined);
});

test("shows values with units, and dates without a time zone shift", () => {
  assert.equal(show("property_damage_usd", 25000000), "$25,000,000");
  assert.equal(show("wind_speed_mph", 0), "0 mph");
  assert.equal(show("hail_size_in", 1.75), "1.75 in");
  assert.equal(show("date", "2025-03-01"), "Mar 1, 2025");
  assert.equal(show("time", "21:00:00"), "21:00");
  assert.equal(show("lat", -89.7649), "-89.7649");
  assert.equal(label("wind_speed_mph"), "Wind");
  assert.equal(label("county"), "County");
});
