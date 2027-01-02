// What the one screen shows: a day, a place and its numbers. The server makes the pick,
// and nothing here makes one. A number that is not known is null, and never 0.
import type { Call, Resort, Results, Row } from "./api.ts";
import { ageOf, ago, clock, duration, known, spokenDuration } from "./words.ts";

/** The answer of the server for each day: undefined while it is on its way, null when it failed. */
export type Calls = Record<string, Call | null | undefined>;

/** "pick" has numbers. "home" is a day that is not worth a drive, as the server says. */
export type State = "pick" | "place" | "closed" | "home" | "unknown" | "waits";

export interface Shown {
  date: string;
  state: State;
  /** The place with these numbers, or null when there is none. */
  id: string | null;
  inches: number | null;
}

/** The server looked at the places, and none of them is worth it or can be reached. The other
 * reasons say that something is not known, so those days are no "Stay home". */
const HOME = new Set<Call["reason"]>(["no_new_snow", "no_resort_in_limits", "no_open_resort"]);

export const removedBy = (call: Call | null | undefined, id: string) =>
  call?.ranking.find((r) => r.id === id)?.removed ?? null;

export interface At {
  /** All forecasts are too old, as this page or the server says. */
  isTooOld: boolean;
  now: number;
  /** From this age on, a report says nothing about today. */
  reportHours: number;
}

/** What is known of a place that may be closed. The server has the word. While it has given no
 * answer, the report of the place has it. "old" is a report of closed lifts that is too old: it
 * is not known if they are closed still. */
export function shut(
  row: Row | undefined,
  call: Call | null | undefined,
  id: string,
  at: At,
): "closed" | "old" | null {
  if (call) return removedBy(call, id) === "closed" ? "closed" : null;
  const report = row?.report;
  if (report?.state !== "read" || report.fields.open_status !== "closed") return null;
  const { time } = report.fields;
  return time && at.now - Date.parse(time) <= at.reportHours * 3_600_000 ? "closed" : "old";
}

/** If the page or the server says that the forecasts are too old. One of them can have a wrong
 * clock, so the word of one is enough. */
export const tooOld = (data: Results, now: number, calls: Calls) =>
  ageOf(data, now) === "too_old" ||
  Object.values(calls).some((c) => c?.reason === "forecasts_too_old");

/** One day: of the pick, or of the place that a person chose. */
export function shownOn(
  day: { date: string; resorts: Row[] },
  call: Call | null | undefined,
  chosen: string | null,
  at: At,
): Shown {
  const { date } = day;
  const none = { date, id: chosen, inches: null };
  if (at.isTooOld) return { ...none, state: "unknown" };
  const row = (id: string) => day.resorts.find((r) => r.id === id);
  const inches = (id: string) => row(id)?.median_in ?? null;
  const isShut = chosen ? shut(row(chosen), call, chosen, at) : null;
  if (isShut === "closed") return { ...none, state: "closed" };
  if (call === undefined) return { ...none, state: "waits" };
  if (isShut) return { ...none, state: "unknown" };
  if (chosen) {
    const snow = inches(chosen);
    return { date, id: chosen, inches: snow, state: known(snow) ? "place" : "unknown" };
  }
  if (call?.pick) return { date, state: "pick", id: call.pick, inches: inches(call.pick) };
  return { ...none, state: call && HOME.has(call.reason) ? "home" : "unknown" };
}

/** The drive from the first start, as on the page with the details. */
export const driveOf = (call: Call | null | undefined, id: string | null) =>
  id ? (call?.drives[0]?.minutes?.[id] ?? null) : null;

export const driveText = (min: number) =>
  min >= 60 && min % 60 ? duration(min) + " min" : duration(min);

export interface Line {
  id: string;
  name: string;
  inches: number | null;
  minutes: number | null;
  isClosed: boolean;
  /** Over the longest drive, or with no drive time: the rule takes such a place out. */
  isOut: boolean;
}

/** The places of a day: the pick first, then the most snow. Those that the rule took out come
 * after, and the closed ones last. */
