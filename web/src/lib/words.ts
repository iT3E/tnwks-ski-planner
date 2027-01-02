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
  return m ? h + " h " + String(m).padStart(2, "0") : h + " h";
}
export function spokenDuration(min: number): string {
  const h = Math.floor(min / 60);
  const m = min % 60;
  const hours = h ? h + (h === 1 ? " hour" : " hours") : "";
  return [hours, m ? m + (m === 1 ? " minute" : " minutes") : ""].filter(Boolean).join(" ") || "0 minutes";
}

/** The same sentence with each time in full words, for a screen reader: "2 h 05" is "2 hours 5 minutes". */
export const spokenTimes = (text: string) =>
  text.replace(/\b(\d+) h(?: (\d\d))?\b|\b(\d+) min\b/g, (_, h?: string, m?: string, only?: string) =>
    spokenDuration(Number(h ?? 0) * 60 + Number(m ?? only ?? 0)),
  );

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
  return (summary.items ?? []).length + (summary.ratings_not_shown ?? []).length > 0;
}
const fresh = (summary: Summary | null | undefined, now: number): summary is Summary =>
  !!summary && !over(summary, now);
/** A bit longer than a read of the results can take. */
export const HOLD_MS = 25_000;
/**
 * At good_until the page reads again. When one of two High ratings ends, the other stays in
 * sight until the new answer is there, and not longer than this. Its own end still holds.
 */
const holds = (summary: Summary | null | undefined, now: number): summary is Summary =>
  !!summary && (!over(summary, now) || now < Date.parse(summary.good_until ?? "") + HOLD_MS);
export const secure = (url: string | null | undefined): url is string => !!url?.startsWith("https://");

/** A rating is shown only with all of its credit. */
export function whole(credit: Partial<Credit> | null | undefined): credit is Credit {
  if (!secure(credit?.url)) return false;
  const { center, rating, issued_at, valid_from, valid_to, line } = credit;
  return [center, rating, issued_at, valid_from, valid_to, line].every(Boolean);
}
const SLOPE_NOT_KNOWN = "Slope above not known";
/**
 * The classes beside a rating. The server says if the slope above is known. Without a clear
 * "known" the notice stands beside the class, and the place has no rank. A "known" beside a
 * reason about the slope is not clear. "No rank" stands before each reason. A class without its
 * notes, or without the words that it is ours, does not show.
 */
export function terrainClasses(credit: Partial<Credit>) {
  return (credit.classes ?? [])
    .filter((c) => c.text && c.ours && c.notes?.length)
    .map((c) => {
      const reasons = c.no_rank ?? [];
      const isKnown =
        c.slope_above?.state === "known" && !reasons.some((r) => /slope above/i.test(r));
      const isSaid = reasons.some((r) => r.startsWith("No rank"));
      return {
        ...c,
        notice: c.slope_above?.notice || (isKnown ? null : SLOPE_NOT_KNOWN),
        no_rank: isSaid || (isKnown && !reasons.length) ? reasons : ["No rank", ...reasons],
      };
    });
}
type Item = Summary["items"][number];
export const danger = (item: Item) => item.credit !== null || item.kind === "published_danger";
// Our own sentence about a rating also has to say that it is ours.
const credited = (item: Item) => !danger(item) || (whole(item.credit) && !!item.credit.ours);

/** High or Extreme, as a word or as a number, in the way of the server. */
export function soundsHigh(rating: string): boolean {
  return /\b(high|extreme)\b/i.test(rating) || /(^|[^\d.])[45](?!\d)/.test(rating);
}
/** A published word that is surely under High. All others can be High. */
export function surelyBelow(rating: string): boolean {
  if (soundsHigh(rating)) return false;
  return /\b(low|moderate|considerable)\b/i.test(rating) || /^\s*[1-3]\s*$/.test(rating);
}
type Term = { valid_from: string | null; valid_to: string | null } | null | undefined;
/** This hour of the day in the mountains. */
function dayHour(day: string, hour: number): number {
  // The zone is 8 hours behind in winter and 7 in summer.
  const at = Date.parse(day + "T15:00:00Z");
  const there = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/Los_Angeles",
    hour: "numeric",
    hourCycle: "h23",
  });
  return at - (Number(there.format(at)) - hour) * 3600000;
}
/** The ski hours of a day, as on the server: 7 AM to 5 PM. */
export const dayStart = (day: string) => dayHour(day, 7);
export const dayEnd = (day: string) => dayHour(day, 17);
/**
 * Is a rating outside of its own valid time? This does not hang on the server, because a
 * page can be old. A time that is missing or that nobody can read hides nothing. The start
 * counts for the shown day and not for this moment: a rating that is or may be High shows
 * when it starts before the ski hours of that day are over, also the evening before. One
 * that is surely below High ("below") shows when it holds from the start of the ski hours.
 */
