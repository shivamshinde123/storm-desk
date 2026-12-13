// The parts of the API contract that the page uses. See docs/api-specification.md.

export type Evidence = {
  report_id: string;
  field_or_claim: string;
  quote: string | null;
  evidence_kind: "narrative" | "metadata";
};

export type MapPoint = { report_id: string; lat: number; lon: number };

export type Credits = { usd: number; complete: boolean };

export type Answer = {
  question: string;
  status: "answerable" | "partially_answerable" | "unanswerable" | "needs_clarification";
  answer: string;
  computed: object | null;
  sources: Evidence[];
  matching_report_ids: string[];
  contributing_report_ids: string[];
  match_scope: "exact" | "ranked" | null;
  map_points: MapPoint[];
  limitations: string[];
  trace_id: string;
  credits: Credits | null;
};

export type Turn = { question: string; answer: string };

export type ReportRow = {
  id: string;
  state: string;
  county: string;
  date: string;
  lat: number | null;
  lon: number | null;
  event_type: string | null;
  tornado_rating: string | null;
  wind_speed_mph: number | null;
  hail_size_in: number | null;
  property_damage_usd: number | null;
  injuries: number | null;
  deaths: number | null;
  unsettled: string[];
};

type Extracted<T> = { value: T | null; quote: string | null };

export type Report = {
  id: string;
  state: string;
  county: string;
  date: string;
  time: string;
  lat: number | null;
  lon: number | null;
  original_text: string;
  event_type: Extracted<string>;
  tornado_rating: Extracted<string>;
  wind_speed_mph: Extracted<number>;
  hail_size_in: Extracted<number>;
  property_damage_usd: Extracted<number>;
  injuries: Extracted<number>;
  deaths: Extracted<number>;
  damaged: { value: string; quote: string }[];
  no_damage_quote: string | null;
  field_status: Record<string, string>;
};

export type RequestError = Error & { code?: string; credits?: Credits | null };

export type Dataset = {
  report_count: number;
  first_date: string;
  last_date: string;
};

async function call<T>(path: string, failed: string, init?: RequestInit): Promise<T> {
  let body;
  try {
    const response = await fetch(path, init);
    body = await response.json();
    if (response.ok) return body;
  } catch {
    // No connection, or a reply that does not come from the API.
  }
  // The API explains its own failures.
  throw Object.assign(new Error(body?.error?.message ?? failed), {
    code: body?.error?.code,
    credits: body?.credits,
  });
}

export const getDataset = () =>
  call<Dataset>("/dataset", "The reports could not be loaded. Check that the API is running.");

export const getReports = () =>
  call<ReportRow[]>("/reports", "The reports could not be loaded. Check that the API is running.");

export const getReport = (id: string) =>
  call<Report>(`/reports/${encodeURIComponent(id)}`, "This report could not be loaded.");

export const postQuestion = (
  question: string,
  history: Turn[],
  useCredits: boolean,
  signal: AbortSignal,
) =>
  call<Answer>("/ask", "The question could not be processed. Try again.", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, history, use_credits: useCredits }),
    signal,
  });
