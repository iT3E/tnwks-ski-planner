// The backcountry places: weather only, in the form of docs/places.md. Nothing here
// ranks a place, and no value gets a word or a color that judges it.

import type { Center, Start } from "./api.ts";
import { bandName, duration, feet, inches } from "./words.ts";

/** The middle of the forecasts, with the lowest and the highest one. */
export type Spread = { median: number; low: number; high: number; centers: number } | null;
export interface Window {
  from: string;
  to: string;
  snow_in: Spread;
  temp_low_f: Spread;
  temp_high_f: Spread;
  wind_mph: Spread;
  wind_at_height_mph: Spread;
  freezing_level_low_ft: Spread;
  freezing_level_high_ft: Spread;
}
export interface Vote {
  snow_in: number;
  model: string;
  source_time: string | null;
  source_time_basis?: string | null;
}
interface Point {
  name: string;
  stand_in?: string | null;
}
export interface Source {
  title: string;
  url: string;
  read_on: string;
  published: string | null;
  opened: boolean;
}
export interface Route {
  id: string;
  name: string;
  trailhead: Point | null;
  winter_access: {
    plowed: boolean | null;
    text: string | null;
    closures: { name: string; from: string; until: string; url: string }[];
    parking: Point | null;
  };
  elevation_bands: { band: string; low_ft: number | null; high_ft: number | null }[];
  aspects: string[];
  hazards: string[];
  distance: string | null;
  gain: string | null;
  high_point: string | null;
  season: string | null;
  steepest: string | null;
  turn_around: string | null;
  sources_disagree: string[];
  source_confidence: string;
  sources: Source[];
}
export interface Place {
  id: string;
  name: string;
  height_ft: number;
  avalanche_center: { name: string; url: string } | null;
  avalanche_text: string;
  station: { name: string; url: string } | null;
  model_urls: Record<string, string>;
  days: { date: string; before: Window & { votes: Record<Center, Vote | null> }; outside: Window }[];
  recent: { days: (Window & { date: string; station_snow_in: number | null })[]; all: Window } | null;
  routes: Route[];
}
export interface PlacesData {
  call: string;
  notice: string[];
  run_at: string;
  source: string;
  old_after_hours: number;
  too_old_after_hours: number;
  places: Place[];
  /** Only an example file has this. */
  sample?: string;
}
/** Is there a tour that a resort can be compared with? The server counts an empty list and an example
 * as no list (docs/day-call.md), so the way in to the comparison would lead nowhere. */
export const hasTours = (data: PlacesData | null) => !!data?.places.length && !data.sample;
type ByRoute<T> = Record<string, Record<string, T>>;
export interface PlaceDrives {
  date: string;
  ends: ByRoute<{
    name: string | null;
    stand_in: string | null;
    road_to_trailhead_closed: boolean | null;
  }>;
  drives: { minutes: ByRoute<number | null> | null; state: ByRoute<string> }[];
  closed_passes: { name: string; url: string }[];
  notice: string[];
}

/** Null when no list is set. Then the page has no entry for it. */
export async function readPlaces(signal?: AbortSignal): Promise<PlacesData | null> {
  const answer = await fetch("/api/places", { signal });
  if (!answer.ok) throw new Error("no places");
  const data = (await answer.json()) as { places: Place[] | null };
  return data.places ? (data as PlacesData) : null;
}

/** Only the points and the limits leave the browser, as for the resorts. */
export async function askPlaceDrives(date: string, starts: Start[], signal: AbortSignal): Promise<PlaceDrives> {
  const answer = await fetch("/api/place-drives", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      date,
      starts: starts.map(({ lat, lon, limit_min }) => ({ lat, lon, limit_min })),
    }),
    signal,
  });
  if (!answer.ok) throw new Error("no drives");
  return (await answer.json()) as PlaceDrives;
}

export const NOT_KNOWN = "not known";
export const orNotKnown = (text: string | null | undefined) => text || NOT_KNOWN;

/** A list of the file. An empty one is not known, and never "none". */
export const listText = (list: string[]) => (list.length ? list.join(", ") : NOT_KNOWN);

