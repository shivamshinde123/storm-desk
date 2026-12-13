import { useEffect, useRef, useState } from "react";
import { type Evidence, getReport, type Report } from "./api";
import { highlight, label, missing, show } from "./text";

const VALUES = [
  "event_type", "tornado_rating", "wind_speed_mph", "hail_size_in", "property_damage_usd",
  "injuries", "deaths",
] as const;

type Props = { id: string; cited: Evidence[]; onClose: () => void };

/** The one place where a report is read, whichever source, row or pin opened it. */
export function ReportViewer({ id, cited, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [report, setReport] = useState<Report>();
  const [error, setError] = useState<string>();
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (dialog.current!.open) return;
    // Beside the page on a wide screen, where the styles make room, and over it on others.
    if (matchMedia("(min-width: 75rem)").matches) dialog.current!.show();
    else dialog.current!.showModal();
  }, []);

  useEffect(() => {
    let current = true;
    setReport(undefined);
    setError(undefined);
    getReport(id).then(
      (result) => current && setReport(result),
      (problem: Error) => current && setError(problem.message),
    );
    return () => {
      current = false;
    };
  }, [id, attempt]);

  useEffect(() => {
    heading.current!.focus();
    dialog.current!.scrollTop = 0;
  }, [id, cited]);

  return (
    <dialog
      ref={dialog}
      aria-labelledby="report-title"
      onClose={onClose}
      onKeyDown={(event) => event.key === "Escape" && dialog.current!.close()}
    >
      <div className="bar">
        <h2 id="report-title" ref={heading} tabIndex={-1}>
          Report {id}
        </h2>
        <button type="button" aria-label="Close report" onClick={() => dialog.current!.close()}>
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="m4 4 8 8M12 4l-8 8" />
          </svg>
        </button>
      </div>
      {error ? (
        <div role="alert" className="error">
          <p>{error}</p>
          <button type="button" onClick={() => setAttempt(attempt + 1)}>
            Try again
          </button>
        </div>
      ) : report ? (
        <Detail report={report} cited={cited} />
      ) : (
        <div className="skeleton" role="status">
          <span className="hidden">Loading the report…</span>
        </div>
      )}
    </dialog>
  );
}

function Detail({ report, cited }: { report: Report; cited: Evidence[] }) {
  const narrative = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (cited.length) narrative.current!.querySelector("mark")?.scrollIntoView({ block: "nearest" });
  }, [report, cited]);

  const metadata = new Set(
    cited.filter((source) => source.evidence_kind === "metadata").map((s) => s.field_or_claim),
  );
  // Without a citation, mark the words behind the extracted values instead.
  const quotes = cited.length
    ? cited.map((source) => source.quote)
    : [
        ...VALUES.map((field) => report[field].quote),
        ...report.damaged.map((item) => item.quote),
        report.no_damage_quote,
      ];
  const parts = highlight(report.original_text, quotes.filter((quote) => quote !== null));
  const located = report.lat !== null && report.lon !== null;
  const record = {
    state: report.state,
    county: report.county,
    date: show("date", report.date),
    time: `${report.time.slice(0, 5)} (time zone not stated)`,
    coordinates: located ? `${report.lat}, ${report.lon}` : "Not supplied",
  };
  const empty = (field: string) => {
    const status = report.field_status[field] ?? "not_stated";
    return <span className="missing">{missing(status === "not_stated")}</span>;
  };

  return (
    <>
      <dl className="record">
        {Object.entries(record).map(([field, value]) => (
          <div key={field}>
            <dt>{label(field)}</dt>
            <dd>{metadata.has(field) ? <mark>{value}</mark> : value}</dd>
          </div>
        ))}
      </dl>
      {metadata.size > 0 && (
        <p className="note">
          The answer uses the {[...metadata].map((field) => label(field)).join(", ")} from this
          record (metadata), not from the text.
        </p>
      )}
      <h3>Original text</h3>
      {parts.some((part) => part.quoted) && (
        <p className="note">
          <mark>Marked words</mark>{" "}
          {cited.length ? "are the source of the answer." : "support the values below."}
        </p>
      )}
      <p className="narrative" ref={narrative}>
        {parts.map((part, i) => (part.quoted ? <mark key={i}>{part.text}</mark> : part.text))}
      </p>
      <h3>Values found in the text</h3>
      <dl className="values">
        {VALUES.map((field) => {
          const { value, quote } = report[field];
          return (
            <div key={field}>
              <dt>{label(field)}</dt>
              <dd>
                {value === null ? empty(field) : show(field, value)}
                {quote && <q>{quote}</q>}
              </dd>
            </div>
          );
        })}
        <div>
          <dt>Damaged</dt>
          <dd>
            {report.damaged.map((item, i) => (
              <div key={i}>
                {label(item.value)}
                <q>{item.quote}</q>
              </div>
            ))}
            {report.no_damage_quote ? (
              <>
                No damage<q>{report.no_damage_quote}</q>
              </>
            ) : (
              report.damaged.length === 0 && empty("damaged")
            )}
          </dd>
        </div>
      </dl>
    </>
  );
}
