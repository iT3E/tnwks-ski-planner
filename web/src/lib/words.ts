// The words of the page, from the numbers of the server. Nothing here decides a
// pick: rules.py on the server does.
import type { Call, Center, Credit, NotUsable, Report, Results, Row, Summary } from "./api.ts";

export const CENTER_NAMES: Record<Center, { short: string; long: string }> = {
  ecmwf: { short: "Europe", long: "European center (ECMWF)" },
  noaa: { short: "US", long: "United States (NOAA)" },
  canada: { short: "Canada", long: "Canada" },
  dwd: { short: "Germany", long: "Germany (DWD)" },
  ukmo: { short: "UK", long: "United Kingdom (Met Office)" },
};

type Maybe = number | null | undefined;
export const known = (v: Maybe): v is number => v !== null && v !== undefined;
/** Snow always has one decimal, because the rule compares that number. */
export const inches = (v: Maybe) => (known(v) ? v.toFixed(1) : null);
export const feet = (v: number) => Math.round(v).toLocaleString("en-US") + " ft";
export const metersToFeet = (m: number) => m * 3.28084;

/** One line for the runs of a level with no name. The map still shows them all. */
export function unnamedRuns(runs: { area: boolean; points: number[] }[]): string | null {
  if (!runs.length) return null;
  const long = (p: number[]) => {
    let sum = 0;
    for (let i = 2; i < p.length; i += 2) sum += Math.hypot(p[i] - p[i - 2], p[i + 1] - p[i - 1]);
    return sum;
  };
  const what = runs.every((r) => r.area)
    ? "open bowl"
    : runs.every((r) => !r.area && long(r.points) < 300) // meters
      ? "short connector"
      : "run";
  return runs.length + " " + what + (runs.length > 1 ? "s" : "") + " with no name";
}

export function duration(min: number): string {
  const h = Math.floor(min / 60);
  const m = min % 60;
  if (!h) return m + " min";
  return m ? h + " h " + m : h + " h";
}
export function spokenDuration(min: number): string {
  const h = Math.floor(min / 60);
  const m = min % 60;
  const hours = h ? h + (h === 1 ? " hour" : " hours") : "";
  return [hours, m ? m + " minutes" : ""].filter(Boolean).join(" ") || "0 minutes";
}

