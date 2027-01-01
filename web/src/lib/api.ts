// The answers of the server, as docs/web.md writes them. A value that is not
// known is null, and never 0.

export const CENTERS = ["ecmwf", "noaa", "canada", "dwd", "ukmo"] as const;
export type Center = (typeof CENTERS)[number];

export interface Resort {
  id: string;
  name: string;
  state: string;
  url: string;
  base_ft: number;
  mid_ft: number;
  top_ft: number;
}
export interface Report {
  state: "read" | "link_only";
  url: string;
  fields: {
    open_status?: "open" | "closed" | "not_known";
    time?: string | null;
    read_at?: string | null;
    lifts_open?: number | null;
    trails_open?: number | null;
    new_24h_in?: number | null;
    new_48h_in?: number | null;
    new_72h_in?: number | null;
    base_in?: number | null;
    top_in?: number | null;
    none_open?: "lifts" | "trails" | null;
    none_open_time?: string | null;
  };
}
/** One forecast, with where it comes from. */
export interface Vote {
  snow_in: number;
  model: string;
  source_time: string | null;
  source_time_basis?: string | null;
  read_at: string;
  url: string;
}
export interface Row {
  id: string;
  votes: Record<Center, Vote | null>;
  votes_arrived: number;
  median_in: number | null;
  temp_f: number | null;
  wind_mph: number | null;
  snow_line_ft: number | null;
  /** Height in feet and new snow in inches, from low to high. */
  snow_by_elevation?: [number, number][] | null;
  station?: { snow_in: number; time: string; url: string } | null;
  report: Report;
}
/** What an avalanche center published, and when. Always shown next to its data. */
export interface Credit {
  center: string;
  rating: string;
  issued_at: string;
  valid_from: string;
  valid_to: string;
  url: string;
  line: string;
  /** With a sentence of ours: that the center did not write it. */
  ours?: string;
  /** Our terrain class is missing: the words that must stand beside the rating. */
  terrain?: string;
  /** Our own class of each place that has one. It is never without its notes. */
  classes?: TerrainClass[];
}
export interface TerrainClass {
  place: string;
  name: string;
  text: string;
  /** not_checked, not_known or known. Each other value counts as not_checked. */
  slope_above?: { state?: string | null; notice?: string | null } | null;
  /** Why the place has no rank. */
  no_rank?: string[] | null;
  ours: string;
  notes: string[];
}
/** Sentences of the server, from docs/summary.md. The page never writes one. */
export interface Summary {
  label: string;
  /** Not to be shown after this time. */
  good_until: string | null;
  more_conflicts: number;
  items: {
    kind: string;
    text: string;
    conflict: boolean;
    sources: { name: string; place: string; url: string }[];
    credit: Credit | null;
  }[];
  /** Published ratings that no sentence shows, the highest danger first. */
  ratings_not_shown?: {
    places: string[];
    zone: string | null;
    band: string | null;
    conflict?: boolean;
    credit: Credit | null;
  }[];
  /** Ratings that may not show, those that may be High first. No field has the rating. */
  ratings_not_usable?: NotUsable[];
  /** What to show in place of the sentences and the ratings after good_until. */
  after_good_until?: { text: string; official_forecasts: string[] } | null;
}
export interface NotUsable {
  places: string[];
  zone: string | null;
  band: string | null;
  may_be_high: boolean;
  /** The warning to show first, when it may be High. */
  text: string | null;
  call: string;
  reasons: { code: string; text: string }[];
  official_forecast: string | null;
  /**
   * True: it is proven that each known High behind the row is over before this ski day, and
   * that the forecast for this day is not out.
   */
  not_out?: boolean;
  /** The center of the High, when not_out is true and there is one. Not that of the place. */
  center?: string | null;
  source: {
    center: string | null;
    issued_at: string | null;
    valid_from: string | null;
    valid_to: string | null;
    read_at: string | null;
    url: string | null;
  } | null;
}
export interface Results {
  run_at: string;
  old_after_hours: number;
  too_old_after_hours: number;
  report_old_after_hours: number;
  floor_in: number;
  /** "off", "ok" or "missing". A server with no avalanche part does not send it. */
  avalanche_state?: string | null;
  /** The clock of the server when it sent this. Only with the avalanche part on. */
  server_time?: string | null;
  resorts: Resort[];
  days: { date: string; resorts: Row[]; summary?: Summary | null }[];
}

export type Reason =
  | "pick"
  | "no_new_snow"
  | "no_resort_in_limits"
  | "no_open_resort"
  | "drives_not_known"
  | "no_forecast"
  | "forecasts_too_old";
export type DriveState = "in_the_limit" | "close_to_the_limit" | "over_the_limit" | "not_known";
/** The answer of the same rule with one number changed. */
export interface Flip {
  less_in?: number;
  limit_min?: number;
  pick: string | null;
  reason: Reason;
  nearest: string | null;
}
export interface Call {
  date: string;
  pick: string | null;
  reason: Reason;
  nearest: string | null;
  confidence: "high" | "medium" | "low" | null;
  confidence_before_steps: "high" | "medium" | "low" | null;
  confidence_steps: string[];
  backers: Center[];
  votes_arrived: number;
  centers?: Partial<Record<Center, { best_in: number | null; below_floor: boolean }>>;
  flips?: { snow: Flip[]; limit: Flip[] };
  runner_up: string | null;
  drives: { state: Record<string, DriveState>; minutes?: Record<string, number | null> }[];
  ranking: {
    id: string;
    rank: number | null;
    removed: string | null;
    backers: Center[];
    median_in: number | null;
  }[];
}

export interface Start {
  name: string;
  lat: number;
  lon: number;
  limit_min: number;
}

export async function readResults(signal?: AbortSignal): Promise<Results> {
  const answer = await fetch("/api/results", { signal });
  if (!answer.ok) throw new Error("no results");
  return (await answer.json()) as Results;
}

/** The server makes the call. Only the points and the limits leave the browser. */
export async function askCall(date: string, starts: Start[], signal: AbortSignal): Promise<Call> {
  const answer = await fetch("/api/call", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      date,
      starts: starts.map(({ lat, lon, limit_min }) => ({ lat, lon, limit_min })),
    }),
    signal,
  });
  if (!answer.ok) throw new Error("no call");
  return (await answer.json()) as Call;
}
