// The use flow of the backcountry screen: kind of day, area, spot. The fields are those of
// docs/backcountry-page.md. "Fits" speaks of climb, notes, drive and weather only. It knows
// nothing of the avalanche danger, and no text here may sound as if it did.

import { isHigh, type Lists, type Spot, spotsOf } from "./backcountry.ts";
import { duration, feet } from "./words.ts";

type Maybe = number | null;
export interface Forecast {
  snow_in: number;
  high_f: Maybe;
  low_f: Maybe;
  gust_mph: Maybe;
  model: string;
}
export interface DayWeather {
  date: string;
  fresh_snow_in: { median: number; low: number; high: number; centers: number } | null;
  forecasts: Record<string, Forecast | null>;
}
export interface PastDay {
  date: string;
  snow_in: Maybe;
  high_f: Maybe;
  gust_mph: Maybe;
}
export interface Point {
  lat: number;
  lon: number;
}
/** Both days are closed, as month and day: 11-01. The time can go over New Year. */
export interface Closure {
  name: string;
  from: string;
  until: string;
  url: string;
}
export interface FlowRoute {
  id: string;
  name: string;
  trailhead: (Point & { name: string; stand_in?: string | null }) | null;
  winter_access: { plowed: boolean | null; text: string | null; closures?: Closure[] | null };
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
  sources: { title: string; url: string; opened: boolean }[];
  climb: { ft: number; from: string } | null;
  miles_up: Maybe;
  terrain_class: { class: string; from: string; text: string } | null;
  good_for: string | null;
  sources_not_opened: number;
}
export interface FlowPlace {
  id: string;
  name: string;
  area: string | null;
  height_ft: number;
  five_days: DayWeather[];
  past: { read_at: string; model: string; days: PastDay[] } | null;
  routes: FlowRoute[];
}
export interface Town extends Point {
  id: string;
  name: string;
}
/** Minutes by town, place and route. */
export type Minutes = Record<string, Record<string, Record<string, Maybe>>>;
export interface Answer {
  sample: string;
  server_time: string;
  days: Lists[];
  places: FlowPlace[];
  starts: Town[];
  drives: Minutes;
  forecast_names: Record<string, string>;
  /** The folder with the 3D views. Left out: there are none. */
  land?: string | null;
}

export type Kind = "gentler" | "chill" | "workout" | "fresh" | "any";
/** "say" ends "Show me ...", and "none" ends "No route for ...". */
export const KINDS: Record<Kind, { say: string; none: string; text: string }> = {
  gentler: {
    say: "gentler terrain",
    none: "gentler terrain",
    text: "Routes that the notes call simple terrain. Simple terrain can still avalanche, so read the avalanche part first.",
  },
  chill: { say: "a chill day", none: "a chill day", text: "Up to 1,500 ft of climb, and no complex terrain." },
  workout: { say: "a big workout", none: "a big workout", text: "3,000 ft of climb or more." },
  fresh: {
    say: "fresh snow",
    none: "fresh snow",
    text: "4 in or more over three days, with gusts under 40 mph. New snow often raises the avalanche danger.",
  },
  any: { say: "anything", none: "this day", text: "Each route within your drive." },
};
export const LIMITS: [string, number | null][] = [
  ["2 hours", 120],
  ["3 hours", 180],
  ["4 hours", 240],
  ["5 hours", 300],
  ["6 hours", 360],
  ["any drive", null],
];
/** What a person asks for. A limit of null is "any drive". */
export interface Wish {
  kind: Kind;
  town: string;
  limit: number | null;
  date: string;
}

const isNumber = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const numbers = (all: (number | null | undefined)[]) => all.filter(isNumber);

/** Lowest, middle and highest of what is known, or null. */
export interface Spread {
  low: number;
  mid: number;
  high: number;
}
export function spread(all: (number | null | undefined)[]): Spread | null {
  const list = numbers(all).sort((a, b) => a - b);
  const half = list.length / 2;
  if (!list.length) return null;
  const mid = ((list[Math.ceil(half) - 1] ?? 0) + (list[Math.floor(half)] ?? 0)) / 2;
  return { low: list[0] ?? 0, mid, high: list[list.length - 1] ?? 0 };
}

