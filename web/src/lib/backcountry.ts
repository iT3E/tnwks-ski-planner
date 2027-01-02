// What the backcountry screen draws, in the form of docs/backcountry-page.md.
// Each function here may hide something and never adds: a gap costs a rank or a level.

import { CLOCK_OFF_MS } from "./device-clock.ts";
import { secure } from "./words.ts";

export interface Credit {
  center: string;
  zone: string;
  band: string;
  rating: string;
  danger: number;
  issued_at: string;
  valid_from: string;
  valid_to: string;
  read_at: string;
  url: string;
}
export interface Caution {
  code: string;
  name: string;
  reason: string;
  value: number | null;
  unit: string;
  limit: number | null;
  source: string;
  votes: number | null;
}
export interface Published {
  danger: number;
  word: string;
  valid_from: string;
  valid_to: string;
  credits: Credit[];
  bands_text?: string | null;
}
export interface Terrain {
  class: string | null;
  not_known?: string | null;
  slope_above?: { state: string; notice: string | null } | null;
  ours?: string | null;
  notes?: string[];
}
export interface Spot {
  place: string;
  name: string;
  rank: number | null;
  published: Published | null;
  terrain: Terrain | null;
  ours: string | null;
  cautions: Caution[];
  no_caution: string | null;
  new_snow: {
    value: number | null;
    unit: string;
    text: string;
    counted: { code: string; text: string } | null;
  };
  reasons: { code: string; text: string }[];
  high: {
    text: string;
    official_forecast: string | null;
    sources: { center?: string; url?: string }[];
  } | null;
  conflicts: { kind: string; zone?: string; danger?: number[] }[];
  official_forecast: string | null;
  notes: string[];
  // An older server does not send these. A gap never counts as good news.
  incomplete?: boolean;
  high_may_apply?: string | null;
  sources_not_read?: { count: number | null; text: string | null } | null;
}
export interface Lists {
  ski_day: string;
  /** sources: the High that may apply at a place with gaps, when there is no call. No level. */
  call: { text: string; sources?: { center?: string; url?: string }[] | null };
  ranked: Spot[];
  high_or_extreme: Spot[];
  not_ranked: Spot[];
  list_missing: string | null;
  late: string;
  good_until: string | null;
}
export const SAMPLE = "Sample data, not real conditions";
export const NO_CALL = "No call for this day";
const NO_RANK = "No rank. The data for a rank is missing. Read the official forecast";
export const WORDS: Record<number, string> = {
  1: "Low",
  2: "Moderate",
  3: "Considerable",
  4: "High",
  5: "Extreme",
};
export const CLASSES: Record<string, string> = {
  simple: "Simple",
  challenging: "Challenging",
  complex: "Complex",
};
const SLOPE = "Slope above not known";
const TERRAIN = "Terrain class not known";
const part = (code: string, text: string) => ({ code, text });
const NOT_WHOLE = part("part_missing", "No rank: some data for this place did not arrive");
const OTHERS = part("rank_held_back", "No rank: we lack data for one of the other places");
const NOT_PLACED = part(
  "rank_held_back",
  "No rank: this app can not place the rating of another place",
);
const NOT_COUNTED = "We cannot say how many of its sources we read";
const ENDED = part("ended", "This rating has ended, or we could not check its time");
const DAY_ENDED = "The ratings of this day have ended, or we could not check their time";
export const MAY_HIGH = "The rating before was High, or may have been. Read the official forecast";
export const MAY_HIGH_OTHER =
  "With other drive limits the rating was High, or may have been. Read the official forecast";

export const spotsOf = (day: Lists): Spot[] => [
  ...day.ranked,
  ...day.high_or_extreme,
  ...day.not_ranked,
];
export const isHigh = (spot: Spot) => (spot.published?.danger ?? 0) >= 4;
const time = (iso: string | null | undefined) => Date.parse(iso ?? "");

/** No credit, no rating: each reading needs its full source, and the word has to fit. */
function hasCredit(published: Published): boolean {
  const { credits, danger, word, valid_from, valid_to } = published;
  return (
    WORDS[danger] === word &&
    time(valid_from) < time(valid_to) &&
    credits?.length > 0 &&
    credits.every(
      (c) => c.center && c.zone && secure(c.url) && time(c.issued_at) && time(c.read_at),
    )
  );
}

