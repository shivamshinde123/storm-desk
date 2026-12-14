import { useMemo, useState } from "react";
import type { ReportRow } from "./api";
import { label, missing, show } from "./text";

const TEXT = ["id", "state", "county", "date", "event_type"] as const;
const NUMBERS = [
  "wind_speed_mph", "hail_size_in", "property_damage_usd", "injuries", "deaths",
] as const;
type Column = (typeof TEXT)[number] | (typeof NUMBERS)[number];
const COLUMNS: Column[] = [...TEXT, ...NUMBERS];
const isNumber = (column: Column) => (NUMBERS as readonly Column[]).includes(column);
const PAGE = 25;

type Props = {
  name: string; // the ID of the heading
  rows: ReportRow[]; // in the order of the answer
  used: Set<string>;
  selected: string | undefined;
  onOpen: (id: string) => void;
};

export function ReportTable({ name, rows, used, selected, onOpen }: Props) {
  const [sort, setSort] = useState<{ by: Column; down: boolean }>();
  const [page, setPage] = useState(0);

  const sorted = useMemo(() => {
    if (!sort) return rows;
    const { by, down } = sort;
    return rows.toSorted((a, b) => {
      const [x, y] = [a[by], b[by]];
      if (x === null || y === null) return +(x === null) - +(y === null); // empty ones last
      const order = typeof x === "number" ? x - (y as number) : x.localeCompare(y as string);
      return down ? -order : order;
    });
  }, [rows, sort]);

  const pages = Math.ceil(rows.length / PAGE);
  const first = page * PAGE;
  const marked = used.size < rows.length; // otherwise the answer uses every row

  function sortBy(by: Column) {
    // The first click puts the largest number, or the first name, on top.
    setSort({ by, down: sort?.by === by ? !sort.down : isNumber(by) });
    setPage(0);
  }

  function cell(row: ReportRow, column: Column) {
    const value = row[column];
    if (value === null) {
      return <span className="missing">{missing(!row.unsettled.includes(column))}</span>;
    }
    const rating = column === "event_type" && row.tornado_rating;
    return rating ? `${value} ${rating}` : show(column, value);
  }

  return (
    <>
      <div className="scroll" role="region" aria-labelledby={name} tabIndex={0}>
        <table>
          <thead>
            <tr>
              {COLUMNS.map((column) => (
                <th
                  key={column}
                  scope="col"
                  className={isNumber(column) ? "number" : undefined}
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
                {COLUMNS.slice(1).map((column) => (
                  <td key={column} className={isNumber(column) ? "number" : undefined}>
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
            <button type="button" disabled={page === 0} onClick={() => setPage(page - 1)}>
              Previous
            </button>
            <span role="status">
              {first + 1}–{Math.min(first + PAGE, rows.length)} of {rows.length}
            </span>
            <button type="button" disabled={page === pages - 1} onClick={() => setPage(page + 1)}>
              Next
            </button>
          </nav>
        )}
      </div>
    </>
  );
}
