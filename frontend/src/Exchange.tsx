import type { Answer, Evidence } from "./api";
import { blocks, label, parts } from "./text";

const SHOWN = 4; // sources that stand there without a click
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
  onAlone?: () => void; // asks the question again without the conversation
  onOpen: (id: string, cited: Evidence[]) => void;
};

/** One question with its answer, evidence, filter and limits, each under its own title. */
export function Exchange({ asked, answer, leftOut, onAlone, onOpen }: Props) {
  const { sources, limitations } = answer;
  const status = STATUS[answer.status];
  const { body, filter } =
    answer.status === "needs_clarification"
      ? { body: blocks(answer.answer) }
      : parts(answer.answer);
  // The answer already quotes every description, word for word.
  const others = sources.filter((source) => source.field_or_claim !== "description");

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

  const again = onAlone && (
    <button type="button" className="link" onClick={onAlone}>
      Ask without the earlier questions
    </button>
  );

  return (
    <article className={answer.status}>
      <h3>{asked}</h3>
      {answer.question !== asked && (
        <p className="understood">
          Understood as: <q>{answer.question}</q> {again}
        </p>
      )}
      <section>
        {answer.status !== "needs_clarification" && <h4>Answer</h4>}
        <div className={answer.computed ? "answer result" : "answer"}>
          {body.map((block, i) =>
            block.kind === "line" ? (
              <p key={i}>{linked(block.text)}</p>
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
        {answer.status === "needs_clarification" && answer.question === asked && again && (
          <p className="understood">{again}</p>
        )}
      </section>
      {sources.length > 0 && (
        <section>
          <h4>Evidence</h4>
          <p className="note">
            {others.length === sources.length
              ? "What the answer is based on. Select one to see it in its report."
              : "The quotes above are the reports’ own words. Select a report ID to see them in the text."}
          </p>
          <Sources sources={others.slice(0, SHOWN)} onOpen={onOpen} />
          {others.length > SHOWN && (
            <details>
              <summary>
                <svg viewBox="0 0 10 10" aria-hidden="true">
                  <path d="m3.5 2 3 3-3 3" />
                </svg>
                {others.length - SHOWN} more
              </summary>
              <Sources sources={others.slice(SHOWN)} onOpen={onOpen} />
            </details>
          )}
        </section>
      )}
      {filter && (
        <section>
          <h4>Filter</h4>
          <p>{linked(filter)}</p>
        </section>
      )}
      {limitations.length > 0 && (
        <section className="limits">
          <h4>Limits of this answer</h4>
          <ul>
            {limitations.map((text, i) => (
              <li key={i}>{text}</li>
            ))}
          </ul>
          {leftOut && <a href="#left-out">Show the reports left out</a>}
        </section>
      )}
    </article>
  );
}

function Sources({ sources, onOpen }: { sources: Evidence[]; onOpen: Props["onOpen"] }) {
  if (!sources.length) return null;
  return (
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
  );
}