export const forecastsOf = (day: DayWeather | undefined): Forecast[] =>
  Object.values(day?.forecasts ?? {}).filter((f) => f !== null);
export const weatherOn = (place: FlowPlace, date: string) =>
  place.five_days.find((d) => d.date === date);
/** The middle forecast of three days, and the strongest gust of any forecast. */
export function snowOn(place: FlowPlace, date: string): { fresh: number | null; gust: number | null } {
  const day = weatherOn(place, date);
  return {
    fresh: day?.fresh_snow_in?.median ?? null,
    gust: spread(forecastsOf(day).map((f) => f.gust_mph))?.high ?? null,
  };
}

/** A value that is not known never fits. */
export function fitsKind(kind: Kind, route: FlowRoute, place: FlowPlace, date: string): boolean {
  const climb = route.climb?.ft;
  const terrain = route.terrain_class?.class;
  if (kind === "gentler") return terrain === "simple";
  if (kind === "chill")
    return isNumber(climb) && climb <= 1500 && (terrain === "simple" || terrain === "challenging");
  if (kind === "workout") return isNumber(climb) && climb >= 3000;
  if (kind === "fresh") {
    const { fresh, gust } = snowOn(place, date);
    return fresh !== null && fresh >= 4 && gust !== null && gust < 40;
  }
  return true;
}

/** The sign of a spot on the map and in the list: A to Z, then AA. */
export const letter = (n: number): string =>
  (n >= 26 ? letter(Math.floor(n / 26) - 1) : "") + String.fromCharCode(65 + (n % 26));
/** The shortest drive. When the longest one takes over 10 minutes more, both show. */
export const tripText = (trips: Spread | null) =>
  !trips
    ? "not known"
    : trips.high - trips.low > 10
      ? duration(trips.low) + " to " + duration(trips.high)
      : duration(trips.low);

/** The most new snow at any spot with a route that fits, as far as it is known. */
export function areaSnow(area: Area, date: string): number | null {
  const fit = area.picks.filter((p) => p.routes.length);
  return spread((fit.length ? fit : area.picks).map((p) => snowOn(p.place, date).fresh))?.high ?? null;
}

export interface Trip {
  time: string;
  /** Empty, or what a person must know about the time. */
  note: string;
  isOver: boolean;
  /** Only for the order inside one rank number. Null when one drive of the place is not known. */
  longest: number | null;
}
/** With "any drive" the list also has the routes whose drive nobody knows. So it says how many. */
const noDrive = (count: number) => count + " with no known drive";
/** The drives of the routes that fit. When none fits, of all routes of the place. */
export function tripOf(minutes: Minutes, wish: Wish, place: FlowPlace, fitting: FlowRoute[]): Trip {
  const of = (routes: FlowRoute[]) => routes.map((r) => minutes[wish.town]?.[place.id]?.[r.id]);
  const shown = of(fitting.length ? fitting : place.routes);
  const trips = spread(shown);
  const gaps = shown.length - numbers(shown).length;
  const all = of(place.routes);
  const isOver = trips !== null && wish.limit !== null && trips.low > wish.limit;
  const notes = [
    isOver && "over your limit",
    trips && gaps > 0 && noDrive(gaps),
  ];
  return {
    time: tripText(trips),
    note: notes.filter((n) => typeof n === "string").join(", "),
    isOver,
    longest: numbers(all).length === all.length ? (spread(all)?.high ?? null) : null,
  };
}

export interface Pick {
  place: FlowPlace;
  /** The avalanche part of this day. Null when the lists do not have the place. */
  spot: Spot | null;
  /** The routes that fit the kind of day and the drive. */
  routes: FlowRoute[];
  trip: Trip;
  /** The drive to each route, by its ID. Null is not known. */
  minutes: Record<string, number | null>;
  /** "2 of 3 routes fit", or why none does. */
  text: string;
}
const count = (n: number) => n + (n === 1 ? " route" : " routes");

