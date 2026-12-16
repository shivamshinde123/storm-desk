import { Fragment, useEffect, useRef, useState } from "react";
import { type Evidence, getReport, type Report } from "./api";
import { Failure } from "./Failure";
import { highlight, label, missing, show } from "./text";

const VALUES = [
  "event_type", "tornado_rating", "wind_speed_mph", "hail_size_in", "property_damage_usd",
  "injuries", "deaths",
] as const;

const WIDE = matchMedia("(min-width: 75rem)");

type Props = { id: string; cited: Evidence[]; onClose: () => void };

/** The one place where a report is read, whichever source, row or pin opened it. */
export function ReportViewer({ id, cited, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const [loaded, setLoaded] = useState<{ id: string; report?: Report; error?: string }>();
  const [attempt, setAttempt] = useState(0);
  const [wide, setWide] = useState(WIDE.matches);
  const { report, error } = loaded?.id === id ? loaded : {}; // never that of the last report

  useEffect(() => {
    const update = () => setWide(WIDE.matches);
    WIDE.addEventListener("change", update);
    return () => WIDE.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    // Beside the page on a wide screen, where the styles make room, and over it on others.
    const box = dialog.current!;
    if (!box.open) wide ? box.show() : box.showModal();
    const escape = (event: KeyboardEvent) => event.key === "Escape" && box.close();
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [wide]);

  useEffect(() => {
    let current = true;
    setLoaded(undefined);
    getReport(id).then(
      (report) => current && setLoaded({ id, report }),
      (error: Error) => current && setLoaded({ id, error: error.message }),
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
      key={String(wide)} // a new element, since an open one cannot change its kind
      ref={dialog}
      aria-labelledby="report-title"
      onClose={onClose}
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
        <Failure message={error} onRetry={() => setAttempt(attempt + 1)} />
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
  // Without a citation, mark the words behind the extracted values instead. Each mark names
  // what it supports.
  const marks: [string | null, string][] = cited.length
    ? cited.map((source) => [
        source.evidence_kind === "narrative" ? source.quote : null,
        label(source.field_or_claim),
      ])
    : [
        ...VALUES.map((field): [string | null, string] => [report[field].quote, label(field)]),
        ...report.damaged.map((item): [string, string] => [item.quote, "Damaged"]),
        [report.no_damage_quote, "No damage"],
      ];
  const found = marks.filter((mark): mark is [string, string] => mark[0] !== null);
  const parts = highlight(
    report.original_text,
    found.map(([quote]) => quote),
    found.map(([, name]) => name),
  );
  // Overlapping marks can hide which words support which field, so list each pair too.
  const pairs = [...new Map(found.map(([quote, name]) => [`${name}\n${quote}`, [name, quote]])).values()];
  const usedFields = new Set(cited.map((source) => source.field_or_claim));
  const located = report.lat !== null && report.lon !== null;
  const record = {
    id: report.id,
    state: report.state,
    county: report.county,
    date: show("date", report.date),
    time: `${report.time.slice(0, 5)} (time zone not stated)`,
    coordinates: located ? `${report.lat}, ${report.lon}` : "Unavailable",
  };
  const empty = (field: string) => {
    const status = report.field_status[field] ?? "not_stated";
    return <span className="missing">{missing(status === "not_stated")}</span>;
  };

  return (
    <>
      <p className="sub">
        {[report.event_type.value, `${report.county}, ${report.state}`, record.date]
          .filter(Boolean)
          .join(" · ")}
      </p>
      {cited.length > 0 && (
        <p className="cited">
          <i className="dot" />
          {cited.length === 1
            ? "1 piece of evidence for the answer comes from this report. It is marked below."
            : `${cited.length} pieces of evidence for the answer come from this report. All of them are marked below.`}
        </p>
      )}
      <dl className="record">
        {Object.entries(record).map(([field, value]) => (
          <div key={field}>
            <dt>{label(field)}</dt>
            <dd>
              {metadata.has(field) ? (
                <>
                  <mark>{value}</mark>
                  <span className="tag">Used</span>
                </>
              ) : (
                value
              )}
            </dd>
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
        {parts.map((part, i) =>
          part.quoted ? (
            <Fragment key={i}>
              <mark>{part.text}</mark>
              {part.labels.map((name) => (
                <span key={name} className="tag">
                  {name}
                </span>
              ))}
            </Fragment>
          ) : (
            part.text
          ),
        )}
      </p>
      {cited.length > 0 && pairs.length > 0 && (
        <ul className="supports" aria-label="What each marked quote supports">
          {pairs.map(([name, quote]) => (
            <li key={`${name}\n${quote}`}>
              <span className="tag">{name}</span> <q>{quote}</q>
            </li>
          ))}
        </ul>
      )}
      <h3>Values found in the text</h3>
      <dl className="values">
        {VALUES.map((field) => {
          const { value, quote } = report[field];
          return (
            <div key={field} className={usedFields.has(field) ? "used" : undefined}>
              <dt>{label(field)}</dt>
              <dd>
                {value === null ? empty(field) : show(field, value)}
                {quote && <q>{quote}</q>}
              </dd>
            </div>
          );
        })}
        <div className={usedFields.has("damaged") ? "used" : undefined}>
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
