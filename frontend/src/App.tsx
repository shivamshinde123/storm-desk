import { Component, lazy, type ReactNode, Suspense, useEffect, useMemo, useRef, useState } from "react";
import {
  type Answer, type Dataset, type Evidence, getDataset, getReports, postQuestion, type ReportRow,
  type RequestError,
} from "./api";
import { Exchange } from "./Exchange";
import { ReportTable } from "./ReportTable";
import { ReportViewer } from "./ReportViewer";
import { show, spent } from "./text";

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

const Failure = (props: { message: string; cost?: string; onRetry: () => void }) => (
  <div role="alert" className="error">
    <p>
      {props.message} {props.cost}
    </p>
    <button type="button" onClick={props.onRetry}>
      Try again
    </button>
  </div>
);

/** Ask before anything is spent. */
const CreditsQuestion = (props: { message: string; onYes: () => void; onNo: () => void }) => (
  <div role="alert" className="credits">
    <p>{props.message}</p>
    <p>
      <b>Use your paid OpenRouter credits instead?</b> A question usually costs less than one cent.
      Credits stay on until you turn them off or reload the page.
    </p>
    <div>
      <button type="button" onClick={props.onYes}>
        Yes, use paid credits
      </button>
      <button type="button" onClick={props.onNo}>
        No, do not spend
      </button>
    </div>
  </div>
);