/** Says how many sources nobody read. Only a plain zero gives no sentence. */
export function sourcesText(spot: Spot): string | null {
  const { count, text } = spot.sources_not_read ?? {};
  if (count === 0) return null;
  return typeof count === "number" && text ? text : NOT_COUNTED;
}

/** Checks a single place and drops what has no proof. */
function fair(spot: Spot): Spot {
  const reasons = [...(spot.reasons ?? [])];
  const has = (text: string) => reasons.some((r) => r.text === text);
  let { published, terrain, high } = spot;
  if (spot.incomplete) {
    // A warning stays. It is stronger than the words for a place with gaps.
    if ((published?.danger ?? 0) >= 4 && !spot.high_may_apply)
      high ??= { text: MAY_HIGH, official_forecast: spot.official_forecast, sources: [] };
    published = null;
  } else if (published && !hasCredit(published)) {
    if (published.danger >= 4 || !WORDS[published.danger])
      high ??= { text: MAY_HIGH, official_forecast: spot.official_forecast, sources: [] };
    published = null;
    reasons.push(part("no_credit", "We have no full credit for this rating"));
  }
  // "May be High" beats a milder number, so that number is hidden.
  if (high && published && published.danger < 4) published = null;
  // No published danger, no class of ours.
  if (!published) terrain = null;
  const known = terrain?.class && CLASSES[terrain.class] ? terrain : null;
  if (published && !known) {
    terrain = { class: null, not_known: TERRAIN };
    if (!has(TERRAIN)) reasons.push(part("terrain_no_data", TERRAIN));
  }
  if (known && known.slope_above?.state !== "known" && !reasons.some((r) => /slope/i.test(r.text)))
    reasons.push(part("slope_above_not_known", SLOPE));
  const isWhole = spot.incomplete === false && sourcesText(spot) !== NOT_COUNTED;
  if (published && !isHigh({ ...spot, published }) && !reasons.length && !isWhole)
    reasons.push(NOT_WHOLE);
  const isRanked = spot.rank && published && !isHigh({ ...spot, published }) && !reasons.length;
  const rank = isRanked && !high ? spot.rank : null;
  return { ...spot, reasons, published, terrain, high, rank };
}

const byName = (a: Spot, b: Spot) => a.name.localeCompare(b.name, "en");

/** Sorts a day anew after the checks. No place gets lost, none stands in two lists. */
export function fairDay(day: Lists): Lists {
  const before = spotsOf(day);
  let spots = before.map(fair);
  const isLost = spots.some((s, i) => !s.rank && before[i]?.rank);
  const isHeld = spots.some((s) => s.high);
  const isStopped = day.call.text === NO_CALL;
  // The order compares places, so a single gap or an open High ends it for all. And a day with no
  // call has no order, whatever its lists say.
  if (isLost || isHeld || isStopped)
    spots = spots.map((s) =>
      s.rank
        ? { ...s, rank: null, reasons: [...s.reasons, isHeld || isStopped ? NOT_PLACED : OTHERS] }
        : s,
    );
  const ranked = spots.filter((s) => s.rank);
  const high = spots.filter((s) => !s.rank && isHigh(s)).sort(byName);
  const rest = spots.filter((s) => !s.rank && !isHigh(s)).sort(byName);
  // At a place with gaps a High stops no rank. But when no rank is left, nobody can say that
  // there is none, so there is no call.
  const mayApply = (isLost || isHeld) && spots.some((s) => s.high_may_apply);
  const text = ranked.length
    ? day.call.text
    : mayApply || spots.some((s) => s.high || isHigh(s)) || day.call.text === NO_CALL
      ? NO_CALL
      : day.ranked.length
        ? NO_RANK
        : day.call.text;
  // When the page itself ends the call, the server has named nobody yet. Then the official forecast
  // of each place with gaps stands beside the call, and no level.
  const gaps = spots.filter((s) => s.high_may_apply && secure(s.official_forecast));
  const own = gaps.map((s) => ({ center: "Official forecast", url: s.official_forecast ?? "" }));
  const sources = text !== NO_CALL ? [] : day.call.text === NO_CALL ? (day.call.sources ?? []) : own;
  return { ...day, call: { text, sources }, ranked, high_or_extreme: high, not_ranked: rest };
}