export function linesOf(
  resorts: Resort[],
  rows: Row[],
  call: Call | null | undefined,
  at: At,
): Line[] {
  const lines = resorts.map((resort) => {
    const removed = removedBy(call, resort.id);
    const row = rows.find((r) => r.id === resort.id);
    const isShut = shut(row, call, resort.id, at);
    const isClosed = isShut === "closed";
    return {
      id: resort.id,
      name: resort.name,
      inches: isShut || at.isTooOld ? null : (row?.median_in ?? null),
      minutes: driveOf(call, resort.id),
      isClosed,
      isOut: removed !== null && !isClosed,
    };
  });
  const group = (l: Line) => (l.id === call?.pick ? 0 : l.isClosed ? 3 : l.isOut ? 2 : 1);
  const far = (l: Line) => l.minutes ?? Number.POSITIVE_INFINITY;
  return lines.sort(
    (a, b) =>
      group(a) - group(b) ||
      (b.inches ?? -1) - (a.inches ?? -1) ||
      (far(a) === far(b) ? 0 : far(a) - far(b)) ||
      a.name.localeCompare(b.name),
  );
}

/** What is old or missing, in one short line, or null when all is there. */
export function gapsOf(at: {
  data: Results;
  now: number;
  /** The last read failed, and the numbers are from this time. */
  since: number | null;
  shown: Shown;
  row: Row | undefined;
  /** All places of the day. A day at home rests on each of them that is not out. */
  rows: Row[];
  call: Call | null | undefined;
  isTooOld: boolean;
}): string | null {
  const { data, now, shown, row, call } = at;
  if (shown.state === "waits") return null;
  const age = ageOf(data, now);
  if (age === "too_old") return "The forecasts are too old. Read " + ago(data.run_at, now) + ".";
  // By the clock of this device they are new, so their age is not known here.
  if (at.isTooOld) return "The forecasts are too old.";
  const gaps: string[] = [];
  if (call === null) gaps.push("No answer from our server.");
  else if (call?.reason === "drives_not_known") gaps.push("No drive times now.");
  else if (call?.reason === "no_forecast") gaps.push("No forecast for this day.");
  if (at.since) gaps.push("Not read again since " + clock(new Date(at.since).toISOString()) + ".");
  else if (age === "old") gaps.push("Read " + ago(data.run_at, now) + ".");
  if (row && shown.state !== "closed") {
    const all = Object.keys(row.votes).length;
    if (row.votes_arrived < all) gaps.push(row.votes_arrived + " of " + all + " forecasts.");
    if (call && call.reason !== "drives_not_known" && driveOf(call, row.id) === null)
      gaps.push("No drive time.");
  }
  if (shown.state === "home" && call) {
    const why = (r: Row) => removedBy(call, r.id);
    const left = at.rows.filter((r) => why(r) === null || why(r) === "drive_not_known");
    const arrived = (r: Row) => r.votes_arrived / Object.keys(r.votes).length;
    const least = left.toSorted((a, b) => arrived(a) - arrived(b))[0];
    if (least && arrived(least) < 1)
      gaps.push(least.votes_arrived + " of " + Object.keys(least.votes).length + " forecasts.");
    if (left.some((r) => why(r) === "drive_not_known")) gaps.push("No drive time.");
  }
  // What is not known always has the mark. That tells it from a plain day at home.
  if (shown.state === "unknown" && !gaps.length) gaps.push("No forecast for this day.");
  return gaps.length ? gaps.join(" ") : null;
}

/** A whole number, as on the picture. */
export const whole = (inches: number) => String(Math.round(inches));
export const spokenInches = (inches: number) => {
  const text = String(Number(inches.toFixed(1)));
  return text + (text === "1" ? " inch" : " inches") + " of new snow";
};

/** All that the eye gets from a place, for the ear. */
export function spoken(shown: Shown, name: string | null, minutes: number | null): string {
  if (shown.state === "waits") return "Reading the forecasts";
  if (shown.state === "home") return "Stay home";
  const parts = [name ?? "No pick"];
  if (shown.state === "closed") parts.push("closed");
  else parts.push(known(shown.inches) ? spokenInches(shown.inches) : "snow not known");
  if (known(minutes)) parts.push(spokenDuration(minutes) + " of driving");
  return parts.join(", ");
}

/** The height of a bar in percent. A week with little snow has low bars. */
export function tall(inches: number | null, all: (number | null)[]): number {
  const most = Math.max(6, ...all.map((v) => v ?? 0));
  return Math.max(0, Math.min(100, ((inches ?? 0) / most) * 100));
}
