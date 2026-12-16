// Labels, number formats and quote positions, shared by the table, sources and viewer.

const LABELS: Record<string, string> = {
  id: "Report ID",
  event_type: "Event",
  tornado_rating: "Tornado rating",
  wind_speed_mph: "Wind",
  hail_size_in: "Hail",
  property_damage_usd: "Property damage",
  lat: "Latitude",
  lon: "Longitude",
};

export function label(field: string): string {
  const words = field.replaceAll("_", " ");
  return LABELS[field] ?? words.charAt(0).toUpperCase() + words.slice(1);
}

const number = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const day = new Intl.DateTimeFormat("en-US", { dateStyle: "medium", timeZone: "UTC" });

export function show(field: string, value: string | number): string {
  if (field === "date") return day.format(new Date(value));
  if (field === "time") return String(value).slice(0, 5);
  if (field === "lat" || field === "lon") return String(value);
  if (typeof value === "string") return value;
  const text = number.format(value);
  if (field === "property_damage_usd") return `$${text}`;
  if (field === "wind_speed_mph") return `${text} mph`;
  if (field === "hail_size_in") return `${text} in`;
  return text;
}

/** Why a value is empty. A value that could not be settled is not one that the text lacks. */
export const missing = (settled: boolean) => (settled ? "Not reported" : "Unclear");

type Part = { text: string; quoted: boolean; labels: string[] };

/**
 * Split a text into plain and quoted parts. Quotes can overlap, repeat or be missing.
 * `labels[i]` names what quote i supports. It goes on the part where the first copy of it ends,
 * and a labeled quote starts and ends its own parts, so overlapping quotes keep their edges.
 */
export function highlight(text: string, quotes: string[], labels: string[] = []): Part[] {
  const quoted = new Uint8Array(text.length);
  const cuts = new Set<number>(); // where a labeled quote starts or ends
  const ends = new Map<number, string[]>(); // the end of a labeled first copy, and its labels
  quotes.forEach((quote, i) => {
    if (!quote) return;
    for (let at = text.indexOf(quote); at >= 0; at = text.indexOf(quote, at + 1)) {
      quoted.fill(1, at, at + quote.length);
    }
    const first = text.indexOf(quote);
    if (first >= 0 && labels[i]) {
      const end = first + quote.length;
      cuts.add(first).add(end);
      ends.set(end, [...new Set([...(ends.get(end) ?? []), labels[i]])]);
    }
  });
  const parts: Part[] = [];
  for (let start = 0, end = 1; end <= text.length; end++) {
    if (end === text.length || quoted[end] !== quoted[start] || cuts.has(end)) {
      parts.push({ text: text.slice(start, end), quoted: quoted[start] === 1, labels: ends.get(end) ?? [] });
      start = end;
    }
  }
  return parts;
}

export type Block = { kind: "line"; text: string } | { kind: "list"; items: string[] };

/** Split an answer into lines and "- " lists. */
export function blocks(answer: string): Block[] {
  const result: Block[] = [];
  for (const line of answer.split("\n")) {
    const last = result.at(-1);
    if (!line.trim()) continue;
    if (!line.startsWith("- ")) result.push({ kind: "line", text: line });
    else if (last?.kind === "list") last.items.push(line.slice(2));
    else result.push({ kind: "list", items: [line.slice(2)] });
  }
  return result;
}

/** Take the line that tells the filter out of an answer. */
export function parts(answer: string): { body: Block[]; filter?: string } {
  const all = blocks(answer);
  const at = all.findIndex(
    (block) => block.kind === "line" && /^(Filters: |Covers all )/.test(block.text),
  );
  const line = all[at];
  if (line?.kind !== "line") return { body: all };
  const filter = line.text.replace(/^Filters: /, "").replace(/^Covers/, "None. This covers");
  return { body: all.toSpliced(at, 1), filter: filter.charAt(0).toUpperCase() + filter.slice(1) };
}