function pickOf(answer: Answer, wish: Wish, place: FlowPlace, day: Lists): Pick {
  const minutes = answer.drives[wish.town]?.[place.id] ?? {};
  const ofKind = place.routes.filter((r) => fitsKind(wish.kind, r, place, wish.date));
  const routes = ofKind.filter((r) => {
    const drive = minutes[r.id];
    return wish.limit === null || (isNumber(drive) && drive <= wish.limit);
  });
  const all = place.routes.length;
  const text = routes.length
    ? routes.length === all
      ? all === 1
        ? "1 route, and it fits"
        : (all === 2 ? "Both" : "All " + all) + " routes fit"
      : routes.length + " of " + all + " routes " + (routes.length === 1 ? "fits" : "fit")
    : ofKind.length
      ? ofKind.some((r) => isNumber(minutes[r.id]))
        ? "Longer than your drive"
        : "Drive not known"
      : "No route for " + KINDS[wish.kind].none;
  return {
    place,
    spot: spotsOf(day).find((s) => s.place === place.id) ?? null,
    routes,
    trip: tripOf(answer.drives, wish, place, routes),
    minutes,
    text,
  };
}

const last = (v: number | null) => v ?? Number.MAX_SAFE_INTEGER;
/** With a rank, then High and Extreme, then the rest. Inside one rank number the place with
 * the shorter longest drive comes first, as in the lists. Places that fit stand before the others, and each part has this order. */
export function inOrder(picks: Pick[]): Pick[] {
  const part = ({ spot }: Pick) => (spot?.rank ? 0 : spot && isHigh(spot) ? 1 : 2);
  return [...picks].sort(
    (a, b) =>
      Number(!a.routes.length) - Number(!b.routes.length) ||
      part(a) - part(b) ||
      (a.spot?.rank ?? 0) - (b.spot?.rank ?? 0) ||
      (a.spot?.rank ? last(a.trip.longest) - last(b.trip.longest) : 0) ||
      a.place.name.localeCompare(b.place.name, "en"),
  );
}

export interface Area {
  name: string;
  slug: string;
  picks: Pick[];
  /** How many routes fit. */
  count: number;
  countText: string;
  point: Point | null;
  nearest: number | null;
  /** The drives of its routes that fit, as at a spot. */
  trips: string;
}
export const OTHER = "Other places";
export const slugOf = (name: string) =>
  name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "area";

export function middle(points: (Point | null)[]): Point | null {
  const all = points.filter((p) => p !== null);
  if (!all.length) return null;
  const mean = (key: keyof Point) => all.reduce((sum, p) => sum + p[key], 0) / all.length;
  return { lat: mean("lat"), lon: mean("lon") };
}
export const pointOf = (place: FlowPlace) => middle(place.routes.map((r) => r.trailhead));

/** Equal words are the same area. The ones with a route that fits come first, the nearest on top. */
export function areasOf(answer: Answer, wish: Wish, day: Lists): Area[] {
  const names = [...new Set(answer.places.map((p) => p.area || OTHER))];
  const made = names.map((name): Area => {
    const places = answer.places.filter((p) => (p.area || OTHER) === name);
    const picks = inOrder(places.map((p) => pickOf(answer, wish, p, day)));
    const fit = picks.filter((p) => p.routes.length);
    const total = fit.reduce((sum, p) => sum + p.routes.length, 0);
    const drives = fit.flatMap((p) => p.routes.map((r) => p.minutes[r.id]));
    const trips = spread(drives);
    const gaps = drives.length - numbers(drives).length;
    return {
      name,
      slug: slugOf(name),
      picks,
      count: total,
      countText: total ? count(total) + (gaps > 99 ? ", " + noDrive(gaps) : "") : "No route fits",
      point: middle(places.map(pointOf)),
      nearest: trips?.low ?? null,
      trips: trips ? tripText(trips) : "Drive not known",
    };
  });
  return made.sort(
    (a, b) =>
      Number(!a.count) - Number(!b.count) ||
      last(a.nearest) - last(b.nearest) ||
      a.name.localeCompare(b.name, "en"),
  );
}

