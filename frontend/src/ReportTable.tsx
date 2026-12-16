import { type ReactNode, useMemo, useRef, useState } from "react";
import type { ReportRow } from "./api";
import { label, missing, show } from "./text";

type Column = Exclude<keyof ReportRow, "unsettled">;
const NUMBERS: Column[] = [
  "wind_speed_mph", "hail_size_in", "property_damage_usd", "injuries", "deaths",
];
const COLUMNS: Column[] = [
  "id", "state", "county", "date", "time", "event_type", "tornado_rating", "damaged", ...NUMBERS,
  "summary", "lat", "lon",
];
const PLACE: Column[] = ["lat", "lon"];
// Shown without a click, with the columns that the answer cites.
const FIRST: Column[] = [
  "id", "state", "county", "date", "event_type", "tornado_rating", "wind_speed_mph", "damaged",
];
const isNumber = (column: Column) => [...NUMBERS, ...PLACE].includes(column);
const look = (column: Column) => (isNumber(column) ? "number" : column);

/** The value as the table shows and sorts it. */
function valueOf(row: ReportRow, column: Column) {
  const value = row[column];
  return Array.isArray(value) ? label(value.join(", ") || "no damage") : value;
}
const PAGE = 25;

type Props = {
  name: string; // the ID of the heading, which is the title or stands elsewhere
  title?: ReactNode;
  note?: string;
  cited: string[]; // fields that the answer uses
  rows: ReportRow[]; // in the order of the answer
  used: Set<string>;
  selected: string | undefined;
  onOpen: (id: string) => void;
};

export function ReportTable({ name, title, note, rows, used, cited, selected, onOpen }: Props) {
  const [wide, setWide] = useState(false);
  const [sort, setSort] = useState<{ by: Column; down: boolean }>();
  // The sorted column stays in view, so the order of the rows is never hidden.
  const columns = wide
    ? COLUMNS
    : COLUMNS.filter((c) => FIRST.includes(c) || cited.includes(c) || c === sort?.by);
  const hidden = COLUMNS.length - columns.length;
  const [page, setPage] = useState(0);
  const frame = useRef<HTMLDivElement>(null);

  const sorted = useMemo(() => {
    if (!sort) return rows;
    const { by, down } = sort;
    return rows.toSorted((a, b) => {
      const [x, y] = [valueOf(a, by), valueOf(b, by)];
      if (x === null || y === null) return +(x === null) - +(y === null); // empty ones last
      const order = typeof x === "number" ? x - (y as number) : x.localeCompare(y as string);
      return down ? -order : order;
    });
  }, [rows, sort]);

  const pages = Math.ceil(rows.length / PAGE);
  const first = page * PAGE;
  const marked = used.size < rows.length; // otherwise the answer uses every row

  function turnTo(next: number) {
    setPage(next);
    frame.current!.scrollTop = 0;
  }

  function sortBy(by: Column) {
    // The first click puts the largest number, or the first name, on top.
    setSort({ by, down: sort?.by === by ? !sort.down : isNumber(by) });
    turnTo(0);
  }

  function cell(row: ReportRow, column: Column) {
    const value = valueOf(row, column);
    if (value !== null) return show(column, value);
    const why = PLACE.includes(column) ? "Unavailable" : missing(!row.unsettled.includes(column));
    return <span className="missing">{why}</span>;
  }

  return (
    <>
      <div className="title">
        {title && <h2 id={name}>{title}</h2>}
        {(hidden > 0 || wide) && (
          <button type="button" className="ghost" aria-expanded={wide} onClick={() => setWide(!wide)}>
            <svg viewBox="0 0 10 10" aria-hidden="true">
              <path d="m3.5 2 3 3-3 3" />
            </svg>
            {wide ? "Fewer columns" : `${hidden} more column${hidden === 1 ? "" : "s"}`}
          </button>
        )}
      </div>
      {note && <p className="note">{note}</p>}
      <div ref={frame} className="scroll" role="region" aria-labelledby={name} tabIndex={0}>
        <table>
          <thead>
            <tr>
              {columns.map((column) => (
                <th
                  key={column}
                  scope="col"
                  className={look(column)}
                  aria-sort={
                    sort?.by === column ? (sort.down ? "descending" : "ascending") : undefined
                  }
                >
                  <button type="button" onClick={() => sortBy(column)}>
                    {column === "id" ? "Report" : label(column)}
                    <svg viewBox="0 0 10 10" aria-hidden="true">
                      <path d="M2 6.5 5 3.5l3 3" />
                    </svg>
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sorted.slice(first, first + PAGE).map((row) => (
              <tr
                key={row.id}
                className={row.id === selected ? "selected" : undefined}
                onClick={(event) => {
                  // The button has no action of its own. It gets the focus back afterwards.
                  event.currentTarget.querySelector("button")!.focus();
                  onOpen(row.id);
                }}
              >
                <th scope="row">
                  {marked && <i className={used.has(row.id) ? "dot" : "dot other"} />}
                  <button type="button" className="link" aria-label={`Open report ${row.id}`}>
                    {row.id}
                  </button>
                  {marked && used.has(row.id) && <span className="hidden">Used in the answer</span>}
                </th>
                {columns.slice(1).map((column) => (
                  <td key={column} className={look(column)}>
                    {cell(row, column)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="below">
        <p>
          “Not reported” means that the text gives no value, not that it is zero. “Unclear” means
          that the text may give one, but it could not be confirmed.
        </p>
        {pages > 1 && (
          <nav id={`${name}-pages`} aria-label="Pages of" aria-labelledby={`${name}-pages ${name}`}>
            <button type="button" disabled={page === 0} onClick={() => turnTo(page - 1)}>
              Previous
            </button>
            <span role="status">
              {first + 1}–{Math.min(first + PAGE, rows.length)} of {rows.length}
            </span>
            <button type="button" disabled={page === pages - 1} onClick={() => turnTo(page + 1)}>
              Next
            </button>
          </nav>
        )}
      </div>
    </>
  );
}