export function outOfTerm(
  term: Term,
  now: number,
  day?: string,
  below = false,
): "early" | "late" | null {
  if (now >= Date.parse(term?.valid_to ?? "")) return "late";
  const from = Date.parse(term?.valid_from ?? "");
  if (!(now < from)) return null;
  if (day && (below ? from <= dayStart(day) : from < dayEnd(day))) return null;
  return "early";
}
const creditOut = (credit: Credit | null, now: number, day?: string) =>
  outOfTerm(credit, now, day, !!credit && surelyBelow(credit.rating));
/** Only a clear "no" of the server says that a rating is not High. */
const possibly = (row: NotUsable) => row.may_be_high !== false;
const rowOut = (row: NotUsable, now: number, day?: string) =>
  outOfTerm(row.source, now, day, !possibly(row));
/**
 * Every published word that is not surely under High belongs to the top, also one that the
 * page does not know. Only "No rating" does not: it stands in the lower list with its credit.
 */
const top = (credit: Partial<Credit> | null | undefined) =>
  whole(credit) && !surelyBelow(credit.rating) && !/^\s*no rating\s*$/i.test(credit.rating);

/**
 * The sentences that the page may show now. After good_until a fact is too old. One
 * without a link to its source stays out. A High rating is not here: summaryTop has it.
 */