export function App() {
  const [dataset, setDataset] = useState<Dataset>();
  const [reports, setReports] = useState<ReportRow[]>();
  const [loadError, setLoadError] = useState<string>();
  const [turns, setTurns] = useState<{ asked: string; answer: Answer }[]>([]);
  const [waiting, setWaiting] = useState<{ question: string; pay: boolean; error?: RequestError }>();
  const [credits, setCredits] = useState(false); // whether the user agreed to pay
  const [stopped, setStopped] = useState(false); // whether a question that may pay was stopped
  const [draft, setDraft] = useState("");
  const [viewed, setViewed] = useState<{ id: string; cited: Evidence[] }>();
  const request = useRef<AbortController>(null);
  const opener = useRef<HTMLElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const log = useRef<HTMLDivElement>(null);

  const loading = waiting !== undefined && !waiting.error;
  const latest = turns.at(-1)?.answer;

  function load() {
    setLoadError(undefined);
    getReports().then(setReports, (error: Error) => setLoadError(error.message));
    getDataset().then(setDataset, () => {}); // the page works without the dates in its header
  }
  useEffect(load, []);

  useEffect(() => {
    // Bring the newest question into view. On a wide screen only the conversation scrolls.
    if (!latest && !waiting) return;
    const box = log.current!;
    const newest = box.lastElementChild as HTMLElement;
    if (box.scrollHeight > box.clientHeight) box.scrollTop = newest.offsetTop - 16;
    else newest.scrollIntoView({ block: "nearest" });
  }, [latest, waiting]);

  async function ask(text: string, pay = credits) {
    const question = text.trim();
    if (!question || loading) return;
    const controller = new AbortController();
    request.current = controller;
    input.current!.focus(); // a suggestion or retry button goes away
    setWaiting({ question, pay });
    setStopped(false);
    setDraft("");
    const history = turns
      .slice(-TURNS_SENT)
      .map(({ answer }) => ({ question: answer.question, answer: answer.answer }));
    try {
      const answer = await postQuestion(question, history, pay, controller.signal);
      if (controller.signal.aborted) return;
      setTurns([...turns, { asked: question, answer }]);
      setWaiting(undefined);
      if (answer.status === "needs_clarification") input.current!.focus();
      if (!reports || !dataset) load();
    } catch (error) {
      if (!controller.signal.aborted) setWaiting({ question, pay, error: error as RequestError });
    }
  }

  /** Stop the question. The API then sends no further paid request. */
  function stop() {
    request.current?.abort();
    setStopped(loading && waiting.pay);
    setWaiting(undefined);
  }

  function startOver() {
    stop();
    setTurns([]);
    setViewed(undefined);
    setDraft("");
    input.current!.focus();
  }

  // The table and map show the matches of the latest answer, or every report without one.
  const matched = latest?.match_scope ? latest : undefined;
  const { rows, points, used } = useMemo(() => {
    const all = reports ?? [];
    if (!matched) {
      const points = all.flatMap(({ id, lat, lon }) =>
        lat === null || lon === null ? [] : [{ report_id: id, lat, lon }],
      );
      return { rows: all, points, used: new Set(all.map((row) => row.id)) };
    }
    const byId = new Map(all.map((row) => [row.id, row]));
    const ids = matched.matching_report_ids;
    const used = new Set(matched.contributing_report_ids);
    const order = [...ids.filter((id) => used.has(id)), ...ids.filter((id) => !used.has(id))];
    return { rows: order.flatMap((id) => byId.get(id) ?? []), points: matched.map_points, used };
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

  function describe(id: string) {
    const row = reports?.find((report) => report.id === id);
    return row ? `${id}, ${row.county}, ${row.state}` : id;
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
      ? `${latest.status === "needs_clarification" ? "Please reply" : "Answer ready"}. ${latest.answer.slice(0, 300)} ${spent(latest.credits)}`
      : "";

  return (
    <div className={viewed ? "page with-viewer" : "page"}>
      <header className="top">
        <h1>Storm Desk</h1>
        {dataset && (
          <p>
            {dataset.report_count} supplied reports, {show("date", dataset.first_date)} to{" "}
            {show("date", dataset.last_date)}
          </p>
        )}
      </header>
      <main>
        <section className="ask" aria-labelledby="ask-title">
          <div className="title">
            <h2 id="ask-title">Questions</h2>
            {(latest || waiting) && (
              <button type="button" onClick={startOver}>
                New conversation
              </button>
            )}
          </div>
          <div className="log" ref={log} role="region" aria-label="Conversation" tabIndex={0}>
            {turns.map((turn) => (
              <Exchange key={turn.answer.trace_id} {...turn} onOpen={openReport} />
            ))}
            {waiting && (
              <article>
                <h3>{waiting.question}</h3>
                {waiting.error?.code === "inference_limit_reached" && !credits ? (
                  <CreditsQuestion
                    message={waiting.error.message}
                    onYes={() => {
                      setCredits(true);
                      ask(waiting.question, true);
                    }}
                    onNo={() => {
                      setWaiting(undefined);
                      setDraft(draft || waiting.question);
                      input.current!.focus();
                    }}
                  />
                ) : waiting.error ? (
                  <Failure
                    message={waiting.error.message}
                    cost={`${spent(waiting.error.credits)} ${credits ? "Trying again can use paid credits." : ""}`}
                    onRetry={() => ask(waiting.question)}
                  />
                ) : (
                  <>
                    <p>Checking the supplied reports…</p>
                    <div className="skeleton" />
                    <p className="slow">
                      Still working. A model that runs on this computer can take a few minutes.
                    </p>
                  </>
                )}
              </article>
            )}
            {!latest && !waiting && (
              <div className="start">
                <p>
                  Ask a question about the supplied storm reports. Answers come only from these
                  reports and show the words that support them. For example:
                </p>
                <ul>
                  {SUGGESTIONS.map((question) => (
                    <li key={question}>
                      <button
                        type="button"
                        className="link"
                        onClick={() => ask(question)}
                      >
                        {question}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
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
            <label htmlFor="question">
              {latest?.status === "needs_clarification"
                ? "Your reply"
                : latest
                  ? "Follow-up or new question"
                  : "Your question"}
            </label>
            <div>
              <textarea
                id="question"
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
              <button type="submit" disabled={loading || !draft.trim()}>
                Ask
              </button>
            </div>
            {credits && (
              <p className="note">
                Paid credits are on. They are used only while the free limit is reached.{" "}
                <button
                  type="button"
                  className="link"
                  onClick={() => {
                    setCredits(false);
                    if (loading && waiting.pay) {
                      stop();
                      setDraft(draft || waiting.question);
                    }
                    input.current!.focus();
                  }}
                >
                  Turn off
                </button>
              </p>
            )}
            <p className="note" role="status">
              {stopped &&
                "The question was stopped. A paid request that was already running can still cost less than one cent."}
            </p>
          </form>
        </section>

        <section className="reports" aria-labelledby="table-title" aria-busy={loading}>
          <div className="title">
            <h2 id="table-title">
              {matched ? "Matching reports" : "All supplied reports"}
              {(matched || reports) && ` (${total})`}
            </h2>
            {legend}
          </div>
          {matched && (
            <p className="note">
              For “{matched.question}”
              {matched.match_scope === "ranked" &&
                " Ranked matches. Other relevant reports may exist."}
            </p>
          )}
          {!reports && loadError ? (
            <Failure message={loadError} onRetry={load} />
          ) : !reports ? (
            <div className="skeleton" role="status">
              <span className="hidden">Loading the reports…</span>
            </div>
          ) : total === 0 ? (
            <p className="empty">No reports match the specified filters.</p>
          ) : (
            <ReportTable
              key={matched?.trace_id ?? "all"}
              rows={rows}
              used={used}
              selected={viewed?.id}
              onOpen={openReport}
            />
          )}
        </section>

        <section className="where" aria-labelledby="map-title" aria-busy={loading}>
          <div className="title">
            <h2 id="map-title">Map</h2>
            {legend}
          </div>
          <MapBoundary>
            <Suspense fallback={<p className="map empty">Loading the map…</p>}>
              <ReportMap
                points={points}
                used={used}
                selected={viewed?.id}
                describe={describe}
                onOpen={openReport}
              />
            </Suspense>
          </MapBoundary>
          {(matched || reports) && (
            <p className="note">
              {total === 0
                ? "There are no matching reports to plot."
                : `${points.length} of ${total} ${matched ? "matching reports" : "reports"} have coordinates to plot.`}
              {points.length < total && " The table lists all of them."}
            </p>
          )}
        </section>
      </main>
      {viewed && <ReportViewer {...viewed} onClose={closeReport} />}
    </div>
  );
}