/** The exact number: a rounded one can lie on the other side of a limit of a kind of day. */
export function climbText(routes: FlowRoute[]): string {
  const all = spread(routes.map((r) => r.climb?.ft));
  if (!all) return "not known";
  return all.low === all.high ? feet(all.low) : all.low.toLocaleString("en-US") + " to " + feet(all.high);
}
/** Miles one way on our line, or else the words of the sources. An old answer has no field. */
export const milesText = (route: FlowRoute) =>
  isNumber(route.miles_up) ? route.miles_up.toFixed(1) + " mi up" : route.distance || null;
const monthDay = (text: string) =>
  new Date("2000-" + text + "T12:00:00Z").toLocaleDateString("en-US", { month: "long", day: "numeric", timeZone: "UTC" });
const isMonthDay = (text: string) => /^\d\d-\d\d$/.test(text) && !Number.isNaN(Date.parse("2000-" + text + "T12:00:00Z"));
export const closureText = (c: Closure) =>
  isMonthDay(c.from) && isMonthDay(c.until)
    ? c.name + " is closed from " + monthDay(c.from) + " to " + monthDay(c.until)
    : c.name + " has a closure. Its dates are not known";
export const snowText = (v: number | null | undefined) => (isNumber(v) ? v.toFixed(1) + " in" : "not known");
export const gustText = (v: number | null | undefined) => (isNumber(v) ? Math.round(v) + " mph" : "not known");

/** The sums of the past days. A day with no number is counted as not known, and not as 0. */
export interface PastText {
  head: string;
  lines: string[];
  top: number;
}
export function pastText(days: PastDay[], dateText: (date: string) => string): PastText {
  const known = days.filter((d) => isNumber(d.snow_in));
  const total = known.reduce((sum, d) => sum + (d.snow_in ?? 0), 0);
  const top = Math.max(0, ...known.map((d) => d.snow_in ?? 0));
  const most = known.find((d) => top > 0 && d.snow_in === top);
  const gust = spread(days.map((d) => d.gust_mph))?.high;
  const warm = numbers(days.map((d) => d.high_f));
  const gaps = days.length - known.length;
  const lines = [
    most && "Most on " + dateText(most.date) + ": " + snowText(top) + ".",
    gaps > 0 && (gaps === 1 ? "One day is" : gaps + " days are") + " not known and not in the sum.",
    isNumber(gust) && "Strongest gust: " + gustText(gust) + ".",
    warm.length > 0 && warm.filter((f) => f > 32).length + " of " + warm.length + " days went above freezing.",
  ];
  return {
    head: known.length ? Math.round(total) + " in of snow" : "Snow not known",
    lines: lines.filter((l) => typeof l === "string"),
    top,
  };
}

// The map

const MILES = 69.17;
/** At least this many miles fit on the map, so that one place alone is not shown too near. */
const LEAST = 9;
export interface Spot2D {
  x: number;
  y: number;
}
export interface Frame {
  width: number;
  height: number;
  top: number;
  side: number;
  bottom: number;
}
export interface Projection {
  scale: number;
  at(point: Point): Spot2D;
}
/** North is up, and a mile is as long in each direction. */
export function projection(points: Point[], frame: Frame): Projection {
  const center = middle(points) ?? { lat: 0, lon: 0 };
  const squeeze = Math.cos((center.lat * Math.PI) / 180) * MILES;
  const east = spread(points.map((p) => p.lon * squeeze)) ?? { low: 0, high: 0 };
  const north = spread(points.map((p) => p.lat * MILES)) ?? { low: 0, high: 0 };
  const wide = Math.max(frame.width - 2 * frame.side, 40);
  const high = Math.max(frame.height - frame.top - frame.bottom, 40);
  const scale = Math.min(
    wide / Math.max(east.high - east.low, LEAST),
    high / Math.max(north.high - north.low, LEAST),
  );
  const [midEast, midNorth] = [(east.low + east.high) / 2, (north.low + north.high) / 2];
  return {
    scale,
    at: (p) => ({
      x: frame.width / 2 + (p.lon * squeeze - midEast) * scale,
      y: frame.top + high / 2 - (p.lat * MILES - midNorth) * scale,
    }),
  };
}