const day = (date: string, options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat("en-US", { timeZone: "UTC", ...options }).format(
    new Date(date + "T12:00:00Z"),
  );
export const weekday = (date: string) => day(date, { weekday: "short" });
export const dayNumber = (date: string) => day(date, { day: "numeric" });
export const longDay = (date: string) =>
  day(date, { weekday: "long", month: "long", day: "numeric" });

export function ago(iso: string, now: number): string {
  const min = Math.max(0, Math.round((now - Date.parse(iso)) / 60000));
  if (min < 60) return min + " min ago";
  const h = Math.round(min / 60);
  return h < 48 ? h + (h === 1 ? " hour ago" : " hours ago") : Math.round(h / 24) + " days ago";
}
export const clock = (iso: string) =>
  new Intl.DateTimeFormat("en-US", {
    timeZone: "America/Los_Angeles",
    weekday: "short",
    hour: "numeric",
    minute: "2-digit",
  })
    .format(new Date(iso))
    .replace(/[\s,]+/g, " ");

const REMOVED: Record<string, string> = {
  over_limit: "over your limit",
  closed: "says it is closed",
  drive_not_known: "drive not known",
};
/** Why the rule left a resort out, in a few words, or null. */
export function removedText(call: Call | null, id: string): string | null {
  const removed = call?.ranking.find((r) => r.id === id)?.removed;
  return removed ? (REMOVED[removed] ?? "left out by the rule") : null;
}

/** What the call says about a resort that a person opened and that is not the pick. */
export function standing(call: Call | null, id: string, names: Record<string, string>): string {
  if (!call) return "Add your start to see the drive and the pick.";
  const removed = removedText(call, id);
  const instead = call.pick ? "The pick is " + names[call.pick] + "." : "There is no pick for this day.";
  if (removed) return "Not in the choice: " + removed + ". " + instead;
  if (call.pick && call.runner_up === id) return instead + " This one is next if the pick is closed.";
  return instead;
}

export type Age = "new" | "old" | "too_old";
export function ageOf(data: Results, now: number): Age {
  const hours = (now - Date.parse(data.run_at)) / 3600000;
  if (!(hours <= data.too_old_after_hours)) return "too_old";
  return hours > data.old_after_hours ? "old" : "new";
}

export const NO_PICK: Record<Exclude<Call["reason"], "pick">, [string, string]> = {
  no_new_snow: ["No clear pick", "No resort in your limit gets much new snow on this day."],
  no_resort_in_limits: ["Nothing in your drive limit", "Raise the limit, or choose another day."],
  no_open_resort: ["No resort is open", "Each resort in your limit says that it is closed."],
  drives_not_known: [
    "Drives not known",
    "Our router gave no answer, so there is no pick. Try again in a minute.",
  ],
  no_forecast: ["No forecast for this day", "No weather center gave a value for your resorts."],
  forecasts_too_old: [
    "The forecasts are too old",
    "There is no pick until the next read of the weather centers works.",
  ],
};

const UNKNOWN: Record<string, string> = {
  open_status_not_known: "the resort is open",
  pass_status_not_known: "the pass is open",
};
const STEPS: Record<string, string> = {
  report_old_or_contradicts_itself: "The report of the resort is old or contradicts itself.",
  missed_yesterday: "Yesterday's forecast missed by more than a factor of two.",
};
export function confidenceText(call: Call): string {
  const steps = call.confidence_steps;
  const unknown = steps.filter((s) => UNKNOWN[s]).map((s) => UNKNOWN[s]);
  const said = steps.filter((s) => STEPS[s]).map((s) => STEPS[s]);
  if (unknown.length) said.unshift("We cannot check yet if " + unknown.join(" and if ") + ".");
  return said.join(" ");
}

/** The words for a report that counts zero lifts or trails, or null. */
export function noneOpen(report: Report, oldAfterHours: number, now: number): string | null {
  const f = report.fields;
  if (report.state !== "read" || !f.none_open) return null;
  // The count has its own time. With none, our read tells if it is too old, and
  // the page does not show that time as the time of the count.
  const at = f.none_open_time ?? f.read_at;
  if (!at || !(now - Date.parse(at) <= oldAfterHours * 3600000)) return null;
  const what = f.none_open === "lifts" ? "0 lifts running" : "0 trails open";
  const when = f.none_open_time
    ? ", as of " + clock(f.none_open_time)
    : ". The resort gives no time for it";
  return "Report: " + what + when + ". Check before you go.";
}

/** What the page can say about the lifts today: a count, or null for not known. */
export function liftsOpen(report: Report, oldAfterHours: number, now: number): string | null {
  const f = report.fields;
  if (report.state !== "read" || !f.time || !known(f.lifts_open)) return null;
  if (now - Date.parse(f.time) > oldAfterHours * 3600000) return null;
  return f.lifts_open + " lifts open, as of " + clock(f.time);
}

/** Less than this is no reason to name a resort. */
export const WORTH_IN = 0.5;

/** The most new snow of one resort on this day, to compare the days. */
export function most(rows: Row[]): number | null {
  const all = rows.map((r) => r.median_in).filter(known);
  return all.length ? Math.max(...all) : null;
}

/**
 * The time of the summary is over. With no time, a sentence or a rating is over at once.
 * The list of ratings that may not show can have no end: it holds nothing that gets old.
 */
function over(summary: Summary, now: number): boolean {
  if (summary.good_until) return !(now < Date.parse(summary.good_until));
  return summary.items.length + (summary.ratings_not_shown ?? []).length > 0;
}
const fresh = (summary: Summary | null | undefined, now: number): summary is Summary =>
  !!summary && !over(summary, now);
export const secure = (url: string | null | undefined): url is string => !!url?.startsWith("https://");

/** A rating is shown only with all of its credit. */
export function whole(credit: Partial<Credit> | null | undefined): credit is Credit {
  if (!secure(credit?.url)) return false;
  const { center, rating, issued_at, valid_from, valid_to, line } = credit;
  return [center, rating, issued_at, valid_from, valid_to, line].every(Boolean);
}
type Item = Summary["items"][number];
export const danger = (item: Item) => item.credit !== null || item.kind === "published_danger";
// Our own sentence about a rating also has to say that it is ours.
const credited = (item: Item) => !danger(item) || (whole(item.credit) && !!item.credit.ours);

/**
 * The sentences that the page may show now. After good_until a fact is too old. One
 * without a link to its source stays out.
 */
export function summaryItems(summary: Summary | null | undefined, now: number): Item[] {
  if (!fresh(summary, now)) return [];
  return summary.items
    .filter(credited)
    .map((item) => ({ ...item, sources: item.sources.filter((s) => secure(s.url)) }))
    .filter((item) => item.sources.length > 0);
}

const BANDS: Record<string, string> = {
  below_treeline: "Below treeline",
  near_treeline: "Near treeline",
  above_treeline: "Above treeline",
};
/** A value that the page does not know stays as it is, so that no rating is lost. */
export function bandName(band: string): string {
  return BANDS[band] ?? band;
}
/** Where a published rating holds, such as "Zone 1, near treeline". */
export function ratingWhere(rating: Pick<Rating, "zone" | "band">, places: string[]): string {
  const { zone, band } = rating;
  const name = band && (zone && band in BANDS ? bandName(band).toLowerCase() : bandName(band));
  return [zone, name, ...places].filter(Boolean).join(", ");
}

export const NO_PLACE = "Place not known";
/** Where a rating that may not show belongs. It says so when nobody can tell the place. */
export function heldWhere(
  row: Pick<NotUsable, "places" | "zone" | "band">,
  names: Record<string, string>,
): string {
  const places = row.places.map((id) => names[id] ?? id).join(", ");
  const band = row.band && (row.band in BANDS ? bandName(row.band).toLowerCase() : row.band);
  return [places || NO_PLACE, row.zone, band].filter(Boolean).join(", ");
}

/** "5:00 PM Wednesday, January 13", in the form of the credit lines of the server. */
function when(iso: string): string {
  const part = (options: Intl.DateTimeFormatOptions) =>
    new Intl.DateTimeFormat("en-US", { timeZone: "America/Los_Angeles", ...options })
      .format(new Date(iso))
      .replace(/\s/g, " ");
  const time = part({ hour: "numeric", minute: "2-digit" });
  return time + " " + part({ weekday: "long", month: "long", day: "numeric" });
}
/** Who published it and when. A part that is missing is said to be not known. */
export function sourceText(source: NotUsable["source"]): string | null {
  if (!source) return null;
  const at = (iso: string | null) => (iso && !Number.isNaN(Date.parse(iso)) ? when(iso) : null);
  const [issued, from, to, read] = [
    at(source.issued_at),
    at(source.valid_from),
    at(source.valid_to),
    at(source.read_at),
  ];
  let valid = "Valid time not known";
  if (from && to) valid = "Valid " + from + " to " + to;
  else if (from) valid = "Valid from " + from + ", end not known";
  else if (to) valid = "Valid to " + to + ", start not known";
  return (
    [
      "Source: " + (source.center || "name not known"),
      issued ? "Issued " + issued : "Issue time not known",
      valid,
      read ? "Read " + read : "Read time not known",
    ].join(". ") + "."
  );
}

/** These stand at the top of the page, and with them the text for after their end. */
export function mayBeHigh(summary: Summary | null | undefined): boolean {
  return (summary?.ratings_not_usable ?? []).some((row) => row.may_be_high);
}
/** Ratings that say the same of more than one spot. */
export type Held = Omit<NotUsable, "places" | "zone" | "band"> & { key: string; where: string[] };
/** The ratings that may not show: first those that may be High, then the others. */
export function summaryHeld(
  summary: Summary | null | undefined,
  now: number,
  names: Record<string, string>,
): { high: Held[]; other: Held[] } {
  const found = new Map<string, Held>();
  for (const row of (fresh(summary, now) && summary.ratings_not_usable) || []) {
    const { places: _places, zone: _zone, band: _band, ...same } = row;
    const key = JSON.stringify(same);
    const held = found.get(key) ?? {
      ...same,
      official_forecast: secure(row.official_forecast) ? row.official_forecast : null,
      key,
      where: [],
    };
    const where = heldWhere(row, names);
    if (!held.where.includes(where)) held.where.push(where);
    found.set(key, held);
  }
  const all = [...found.values()];
  return { high: all.filter((h) => h.may_be_high), other: all.filter((h) => !h.may_be_high) };
}

/** What stands in place of the sentences and the ratings when their time is over. */
export function summaryAfter(
  summary: Summary | null | undefined,
  now: number,
): { text: string; links: string[] } | null {
  const after = summary?.after_good_until;
  if (!summary || !after || !over(summary, now)) return null;
  return { text: after.text, links: after.official_forecasts.filter(secure) };
}

/**
 * How many sentences about the weather stay out because no source of theirs has a link.
 * The page says that number. summaryRatings counts those about a rating.
 */
export function summaryUnsourced(summary: Summary | null | undefined, now: number): number {
  if (!fresh(summary, now)) return 0;
  return summary.items.filter((i) => !danger(i) && !i.sources.some((s) => secure(s.url))).length;
}

export type Rating = {
  places: string[];
  zone: string | null;
  band: string | null;
  conflict?: boolean;
  credit: Credit;
};
/**
 * The published ratings that no sentence shows, and how many the page has to leave out
 * because their credit is not complete. The page says that number.
 */
export function summaryRatings(
  summary: Summary | null | undefined,
  now: number,
): { list: Rating[]; missing: number } {
  if (!fresh(summary, now)) return { list: [], missing: 0 };
  const all = summary.ratings_not_shown ?? [];
  const list = all.flatMap((r) => (whole(r.credit) ? [{ ...r, credit: r.credit }] : []));
  const shown = summaryItems(summary, now).filter(danger).length;
  return { list, missing: all.length - list.length + summary.items.filter(danger).length - shown };
}