export function summaryItems(
  summary: Summary | null | undefined,
  now: number,
  day?: string,
): Item[] {
  if (!fresh(summary, now)) return [];
  return (summary.items ?? [])
    .filter(credited)
    .filter((item) => !danger(item) || !(top(item.credit) || creditOut(item.credit, now, day)))
    .map((item) => {
      const sources = (item.sources ?? []).filter((s) => secure(s.url));
      // The credit of a rating is complete here, and it is a source with a link.
      if (item.credit && !sources.length)
        sources.push({ name: item.credit.center, place: "", url: item.credit.url });
      return { ...item, sources };
    })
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
  const places = (row.places ?? []).map((id) => names[id] ?? id).join(", ");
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

/** Something of this day belongs to the top of the page, and with it the text for after. */
export function hasTop(summary: Summary | null | undefined): boolean {
  if (!summary) return false;
  return (
    (summary.ratings_not_usable ?? []).some(possibly) ||
    (summary.items ?? []).some((item) => danger(item) && credited(item) && top(item.credit)) ||
    (summary.ratings_not_shown ?? []).some((row) => top(row.credit))
  );
}
/** The places of a box that have the same source. */
export interface HeldPart {
  key: string;
  where: string[];
  source: NotUsable["source"];
  /** About a forecast that is not out yet, when it is not so for the whole box. */
  notOut: string | null;
}
/** One box: ratings that say the same of more than one spot. */
export type Held = Pick<NotUsable, "text" | "call" | "reasons" | "official_forecast" | "may_be_high"> & {
  key: string;
  /** All places of the parts. */
  where: string[];
  parts: HeldPart[];
  notOut: string | null;
};
/**
 * Only a clear "true" of the server says it. All else says nothing. The center is the one of
 * the rating behind the row, and the place can belong to another center. So its name never
 * stands with the forecast of the day.
 */
function notOutText(row: NotUsable): string | null {
  if (!possibly(row) || row.not_out !== true) return null;
  const center = typeof row.center === "string" && row.center.trim();
  const plain = "The forecast for this day is not out yet.";
  if (!center) return plain;
  return plain + " This warning is about a rating from " + center + " that ends before this ski day starts.";
}
/**
 * Ratings that may be High are one box when the warning, the call, the reasons and the link
 * are the same. Each source stays beside its own places. The others are one box only when
 * they are the same in everything.
 */
function heldKey(row: NotUsable): string {
  const { places: _p, zone: _z, band: _b, reasons, may_be_high: _m, ...rest } = row;
  const why = [...new Set((reasons ?? []).map((r) => JSON.stringify([r.code, r.text])))].sort();
  const { text, call, official_forecast: link } = row;
  return possibly(row)
    ? JSON.stringify([true, text ?? null, call ?? null, link ?? null, why])
    : JSON.stringify([false, rest, why]);
}
/** The ratings that may not show: first those that may be High, then the others. */
export function summaryHeld(
  summary: Summary | null | undefined,
  now: number,
  names: Record<string, string>,
  day?: string,
): { high: Held[]; other: Held[] } {
  const found = new Map<string, Held>();
  for (const row of (holds(summary, now) && summary.ratings_not_usable) || []) {
    if (rowOut(row, now, day)) continue;
    const key = heldKey(row);
    const held = found.get(key) ?? {
      key,
      text: row.text,
      call: row.call,
      reasons: row.reasons ?? [],
      official_forecast: secure(row.official_forecast) ? row.official_forecast : null,
      may_be_high: possibly(row),
      where: [],
      parts: [],
      notOut: null,
    };
    found.set(key, held);
    const where = heldWhere(row, names);
    if (!held.where.includes(where)) held.where.push(where);
    const source = row.source ?? null;
    const notOut = notOutText(row);
    const partKey = JSON.stringify([source, notOut]);
    let part = held.parts.find((p) => p.key === partKey);
    if (!part) held.parts.push((part = { key: partKey, where: [], source, notOut }));
    if (!part.where.includes(where)) part.where.push(where);
  }
  const all = [...found.values()].map((held) => {
    // Once for the box when it is so for each place, or else only beside those places.
    const notOut = held.parts[0]?.notOut;
    if (!notOut || held.parts.some((p) => p.notOut !== notOut)) return held;
    return { ...held, notOut, parts: held.parts.map((p) => ({ ...p, notOut: null })) };
  });
  return {
    high: all.filter((h) => h.may_be_high),
    other: fresh(summary, now) ? all.filter((h) => !h.may_be_high) : [],
  };
}

/** What stands in place of the sentences and the ratings when their time is over. */
export function summaryAfter(
  summary: Summary | null | undefined,
  now: number,
): { text: string; links: string[] } | null {
  const after = summary?.after_good_until;
  if (!summary || !after || !over(summary, now)) return null;
  return { text: after.text, links: (after.official_forecasts ?? []).filter(secure) };
}

/**
 * How many sentences about the weather stay out because no source of theirs has a link.
 * The page says that number. summaryRatings counts those about a rating.
 */
export function summaryUnsourced(summary: Summary | null | undefined, now: number): number {
  if (!fresh(summary, now)) return 0;
  return (summary.items ?? []).filter(
    (item) => !danger(item) && !(item.sources ?? []).some((s) => secure(s.url)),
  ).length;
}

export type Rating = {
  places: string[];
  zone: string | null;
  band: string | null;
  conflict?: boolean;
  credit: Credit;
};
/**
 * The published ratings under High that no sentence shows, and how many the page has to
 * leave out because their credit is not complete. The page says that number.
 */
export function summaryRatings(
  summary: Summary | null | undefined,
  now: number,
  day?: string,
): { list: Rating[]; missing: number } {
  if (!fresh(summary, now)) return { list: [], missing: 0 };
  const all = (summary.ratings_not_shown ?? []).flatMap((r) =>
    whole(r.credit) ? [{ ...r, places: r.places ?? [], credit: r.credit }] : [],
  );
  const bare = (summary.items ?? []).filter((item) => danger(item) && !credited(item));
  return {
    list: all.filter((r) => !top(r.credit) && !creditOut(r.credit, now, day)),
    missing: (summary.ratings_not_shown ?? []).length - all.length + bare.length,
  };
}

/** A published rating that is not surely under High, with our sentence about it when there is one. */
export interface Published {
  key: string;
  text: string | null;
  where: string[];
  conflict: boolean;
  credit: Credit;
  /** The sources that are not the page of the credit. */
  sources: Item["sources"];
}
/** The published High ratings that hold now, Extreme first. */
export function summaryPublished(
  summary: Summary | null | undefined,
  now: number,
  names: Record<string, string>,
  day?: string,
): Published[] {
  if (!holds(summary, now)) return [];
  const found = new Map<string, Published>();
  for (const item of summary.items ?? []) {
    const { credit, text } = item;
    if (!danger(item) || !credited(item) || !credit) continue;
    if (!top(credit) || creditOut(credit, now, day)) continue;
    const sources = (item.sources ?? []).filter((x) => secure(x.url) && x.url !== credit.url);
    const key = JSON.stringify([text, credit]);
    found.set(key, { key, text, where: [], conflict: item.conflict, credit, sources });
  }
  for (const row of summary.ratings_not_shown ?? []) {
    const { credit } = row;
    if (!whole(credit) || !top(credit) || creditOut(credit, now, day)) continue;
    const key = JSON.stringify([!!row.conflict, credit]);
    const one = found.get(key) ?? {
      key,
      text: null,
      where: [],
      conflict: !!row.conflict,
      credit,
      sources: [],
    };
    const where = ratingWhere(row, (row.places ?? []).map((id) => names[id] ?? id)) || NO_PLACE;
    if (!one.where.includes(where)) one.where.push(where);
    found.set(key, one);
  }
  const first = ({ credit: { rating } }: Published) =>
    /extreme|5/i.test(rating) ? 0 : soundsHigh(rating) ? 1 : 2;
  return [...found.values()].sort((a, b) => first(a) - first(b));
}

export interface OutOfTerm {
  text: string;
  url: string | null;
}
/**
 * One line for each rating that is outside of its own valid time, so that it does not go
 * without a word. The line never says the rating. Those that are or may be High are apart.
 */
export function summaryTerms(
  summary: Summary | null | undefined,
  now: number,
  day?: string,
): { high: OutOfTerm[]; other: OutOfTerm[] } {
  const lines = { high: new Map<string, OutOfTerm>(), other: new Map<string, OutOfTerm>() };
  if (!holds(summary, now)) return { high: [], other: [] };
  const add = (high: boolean, out: "early" | "late" | null, term: Term, url: string | null) => {
    if (!out || !term) return;
    const at = out === "early" ? term.valid_from : term.valid_to;
    const verb = out === "early" ? "starts " : "ended ";
    const text = "An avalanche rating is not shown now. Its valid time " + verb + when(at ?? "") + ".";
    lines[high ? "high" : "other"].set(text + url, { text, url: secure(url) ? url : null });
  };
  for (const { credit } of [
    ...(summary.items ?? []).filter((item) => danger(item) && credited(item)),
    ...(summary.ratings_not_shown ?? []).filter((row) => whole(row.credit)),
  ])
    if (credit) add(top(credit), creditOut(credit, now, day), credit, credit.url);
  for (const row of summary.ratings_not_usable ?? [])
    add(possibly(row), rowOut(row, now, day), row.source, row.official_forecast);
  return {
    high: [...lines.high.values()],
    other: fresh(summary, now) ? [...lines.other.values()] : [],
  };
}

/** All that stands at the top of a screen for one day. */
export interface Top {
  published: Published[];
  possible: Held[];
  terms: OutOfTerm[];
  after: { text: string; links: string[] } | null;
}
export function summaryTop(
  summary: Summary | null | undefined,
  now: number,
  names: Record<string, string>,
  day?: string,
): Top | null {
  if (!hasTop(summary)) return null;
  const published = summaryPublished(summary, now, names, day);
  const possible = summaryHeld(summary, now, names, day).high;
  const after = published.length || possible.length ? null : summaryAfter(summary, now);
  const terms = after ? [] : summaryTerms(summary, now, day).high;
  const none = !(published.length || possible.length || terms.length || after);
  return none ? null : { published, possible, terms, after };
}
/** Each time at which something of the ratings comes or goes. */
export function summaryTimes(summary: Summary | null | undefined): number[] {
  if (!summary) return [];
  const terms: Term[] = [
    ...(summary.items ?? []).map((item) => item.credit),
    ...(summary.ratings_not_shown ?? []).map((row) => row.credit),
    ...(summary.ratings_not_usable ?? []).map((row) => row.source),
  ];
  const end = Date.parse(summary.good_until ?? "");
  const all = [summary.good_until, ...terms.flatMap((t) => [t?.valid_from, t?.valid_to])];
  return [end + HOLD_MS, ...all.map((at) => Date.parse(at ?? ""))].filter((at) => !Number.isNaN(at));
}
/** The end of each day's summary. The page needs a new answer then. */
export function summaryEnds(data: Results): number[] {
  const all = data.days.map((d) => Date.parse(d.summary?.good_until ?? ""));
  return [...new Set(all)].filter((at) => !Number.isNaN(at));
}

/** A server that says nothing has no avalanche part. A word that is new here is no "ok". */
export function avalancheState(data: Results | null): "off" | "ok" | "missing" {
  const state = data?.avalanche_state;
  if (state === undefined || state === "off") return "off";
  return state === "ok" ? "ok" : "missing";
}
/** With the part on, a day without a summary has lost its ratings too. */
export function ratingsMissing(data: Results | null, dates: string[]): boolean {
  const state = avalancheState(data);
  if (state !== "ok") return state === "missing";
  return dates.some((date) => !data?.days.find((d) => d.date === date)?.summary);
}
/** The official forecasts that the page knows: of its places, and of the server's texts. */
export function officialLinks(
  centers: ({ name: string; url: string } | null)[],
  data: Results | null,
): { name: string; url: string }[] {
  const found = new Map<string, string>();
  for (const c of centers) if (c && secure(c.url)) found.set(c.url, c.name);
  for (const day of data?.days ?? [])
    for (const url of day.summary?.after_good_until?.official_forecasts ?? [])
      if (secure(url) && !found.has(url)) found.set(url, url.replace(/^https:\/\/(www\.)?/, ""));
  return [...found].map(([url, name]) => ({ name, url }));
}