/** Moves pins apart until a finger can hit each one. */
export function apart(pins: Spot2D[], gap: number): Spot2D[] {
  const made = pins.map((p) => ({ ...p }));
  for (let turn = 0; turn < 60; turn++) {
    let moved = false;
    for (const [i, a] of made.entries())
      for (const b of made.slice(i + 1)) {
        const [dx, dy] = [b.x - a.x, b.y - a.y];
        const far = Math.hypot(dx, dy);
        if (far >= gap - 0.5) continue;
        const [ux, uy] = far < 0.01 ? [1, 0] : [dx / far, dy / far];
        const push = (gap - far) / 2;
        a.x -= ux * push;
        a.y -= uy * push;
        b.x += ux * push;
        b.y += uy * push;
        moved = true;
      }
    if (!moved) break;
  }
  return made;
}

export type Side = "right" | "left" | "under" | null;
/** The side of each pin where its name hits no pin and no other name. A town is a small square,
 * so its name stands closer. Null: no room, and the list below still has the name. */
export function sides(pins: (Spot2D & { name: string; isTown?: boolean })[], width: number): Side[] {
  const half = (p: { isTown?: boolean }) => (p.isTown ? 8 : 22);
  const taken = pins.map((p) => {
    const high = p.isTown ? 8 : 16;
    return [p.x - half(p), p.y - high, p.x + half(p), p.y + high];
  });
  return pins.map((p, own) => {
    const long = p.name.length * 7.6 + 6;
    const order: ("right" | "left" | "under")[] = p.x > width * 0.62 ? ["left", "right"] : ["right", "left"];
    if (!p.isTown) order.push("under");
    for (const side of order) {
      const x = { right: p.x + half(p), left: p.x - half(p) - long, under: p.x - 18 }[side];
      const y = side === "under" ? p.y + 28 : p.y;
      const box = [x, y - 10, x + long, y + 10];
      const [x0 = 0, y0 = 0, x1 = 0, y1 = 0] = box;
      const hits = taken.some(
        ([a = 0, b = 0, c = 0, d = 0], i) => i !== own && x0 < c && x1 > a && y0 < d && y1 > b,
      );
      if (x0 < 4 || x1 > width - 4 || hits) continue;
      taken.push(box);
      return side;
    }
    return null;
  });
}

/** A round number of miles that is about a fifth of the map. */
export function scaleBar(scale: number, width: number): number {
  const most = width / 4 / scale;
  return [50, 20, 10, 5, 2, 1].find((m) => m <= most) ?? 1;
}

// The address

export type Tab = "beta" | "3d" | "avalanche" | "weather";
const TABS: Tab[] = ["beta", "3d", "avalanche", "weather"];
/** An address of before names a tab. It still opens the spot, with that part open. */
export const SECTION_OF: Record<Tab, string | null> = {
  beta: null,
  "3d": null,
  avalanche: "avalanche",
  weather: "forecast",
};
export interface Address {
  area: string | null;
  place: string | null;
  tab: Tab;
}
const START = "#backcountry";
export const HOME: Address = { area: null, place: null, tab: "beta" };
/** Null when the address is not of this screen. */
export function readAddress(hash: string): Address | null {
  const [head, what, id, asked] = hash.split("/");
  if (head !== START) return null;
  const tab = TABS.find((name) => name === asked) ?? "beta";
  if (what === "area" && id) return { ...HOME, area: id };
  if (what === "place" && id) return { ...HOME, place: id, tab };
  return HOME;
}
export function writeAddress({ area, place, tab }: Address): string {
  if (place) return [START, "place", place, ...(tab === "beta" ? [] : [tab])].join("/");
  return area ? [START, "area", area].join("/") : START;
}
