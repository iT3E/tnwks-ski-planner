// What stands behind the call, one level deeper with each tap: the reason, its
// numbers, and where each number comes from. All of it is in the answers of the
// server. Nothing here makes or changes a pick.

import type { Call, Center, Flip, Report, Resort, Row, Vote } from "./api.ts";
import { ago, clock, duration, feet, inches, known, NO_PICK } from "./words.ts";

/** Only a web address may become a link. */
export const link = (url: string | null | undefined) => (url?.startsWith("https://") ? url : null);

const ranked = (call: Call | null, id: string) => call?.ranking.find((r) => r.id === id);

export function votesHead(call: Call | null, row: Row): string {
  const rank = ranked(call, row.id);
  if (!rank || rank.removed) return row.votes_arrived + " of 5 forecasts have a value";
  return rank.backers.length + " of " + row.votes_arrived + " forecasts put it near their best";
}

/** The best value of each center at a resort that the rule could choose. */
export function bestOf(call: Call | null, center: Center): number | null {
  return call?.centers?.[center]?.best_in ?? null;
}

/** How the snow stands against the other resorts that the rule could choose. */
export function snowText(call: Call | null, row: Row, mid_ft: number): string {
  const rank = ranked(call, row.id);
  const own = row.median_in;
  if (!call || !rank || rank.removed || !known(own))
    return "The middle one of the forecasts, at " + feet(mid_ft);
  const more = call.ranking.filter(
    (r) => r.id !== row.id && !r.removed && known(r.median_in) && r.median_in > own,
  ).length;
  if (!more) return "No resort in your limit gets more";
  return more === 1 ? "1 resort in your limit gets more" : more + " resorts in your limit get more";
}

const STATES: Record<string, string> = {
  in_the_limit: "in the limit",
  close_to_the_limit: "close to the limit",
  over_the_limit: "over the limit",
  not_known: "not known",
};
export const stateText = (state: string | undefined) => STATES[state ?? "not_known"] ?? "not known";

/** The new snow at a height, between two steps of the table of the server. */
export function snowAt(table: [number, number][] | null | undefined, height: number): number | null {
  const first = table?.[0];
  const last = table?.[table.length - 1];
  if (!table || !first || !last) return null;
  if (height <= first[0]) return first[1];
  for (let i = 1; i < table.length; i++) {
    const [a, b] = [table[i - 1], table[i]];
    if (a && b && height <= b[0]) return a[1] + ((b[1] - a[1]) * (height - a[0])) / (b[0] - a[0]);
  }
  return last[1];
}

/** New snow at the top, the middle and the base. Null when we have no estimate. */
export function heights(resort: Resort, row: Row): { name: string; ft: number; snow: number | null }[] {
  const at = (ft: number) => snowAt(row.snow_by_elevation, ft);
  return [
    { name: "Top", ft: resort.top_ft, snow: at(resort.top_ft) },
    // The middle height is where the forecasts are read, so it has their number.
    { name: "Middle", ft: resort.mid_ft, snow: row.median_in },
    { name: "Base", ft: resort.base_ft, snow: at(resort.base_ft) },
  ];
}

/** When the model of a forecast ran. */
export function runText(vote: Vote, now: number): string {
  if (!vote.source_time) return "not known";
  const guess = vote.source_time_basis === "estimated" ? " (our estimate, the source gives no time)" : "";
  return clock(vote.source_time) + ", " + ago(vote.source_time, now) + guess;
}

/** The newest report that we may show: an old one, or one with no time, has no numbers. */
export function reportFacts(report: Report, oldAfterHours: number, now: number): { head: string; facts: [string, string][] } {
  const f = report.fields;
  if (report.state !== "read") return { head: "We do not read the report of this resort.", facts: [] };
  if (!f.read_at) return { head: "We could not read the report of this resort.", facts: [] };
  if (!f.time) return { head: "The report gives no time, so we do not use its numbers.", facts: [] };
  if (!(now - Date.parse(f.time) <= oldAfterHours * 3600000))
    return { head: "The report is from " + clock(f.time) + ". That is too old to use.", facts: [] };
  const facts: [string, string][] = [];
  const add = (name: string, value: number | null | undefined, unit = "") => {
    if (known(value)) facts.push([name, unit ? inches(value) + unit : String(value)]);
  };
  add("New snow, 24 hours", f.new_24h_in, " in");
  add("New snow, 48 hours", f.new_48h_in, " in");
  add("New snow, 72 hours", f.new_72h_in, " in");
  add("Snow depth, base", f.base_in, " in");
  add("Snow depth, top", f.top_in, " in");
  add("Open lifts", f.lifts_open);
  add("Open trails", f.trails_open);
  return { head: "Report of the resort, " + clock(f.time), facts };
}

export function openHead(report: Report): string {
  const status = report.fields.open_status;
  if (status === "open") return "The resort says it is open";
  if (status === "closed") return "The resort says it is closed";
  return "We do not know if it is open";
}

export interface Part {
  what: string;
  answer: string;
  now: boolean;
}

/** Neighbors with the same answer, as one part. */
function parts(list: Flip[]): Flip[][] {
  const out: Flip[][] = [];
  for (const one of list) {
    const part = out[out.length - 1];
    if (part?.[0] && part[0].pick === one.pick && part[0].reason === one.reason) part.push(one);
    else out.push([one]);
  }
  return out;
}

function answerOf(one: Flip, names: Record<string, string>): string {
  if (one.pick) return names[one.pick] ?? one.pick;
  return one.reason === "pick" ? "No clear pick" : NO_PICK[one.reason][0];
}

/** The same rule with less snow at the pick. Empty when there is no pick. */
export function lessSnow(call: Call, names: Record<string, string>): Part[] {
  return parts(call.flips?.snow ?? []).flatMap((part, i, all) => {
    const [from, to] = [part[0], part[part.length - 1]];
    if (!from || !to) return [];
    const [a, b] = [inches(from.less_in ?? 0), inches(to.less_in ?? 0)];
    const last = i === all.length - 1;
    const what =
      i === 0
        ? last || a === b
          ? "As forecast"
          : "As forecast, and up to " + b + " in less"
        : last
          ? a + " in less, or more"
          : a === b
            ? a + " in less"
            : a + " to " + b + " in less";
    return [{ what, answer: answerOf(from, names), now: i === 0 }];
  });
}

/** The same rule with another drive limit for the first start. */
export function otherLimit(call: Call, limit: number, names: Record<string, string>): Part[] {
  return parts(call.flips?.limit ?? []).flatMap((part) => {
    const [from, to] = [part[0], part[part.length - 1]];
    if (!from || !to || !known(from.limit_min) || !known(to.limit_min)) return [];
    const what =
      from.limit_min === to.limit_min
        ? "Limit of " + duration(from.limit_min)
        : "Limit of " + duration(from.limit_min) + " to " + duration(to.limit_min);
    const now = from.limit_min <= limit && limit <= to.limit_min;
    return [{ what: now ? what + ", as now" : what, answer: answerOf(from, names), now }];
  });
}