/** True once any value of the day has run out. An unreadable end counts as passed. */
export const isOver = (day: Lists, now: number) =>
  day.good_until !== null && !(now < time(day.good_until));

/** What is left when the values ran out: names, links, and a caution for each High. */
export function withoutRatings(day: Lists): Lists {
  const bare = (s: Spot): Spot => ({
    ...s,
    rank: null,
    published: null,
    terrain: null,
    ours: null,
    cautions: [],
    no_caution: null,
    new_snow: { ...s.new_snow, value: null, counted: null, text: "New snow not known" },
    reasons: [ENDED],
    high:
      s.high || isHigh(s)
        ? { text: MAY_HIGH, official_forecast: s.official_forecast, sources: [] }
        : null,
  });
  const call = day.call.text === NO_CALL ? day.call : { text: DAY_ENDED };
  return fairDay({
    ...day,
    call,
    ranked: [],
    high_or_extreme: [],
    not_ranked: spotsOf(day).map(bare),
  });
}

/** Compares our clock with the time in the answer. When they differ, each end is a guess. */
export function clockIsRight(serverTime: string, cameAt: number, latest: number, now: number) {
  return Math.abs(cameAt - time(serverTime)) <= CLOCK_OFF_MS && now >= latest - CLOCK_OFF_MS;
}

const dotted = (text: string) => (/[.?!]$/.test(text) ? text : text + ".");
/** Cuts the opening words that the heading above it repeats. */
export function reasonText(text: string): string {
  const bare = text.replace(/^(The official danger level is missing|No data|No rank): /, "");
  return bare.charAt(0).toUpperCase() + bare.slice(1);
}
export const sentence = (text: string) => dotted(reasonText(text));

export function listed(names: string[], word = "or"): string {
  if (names.length < 2) return names.join("");
  return names.slice(0, -1).join(", ") + " " + word + " " + names[names.length - 1];
}

/** Two lines that sum up the day. */
export interface Headline {
  head: string;
  /** Set when there is no call: the cause, in bold. */
  stop?: string;
  text: string;
  /** Whose rating the first line quotes. Show its credit next to it. */
  top: Spot | null;
}
export function headline(day: Lists): Headline {
  const spots = spotsOf(day);
  const rated = spots.filter((s) => s.published);
  const top = rated.reduce<Spot | null>(
    (a, b) => (a && (a.published?.danger ?? 0) >= (b.published?.danger ?? 0) ? a : b),
    null,
  );
  const open = spots.length - rated.length;
  const missing = open
    ? " " + (open === 1 ? "One place has" : open + " places have") + " no rating."
    : "";
  if (day.list_missing) return { head: NO_CALL, text: dotted(day.list_missing), top: null };
  if (day.call.text === NO_CALL) {
    const about = spots.filter((s) => s.high);
    if (about.length) {
      const places =
        about.length === spots.length ? "each of these places" : listed(about.map((s) => s.name));
      return {
        head: NO_CALL,
        stop: dotted(about[0]?.high?.text ?? "Read the official forecast"),
        text: "It can be about " + places + ". Until this is clear, no place has a rank.",
        top: null,
      };
    }
    if (!top) return { head: NO_CALL, text: "Read the official forecast.", top: null };
    return {
      head: NO_CALL,
      stop: "The highest published rating of these places is " + top.published?.word + ".",
      text: "No place has a rank." + missing,
      top,
    };
  }
  if (!top) return { head: "No rating", text: dotted(day.call.text), top: null };
  return {
    head: top.published?.word + " danger",
    text: "The highest published rating of these places." + missing,
    top,
  };
}

/** Every center link once, however many places use it. */
export function linksOf(spots: Spot[]): { name: string; url: string }[] {
  const found = new Map<string, string>();
  for (const s of spots) {
    for (const c of [...(s.published?.credits ?? []), ...(s.high?.sources ?? [])])
      if (c.center && secure(c.url)) found.set(c.url, c.center);
    if (secure(s.official_forecast) && !found.has(s.official_forecast))
      found.set(s.official_forecast, "Official forecast");
  }
  return [...found].map(([url, name]) => ({ name, url }));
}

/** The centers to name beside the call: of each place with an open High, and of a High that may
 * apply at a place with gaps. Not the ones that stand there already with the top rating. */