const whole = (v: number) => String(Math.round(v));
/** The middle value, then how far the forecasts are apart. */
function spread(s: Spread, unit: string, write: (v: number) => string): string {
  if (!s) return NOT_KNOWN;
  const [low, high] = [write(s.low), write(s.high)];
  return write(s.median) + " " + unit + (low === high ? "" : " (" + low + " to " + high + ")");
}
export const snowText = (s: Spread) => spread(s, "in", (v) => inches(v) ?? "");
export const windText = (s: Spread) => spread(s, "mph", whole);

/** The coldest and the warmest hour, or the lowest and the highest one. */
function between(low: Spread, high: Spread, write: (v: number) => string, unit: string): string {
  if (!low || !high) return NOT_KNOWN;
  const [a, b] = [write(low.median), write(high.median)];
  return (a === b ? a : a + " to " + b) + unit;
}
export const tempText = (w: Window) => between(w.temp_low_f, w.temp_high_f, whole, " °F");
export const freezingText = (w: Window) =>
  between(
    w.freezing_level_low_ft,
    w.freezing_level_high_ft,
    (v) => Math.round(v).toLocaleString("en-US"),
    " ft",
  );

export function weatherRows(w: Window, height_ft: number): [string, string][] {
  return [
    ["New snow", snowText(w.snow_in)],
    ["Temperature", tempText(w)],
    ["Strongest wind at " + feet(height_ft), windText(w.wind_at_height_mph)],
    ["Strongest wind near the ground", windText(w.wind_mph)],
    ["Freezing level", freezingText(w)],
  ];
}

const DRIVES: Record<string, string> = {
  in_the_limit: "in your limit",
  close_to_the_limit: "close to your limit",
  over_the_limit: "over your limit",
  no_route: "no road leads there",
  road_closed: "the road is closed on this day, and no parking is known",
};
export const driveState = (state: string | undefined) => DRIVES[state ?? ""] ?? NOT_KNOWN;
export function driveText(minutes: number | null | undefined, state: string | undefined): string {
  if (minutes === null || minutes === undefined) return "Drive: " + driveState(state);
  return duration(minutes) + " drive, " + driveState(state);
}

const plain = (date: Date, options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat("en-US", { timeZone: "UTC", ...options }).format(date);
/** 2026-12-31, 2024-08 or 2024: only as exact as the source is. */
export function dateText(text: string): string {
  const [year, month, day] = text.split("-").map(Number);
  if (!year || !month) return text;
  const at = new Date(Date.UTC(year, month - 1, day || 1));
  return plain(at, { year: "numeric", month: "short", ...(day ? { day: "numeric" } : {}) });
}
/** 11-01, each year. */
export function yearlyText(text: string): string {
  const [month, day] = text.split("-").map(Number);
  if (!month || !day) return text;
  return plain(new Date(Date.UTC(2024, month - 1, day)), { month: "short", day: "numeric" });
}
export function sourceText(source: Source): string {
  return [
    source.published && "published " + dateText(source.published),
    "read on " + dateText(source.read_on),
    !source.opened && "seen in a search result only",
  ]
    .filter(Boolean)
    .join(", ");
}

export function bandText(band: Route["elevation_bands"][number]): string {
  const name = bandName(band.band);
  const { low_ft: low, high_ft: high } = band;
  if (low !== null && high !== null) return name + ", " + feet(low) + " to " + feet(high);
  if (low !== null) return name + ", from " + feet(low);
  if (high !== null) return name + ", up to " + feet(high);
  return name + ", heights " + NOT_KNOWN;
}

/** All that the file says about a route. No line is left out when it is not known. */
export function routeRows(route: Route): [string, string][] {
  const { winter_access: access } = route;
  const plowed = access.plowed === null ? NOT_KNOWN : access.plowed ? "yes" : "no";
  return [
    ["Trailhead", orNotKnown(route.trailhead?.name)],
    ["Road plowed", plowed],
    ["Winter parking", orNotKnown(access.parking?.name)],
    ["Distance", orNotKnown(route.distance)],
    ["Gain", orNotKnown(route.gain)],
    ["High point", orNotKnown(route.high_point)],
    ["Season", orNotKnown(route.season)],
    ["Steepest", orNotKnown(route.steepest)],
    ["Aspects", listText(route.aspects)],
    ["Turn around", orNotKnown(route.turn_around)],
  ];
}
