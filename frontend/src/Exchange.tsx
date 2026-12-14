import type { Answer, Evidence } from "./api";
import { blocks, label } from "./text";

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
  onOpen: (id: string, cited: Evidence[]) => void;
};

/** One question with its answer, limits and sources. */
export function Exchange({ asked, answer, leftOut, onOpen }: Props) {
  const { sources, limitations } = answer;
  const status = STATUS[answer.status];

  /** Turn each matching report ID in a text into a button that opens the report. */
  const linked = (text: string) =>
    text.split(REPORT_ID).map((part, i) =>
      answer.matching_report_ids.includes(part) ? (
        <button
          key={i}
          type="button"
          className="link"
          aria-label={`Open report ${part}`}
          onClick={() => onOpen(part, sources.filter((source) => source.report_id === part))}
        >
          {part}
        </button>
      ) : (
        part
      ),
    );

  return (
    <article className={answer.status}>
      <h3>{asked}</h3>
      {answer.question !== asked && (
        <p className="understood">
          Understood as: <q>{answer.question}</q>
        </p>
      )}
      <div className={answer.computed ? "answer result" : "answer"}>
        {blocks(answer.answer).map((block, i) =>
          block.kind === "line" ? (
            <p key={i} className={/^(Filters:|Covers )/.test(block.text) ? "scope" : undefined}>
              {linked(block.text)}
            </p>
          ) : (
            <ul key={i} className={block.items.every((text) => text.length < 40) ? "short" : ""}>
              {block.items.map((text, j) => (
                <li key={j}>{linked(text)}</li>
              ))}
            </ul>
          ),
        )}
      </div>
      {status && <p className="status">{status}</p>}
      {limitations.length > 0 && (
        <div className="limits">
          <h4>Limits of this answer</h4>
          <ul>
            {limitations.map((text, i) => (
              <li key={i}>{text}</li>
            ))}
          </ul>
          {leftOut && <a href="#left-out">Show the reports left out</a>}
        </div>
      )}
      {sources.length > 0 && (
        <details>
          <summary>
            <svg viewBox="0 0 10 10" aria-hidden="true">
              <path d="m3.5 2 3 3-3 3" />
            </svg>
            {sources.length} {sources.length === 1 ? "source" : "sources"}
          </summary>
          <ul className="sources">
            {sources.map((source, i) => (
              <li key={i}>
                <button type="button" onClick={() => onOpen(source.report_id, [source])}>
                  <span>
                    <b>{source.report_id}</b> {label(source.field_or_claim)}
                  </span>
                  {source.evidence_kind === "metadata" && (
                    <em>From the report’s record (metadata), not its text</em>
                  )}
                  {source.quote && <q>{source.quote}</q>}
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </article>
  );
}
