import { useRef, useState } from "react";
import type { Answer, Evidence } from "./api";
import { blocks, label, parts } from "./text";

const SHOWN = 6; // report cards that stand there without a click
const REPORT_ID = /\b([A-Z]+-\d+)\b/;
const STATUS = {
  answerable: null,
  partially_answerable: "Partial answer",
  unanswerable: "The reports do not answer this",
  needs_clarification: "Please reply below",
};

type Props = {
  asked: string;
  answer: Answer;
  leftOut: boolean; // the page lists the reports that this answer leaves out
  selected: string | undefined; // the report open in the viewer
  place: (id: string) => string | undefined; // the county of a report
  onAlone?: () => void; // asks the question again without the conversation
  onLeftOut: () => void; // shows the reports that this answer leaves out
  onOpen: (id: string, cited: Evidence[]) => void;
};

const count = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** One question with how it was read, its answer, its limits and, on request, its evidence. */
export function Exchange({ asked, answer, leftOut, selected, place, onAlone, onLeftOut, onOpen }: Props) {
  const { sources, limitations } = answer;
  const status = STATUS[answer.status];
  const { body, filter } =
    answer.status === "needs_clarification"
      ? { body: blocks(answer.answer) }
      : parts(answer.answer);
  const reread = answer.question !== asked;

  /** Turn each matching report ID in a text into a button that opens the report. */
  const linked = (text: string) =>
    text.split(REPORT_ID).map((part, i) =>
      answer.matching_report_ids.includes(part) ? (
        <button
          key={i}
          type="button"
          className="link cite"
          aria-label={`Open report ${part}`}
          onClick={() => onOpen(part, sources.filter((source) => source.report_id === part))}
        >
          {part}
        </button>
      ) : (
        part
      ),
    );

  const again = onAlone && (
    <button type="button" className="link" onClick={onAlone}>
      Ask without the earlier questions
    </button>
  );
  const chip = status && <span className="status">{status}</span>;

  return (
    <article className={answer.status}>
      <h3>{asked}</h3>
      {(reread || filter) && (
        <div className="read">
          {reread && (
            <p>
              Understood as <q>{answer.question}</q> {again}
            </p>
          )}
          {filter && <p>How I read it: {linked(filter)}</p>}
        </div>
      )}
      <div className={answer.computed ? "answer result" : "answer"}>
        {body.map((block, i) =>
          block.kind === "line" ? (
            <p key={i}>
              {linked(block.text)}
              {i === 0 && chip}
            </p>
          ) : (
            <ul key={i} className={block.items.every((text) => text.length < 40) ? "short" : ""}>
              {block.items.map((text, j) => (
                <li key={j}>{linked(text)}</li>
              ))}
            </ul>
          ),
        )}
        {body[0]?.kind !== "line" && chip}
      </div>
      {answer.status === "needs_clarification" && !reread && again && (
        <p className="read">{again}</p>
      )}
      {limitations.length > 0 && (
        <ul className="limits" aria-label="Limits of this answer">
          {limitations.map((text, i) => (
            <li key={i}>
              <svg viewBox="0 0 16 16" aria-hidden="true">
                <circle cx="8" cy="8" r="6.5" />
                <path d="M8 7.2V11M8 5v.01" />
              </svg>
              {text}
            </li>
          ))}
          {leftOut && (
            <li>
              <button type="button" className="link" onClick={onLeftOut}>
                Show the reports that might also match
              </button>
            </li>
          )}
        </ul>
      )}
      {sources.length > 0 && (
        <Sources sources={sources} selected={selected} place={place} onOpen={onOpen} />
      )}
    </article>
  );
}

/** Group items by a key, in their order. Map.groupBy is too new for some supported browsers. */
function group<T>(items: T[], key: (item: T) => string) {
  const groups = new Map<string, T[]>();
  for (const item of items) groups.set(key(item), [...(groups.get(key(item)) ?? []), item]);
  return groups;
}

/** The evidence, closed at first, as one card per report with what that report supports. */
function Sources({ sources, selected, place, onOpen }: Pick<Props, "selected" | "place" | "onOpen"> & {
  sources: Evidence[];
}) {
  const [all, setAll] = useState(false);
  const list = useRef<HTMLUListElement>(null);
  const reports = group(sources, (source) => source.report_id);
  const cards = [...reports].slice(0, all ? undefined : SHOWN);
  const pieces = sources.length > reports.size ? `, ${count(sources.length, "piece")}` : "";
  return (
    <details
      className="evidence"
      onToggle={(event) => {
        // The cards open below the visible part of the conversation, so bring them in.
        if (event.currentTarget.open) event.currentTarget.scrollIntoView({ block: "nearest" });
      }}
    >
      <summary>
        <svg viewBox="0 0 10 10" aria-hidden="true">
          <path d="m3.5 2 3 3-3 3" />
        </svg>
        Evidence <span className="count">{count(reports.size, "report") + pieces}</span>
      </summary>
      <ul className="cards" ref={list}>
        {cards.map(([id, cited]) => {
          const quote = cited.find((source) => source.quote)?.quote;
          const fields = group(cited, (source) => label(source.field_or_claim));
          return (
            <li key={id}>
              <button
                type="button"
                className={id === selected ? "card selected" : "card"}
                onClick={() => onOpen(id, cited)}
              >
                <span className="head">
                  <b>
                    <i className="dot" />
                    {id}
                  </b>
                  <span>{place(id)}</span>
                </span>
                {quote ? <q>{quote}</q> : <em>From the report’s record, not its text</em>}
                <span className="fields">
                  {[...fields].map(([field, items]) => (
                    <span key={field}>
                      {field}
                      {items.length > 1 && ` ×${items.length}`}
                    </span>
                  ))}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      {reports.size > SHOWN && (
        <button
          type="button"
          className="link more"
          aria-expanded={all}
          onClick={() => {
            setAll(!all);
            // The new cards appear above this button, so take the focus to the first of them.
            if (!all) requestAnimationFrame(() => list.current?.querySelectorAll("button")[SHOWN]?.focus());
          }}
        >
          {all ? "Show fewer" : `Show ${count(reports.size - SHOWN, "more report")}`}
        </button>
      )}
    </details>
  );
}