export function callLinks(day: Lists, top: Spot | null): { name: string; url: string }[] {
  const found = linksOf(spotsOf(day).filter((s) => s.high));
  for (const { center, url } of day.call.sources ?? [])
    if (center && secure(url) && !found.some((l) => l.url === url)) found.push({ name: center, url });
  const shown = top?.published?.credits.map((c) => c.url) ?? [];
  return found.filter((l) => !shown.includes(l.url));
}

const TERRAIN_CODES = ["steep_ground", "slope_above", "harder_terrain_near"];
export const isWeather = (c: Caution) => !TERRAIN_CODES.includes(c.code);

/** Counts the cautions, and admits when nobody looked at the ground. */
export function cautionCount(spot: Spot): string {
  const n = spot.cautions.length;
  const count = n + (n === 1 ? " caution" : " cautions");
  if (spot.terrain?.class) return count;
  const weather = spot.cautions.every(isWeather) ? " weather" : "";
  return (n ? n + weather + count.slice(String(n).length) + ". " : "") + "Terrain not looked at";
}

const SHORT: Record<string, string> = { harder_terrain_near: "Harder terrain near" };
export const shortName = (c: Caution) => SHORT[c.code] ?? c.name;

export function amount(value: number | null, unit: string): string | null {
  if (value === null || value === undefined || !unit) return null;
  return (unit === "degrees" ? Math.round(value) : value.toFixed(1)) + " " + unit;
}

export function limitText(c: Caution): string {
  const limit = amount(c.limit, c.unit);
  return [
    limit && "Limit " + limit,
    c.votes !== null && c.votes + " of 5 forecasts",
    "Source: " + c.source,
  ]
    .filter(Boolean)
    .map((t) => dotted(String(t)))
    .join(" ");
}

/** An upper bound in inches, worded so that nobody reads it as a promise. */
export function newSnow(spot: Spot): string {
  const text = amount(spot.new_snow?.value ?? null, spot.new_snow?.unit ?? "");
  return text ? "up to " + text : "not known";
}

const BANDS: Record<string, string> = {
  below_treeline: "below treeline",
  near_treeline: "near treeline",
  above_treeline: "above treeline",
};
export const bandText = (band: string) => BANDS[band] ?? band;

/** What nobody may miss at a place, in a few words: a High, or that it may be one. */
export function warningOf(spot: Spot | null): string | null {
  if (!spot) return "No avalanche data for this place";
  if (spot.published && isHigh(spot)) return spot.published.word + " danger";
  if (spot.high) return "May be High";
  return spot.high_may_apply || null;
}

export interface ListWarning {
  text: string;
  /** Whose published ratings the text quotes. Show the credit of each next to it. */
  quoted: Spot[];
}
/** Why a person must read the avalanche part of these places first. Each cause has its own words, and
 * a High stands here as a fact only when a center published it. */
export function listWarning(places: { name: string; spot: Spot | null }[]): ListWarning | null {
  const found = places.filter((p) => warningOf(p.spot));
  if (!found.length) return null;
  const names = (fits: (spot: Spot | null) => boolean, word?: string) =>
    listed(found.filter((p) => fits(p.spot)).map((p) => p.name), word);
  const isPublished = (s: Spot | null): s is Spot => s !== null && isHigh(s);
  const extreme = names((s) => isPublished(s) && s.published?.danger === 5, "and");
  const high = names((s) => isPublished(s) && s.published?.danger !== 5, "and");
  const maybe = names((s) => s !== null && !isHigh(s) && !!s.high);
  const unclear = names((s) => s !== null && !isHigh(s) && !s.high);
  const none = names((s) => s === null);
  const quoted = new Map<string, Spot>();
  for (const { spot } of found)
    if (isPublished(spot) && spot.published) {
      const { valid_from, valid_to } = spot.published;
      const links = linksOf([{ ...spot, high: null, official_forecast: null }]);
      quoted.set(JSON.stringify([links, valid_from, valid_to]), spot);
    }
  return {
    text: [
      extreme && "Extreme danger at " + extreme + ".",
      high && "High danger at " + high + ".",
      maybe && "The danger may be High at " + maybe + ".",
      unclear && "A High may apply at " + unclear + ". We cannot tell.",
      none && "No avalanche data for " + none + ".",
      "Read the avalanche part first.",
    ]
      .filter(Boolean)
      .join(" "),
    quoted: [...quoted.values()],
  };
}
