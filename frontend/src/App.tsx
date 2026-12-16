import { Component, lazy, type ReactNode, Suspense, useEffect, useMemo, useRef, useState } from "react";
import {
  type Answer, type Evidence, getReports, postQuestion, type ReportRow,
} from "./api";
import { Exchange } from "./Exchange";
import { Failure } from "./Failure";
import { ReportTable } from "./ReportTable";
import { ReportViewer } from "./ReportViewer";

// Loaded apart, so that a map that cannot load or start does not stop the page.
const ReportMap = lazy(() => import("./ReportMap"));

const TURNS_SENT = 5; // the API accepts no more
const SUGGESTIONS = [
  "Which state has the most tornado reports?",
  "What is the total property damage in Texas?",
  "What was the highest reported wind speed?",
  "Which reports describe roofs torn off homes?",
  "What was the highest wind speed in Illinois, and what was damaged?",
];

class MapBoundary extends Component<{ children: ReactNode }> {
  state = { failed: false };
  static getDerivedStateFromError = () => ({ failed: true });
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <p role="alert" className="map empty">
        The map could not be displayed. Open reports from the table.
      </p>
    );
  }
}

export function App() {
  const [reports, setReports] = useState<ReportRow[]>();
  const [loadError, setLoadError] = useState<string>();
  const [turns, setTurns] = useState<{ asked: string; alone: boolean; answer: Answer }[]>([]);
  const [waiting, setWaiting] = useState<{ question: string; alone?: boolean; error?: string }>();
  const [draft, setDraft] = useState("");
  const [viewed, setViewed] = useState<{ id: string; cited: Evidence[] }>();
  const [leftOutOpen, setLeftOutOpen] = useState(false);
  const request = useRef<AbortController>(null);
  const opener = useRef<HTMLElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const log = useRef<HTMLDivElement>(null);

  const loading = waiting !== undefined && !waiting.error;
  const latest = turns.at(-1)?.answer;
  const started = latest !== undefined || waiting !== undefined;

  function load() {
    setLoadError(undefined);
    getReports().then(setReports, (error: Error) => setLoadError(error.message));
  }
  useEffect(load, []);

  useEffect(() => {
    // Bring the newest question into view. On a wide screen only the conversation scrolls.
    if (!started) return;
    const box = log.current!;
    const scrolls = box.scrollHeight > box.clientHeight;
    let newest = box.lastElementChild as HTMLElement;
    const question = newest.firstElementChild as HTMLElement;
    // A long question would push its own answer out of view.
    if (question.offsetHeight > (scrolls ? box.clientHeight : innerHeight) / 2) {
      newest = question.nextElementSibling as HTMLElement;
    }
    if (scrolls) box.scrollTop = newest.offsetTop - 16;
    else newest.scrollIntoView({ block: "nearest" });
  }, [started, latest, waiting]);

  /** Send a question, without the conversation if it stands `alone`. */
  async function ask(text: string, alone = false) {
    const question = text.trim();
    if (!question || loading) return;
    const controller = new AbortController();
    request.current = controller;
    input.current!.focus(); // a suggestion or retry button goes away
    setWaiting({ question, alone });
    if (text === draft) setDraft(""); // a button leaves a typed question in place
    const history = (alone ? [] : turns)
      .slice(-TURNS_SENT)
      .map(({ answer }) => ({ question: answer.question, answer: answer.answer }));
    try {
      const answer = await postQuestion(question, history, controller.signal);
      if (controller.signal.aborted) return;
      setTurns([...turns, { asked: question, alone, answer }]);
      setLeftOutOpen(false);
      setWaiting(undefined);
      if (answer.status === "needs_clarification") input.current!.focus();
      if (!reports) load();
    } catch (error) {
      if (!controller.signal.aborted) setWaiting({ question, alone, error: (error as Error).message });
    }
  }

  function startOver() {
    request.current?.abort();
    setTurns([]);
    setWaiting(undefined);
    setViewed(undefined);
    setDraft("");
    input.current!.focus();
  }

  // The table and map show the matches of the latest answer, or every report without one.
  const matched = latest?.match_scope ? latest : undefined;
  const { rows, points, used, leftOut } = useMemo(() => {
    const all = reports ?? [];
    if (!matched) {
      const points = all.flatMap(({ id, lat, lon }) =>
        lat === null || lon === null ? [] : [{ report_id: id, lat, lon }],
      );
      return { rows: all, points, used: new Set(all.map((row) => row.id)), leftOut: [] };
    }
    const byId = new Map(all.map((row) => [row.id, row]));
    const ids = matched.matching_report_ids;
    const used = new Set(matched.contributing_report_ids);
    const order = [...ids.filter((id) => used.has(id)), ...ids.filter((id) => !used.has(id))];
    const rowsOf = (ids: string[]) => ids.flatMap((id) => byId.get(id) ?? []);
    const leftOut = rowsOf(matched.undetermined_report_ids);
    return { rows: rowsOf(order), points: matched.map_points, used, leftOut };
  }, [reports, matched]);
  const total = matched ? matched.matching_report_ids.length : rows.length;

  function openReport(id: string, cited?: Evidence[]) {
    opener.current = document.activeElement as HTMLElement;
    const sources = matched?.sources.filter((source) => source.report_id === id) ?? [];
    setViewed({ id, cited: cited ?? sources });
  }

  function closeReport() {
    setViewed(undefined);
    (opener.current?.isConnected ? opener.current : input.current)?.focus();
  }

  const byId = useMemo(() => new Map(reports?.map((row) => [row.id, row])), [reports]);

  function describe(id: string) {
    const row = byId.get(id);
    return row ? `${id}, ${row.county}, ${row.state}` : id;
  }

  function showLeftOut() {
    setLeftOutOpen(true);
    // Move the focus too, so that the next Tab reaches the reports and not the conversation.
    requestAnimationFrame(() => {
      document.getElementById("left-out")?.scrollIntoView({ block: "start" });
      document.querySelector<HTMLElement>("#left-out > summary")?.focus({ preventScroll: true });
    });
  }

  const legend = used.size < total && (
    <p className="legend">
      {used.size > 0 && <span><i className="dot" /> Used in the answer</span>}
      <span><i className="dot other" /> {used.size ? "Also matches" : "Matches, not used"}</span>
    </p>
  );
  const announcement = loading
    ? "Checking the supplied reports…"
    : !waiting && latest
      ? `${latest.status === "needs_clarification" ? "Please reply" : "Answer ready"}. ${latest.answer.slice(0, 300)}`
      : "";

  const prompt =
    latest?.status === "needs_clarification"
      ? "Your reply"
      : latest
        ? "Ask a follow-up or a new question"
        : "Ask a question about the storm reports";
  // Columns that the answer uses stand in the table without a click.
  const cited = matched?.sources.map((source) => source.field_or_claim) ?? [];

  return (
    <div className={`page ${started ? "asked" : "start"} ${viewed ? "with-viewer" : ""}`}>
      <header className="top">
        <h1>
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="M9 1 3.5 9H7l-1 6 6.5-9H9z" />
          </svg>
          Storm Desk
        </h1>
        {started && (
          <button type="button" className="ghost" onClick={startOver}>
            New conversation
          </button>
        )}
      </header>
      <main>
        <section className="ask" aria-labelledby="ask-title">
          <div className="title">
            <h2 id="ask-title">
              {started ? "Conversation" : "What would you like to know about the storm reports?"}
            </h2>
          </div>
          <div className="box">
            <div className="log" ref={log} role="region" aria-label="Conversation" tabIndex={0}>
              {turns.map((turn) => (
                <Exchange
                  key={turn.answer.trace_id}
                  {...turn}
                  leftOut={turn.answer === matched && leftOut.length > 0}
                  selected={viewed?.id}
                  place={(id) => byId.get(id)?.county}
                  onAlone={
                    turn.answer === latest && turns.length > 1 && !turn.alone && !waiting
                      ? () => ask(turn.asked, true)
                      : undefined
                  }
                  onLeftOut={showLeftOut}
                  onOpen={openReport}
                />
              ))}
              {waiting && (
                <article>
                  <h3>{waiting.question}</h3>
                  {waiting.error ? (
                    <Failure
                      message={waiting.error}
                      onRetry={() => ask(waiting.question, waiting.alone)}
                    />
                  ) : (
                    <div className="checking">
                      <p>Checking the supplied reports…</p>
                      <div className="skeleton" />
                      <p className="slow">
                        Still working. A long question can take up to a minute.
                      </p>
                    </div>
                  )}
                </article>
              )}
            </div>
            <p className="hidden" role="status">
              {announcement}
            </p>
            <form
              onSubmit={(event) => {
                event.preventDefault();
                ask(draft);
              }}
            >
              <label className="hidden" htmlFor="question">
                {prompt}
              </label>
              <textarea
                id="question"
                placeholder={prompt}
                ref={input}
                rows={1}
                maxLength={1000}
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault();
                    ask(draft);
                  }
                }}
              />
              <button type="submit" aria-label="Ask" disabled={loading || !draft.trim()}>
                <svg viewBox="0 0 16 16" aria-hidden="true">
                  <path d="M8 13V3M3.5 7.5 8 3l4.5 4.5" />
                </svg>
              </button>
            </form>
          </div>
          {!started && (
            <div className="examples">
              <p>
                Answers come only from the supplied reports and show the words that support them. For
                example:
              </p>
              <ul>
                {SUGGESTIONS.map((question) => (
                  <li key={question}>
                    <button type="button" onClick={() => ask(question)}>
                      {question}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>

        <section className={matched ? "where" : "where all"} aria-labelledby="map-title" aria-busy={loading}>
          <div className="title">
            <h2 id="map-title">Map</h2>
          </div>
          <div className="frame">
            <MapBoundary>
              <Suspense fallback={<p className="map empty">Loading the map…</p>}>
                <ReportMap
                  points={points}
                  used={used}
                  selected={viewed?.id}
                  beside={started}
                  describe={describe}
                  onOpen={openReport}
                />
              </Suspense>
            </MapBoundary>
            {legend}
          </div>
          {(matched || reports) && (
            <p className="note">
              {total === 0
                ? "There are no matching reports to plot."
                : `${points.length} of ${total} ${matched ? "matching reports" : "reports"} have coordinates to plot.`}
              {points.length < total && " The table lists all of them."}
            </p>
          )}
        </section>

        <section className="reports" aria-labelledby="table-title" aria-busy={loading}>
          {!reports && loadError ? (
            <Failure message={loadError} onRetry={load} />
          ) : !reports ? (
            <div className="skeleton" role="status">
              <span className="hidden">Loading the reports…</span>
            </div>
          ) : total === 0 ? (
            <>
              <h2 id="table-title">Matching reports</h2>
              {matched && <p className="note">For “{matched.question}”</p>}
              <p className="empty">No reports match the specified filters.</p>
            </>
          ) : (
            <ReportTable
              key={matched?.trace_id ?? "all"}
              name="table-title"
              title={
                <>
                  {matched ? "Matching reports" : "All supplied reports"}{" "}
                  <span className="count">{total}</span>
                </>
              }
              note={
                matched &&
                `For “${matched.question}”` +
                  (matched.match_scope === "ranked" ? " Ranked matches. Other relevant reports may exist." : "")
              }
              rows={rows}
              used={used}
              cited={cited}
              selected={viewed?.id}
              onOpen={openReport}
            />
          )}
        </section>

        {leftOut.length > 0 && (
          <details
            key={matched!.trace_id}
            id="left-out"
            className="reports more"
            open={leftOutOpen}
            onToggle={(event) => setLeftOutOpen(event.currentTarget.open)}
          >
            <summary>
              <svg viewBox="0 0 10 10" aria-hidden="true">
                <path d="m3.5 2 3 3-3 3" />
              </svg>
              <span id="left-out-title">Reports that might also match ({leftOut.length})</span>
            </summary>
            <p className="note">
              These may match too, but a value that the question needs is missing. Unless you sort the
              table, those whose text may still mention it come first. Open a report to check it.
            </p>
            <ReportTable
              name="left-out-title"
              rows={leftOut}
              used={new Set(leftOut.map((row) => row.id))}
              cited={cited}
              selected={viewed?.id}
              onOpen={openReport}
            />
          </details>
        )}
      </main>
      {viewed && <ReportViewer {...viewed} onClose={closeReport} />}
    </div>
  );
}
