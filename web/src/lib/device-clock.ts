import type { Results } from "./api.ts";
import { avalancheState, danger, hasTop } from "./words.ts";

/** Our own number, the same as on the server: a right clock is never this far off. */
export const CLOCK_OFF_MS = 5 * 60_000;

/**
 * Does the clock of this device fit to the one of the server? With a wrong one, a rating
 * that is over can look good. An answer with no time that we can read proves nothing, so
 * it does not fit. A clock that went back does not fit too: behind the time of the answer, or
 * behind a later time that the page has seen (back, from wentBack).
 */
export function clockFits(data: Results, cameAt: number, now: number, back = false): boolean {
  if (avalancheState(data) === "off") return true;
  const off = Math.abs(cameAt - Date.parse(data.server_time ?? ""));
  return !back && off <= CLOCK_OFF_MS && now >= cameAt - CLOCK_OFF_MS;
}

/**
 * Did the clock go back since the page last looked? latest is the latest time that it has
 * seen since the last answer. Without this, a rating that is over would come back.
 */
export function wentBack(latest: number, now: number): boolean {
  return now < latest - CLOCK_OFF_MS;
}

/**
 * The days of the answer with a rating that is or may be High. With a wrong clock nobody can
 * tell if it still holds, so the page keeps a caution with no level for these days. It looks
 * at no time at all, because the only one here is the wrong one.
 */
export function highDays(data: Results): string[] {
  return data.days.filter((d) => hasTop(d.summary)).map((d) => d.date);
}
export const HIGH_HIDDEN =
  "The last answer of our server had a rating that is or may be High. No call for this day.";

/** The results with no rating in them. The warnings that name no rating stay. */
export function withoutRatings(data: Results): Results {
  const days = data.days.map((day) => {
    const { summary } = day;
    if (!summary) return day;
    const items = (summary.items ?? []).filter((item) => !danger(item));
    return { ...day, summary: { ...summary, items, ratings_not_shown: [] } };
  });
  return { ...data, days };
}
