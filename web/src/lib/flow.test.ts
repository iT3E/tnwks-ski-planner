import assert from "node:assert/strict";
import { test } from "node:test";
import { type Lists, type Spot, spotsOf } from "./backcountry.ts";
import {
  type Answer,
  apart,
  areasOf,
  climbText,
  closureText,
  milesText,
  type FlowPlace,
  type FlowRoute,
  fitsKind,
  HOME,
  inOrder,
  OTHER,
  pastText,
  projection,
  readAddress,
  scaleBar,
  sides,
  snowOn,
  spread,
  tripOf,
  letter,
  tripText,
  type Wish,
  writeAddress,
} from "./flow.ts";

// Invented values. The image build runs these tests without the sample file of the server.
const climb = (ft: number) => ({ ft, from: "measured" });
const terrain = (name: string) => ({ class: name, from: "our_reading", text: name });
const DAY = "2027-01-16";
function routeOf(id: string, ft: number | null, name: string | null): FlowRoute {
  return {
    id,
    name: "Route " + id,
    trailhead: { name: "Parking", lat: 45, lon: -150 },
    winter_access: { plowed: null, text: null },
    aspects: [],
    hazards: [],
    distance: null,
    gain: null,
    high_point: null,
    season: null,
    steepest: null,
    turn_around: null,
    sources_disagree: [],
    source_confidence: "low",
    sources: [],
    climb: ft === null ? null : climb(ft),
    miles_up: null,
    terrain_class: name === null ? null : terrain(name),
    good_for: null,
    sources_not_opened: 0,
  };
}
const forecast = { snow_in: 1, high_f: 30, low_f: 20, gust_mph: 20, model: "m" };
const placeOf = (id: string, area: string | null, routes: FlowRoute[]): FlowPlace => ({
  id,
  name: "Sample " + id,
  area,
  height_ft: 5000,
  five_days: [
    {
      date: DAY,
      fresh_snow_in: { median: 5, low: 4, high: 6, centers: 1 },
      forecasts: { one: forecast, two: null },
    },
  ],
  past: null,
  routes,
});
function spotOf(place: string, rank: number | null, danger: number): Spot {
  return {
    place,
    name: "Sample " + place,
    rank,
    published: danger
      ? { danger, word: "Word", valid_from: DAY, valid_to: DAY, credits: [] }
      : null,
    terrain: null,
    ours: null,
    cautions: [],
    no_caution: null,
    new_snow: { value: null, unit: "in", text: "", counted: null },
    reasons: [],
    high: null,
    conflicts: [],
    official_forecast: null,
    notes: [],
  };
}
const dayOf = (ranked: Spot[], high: Spot[], rest: Spot[]): Lists => ({
  ski_day: DAY,
  call: { text: "Text" },
  ranked,
  high_or_extreme: high,
  not_ranked: rest,
  list_missing: null,
  late: "Late",
  good_until: null,
});
const meadow = placeOf("meadow", "Sample Crest", [
  routeOf("meadow-1", 1400, "challenging"),
  routeOf("meadow-2", 2300, "challenging"),
  routeOf("meadow-3", 3200, "complex"),
]);
const day = dayOf(
  [spotOf("hut", 1, 1), spotOf("woods", 1, 1), spotOf("meadow", 3, 3)],
  [spotOf("peak", null, 4)],
  [spotOf("bowl", null, 0)],
);
const answer: Answer = {
  sample: "Sample",
  server_time: DAY,
  days: [day],
  places: [
    meadow,
    placeOf("bowl", "Sample Crest", [routeOf("bowl-1", 3300, "complex")]),
    placeOf("peak", "Sample Volcano", [routeOf("peak-1", 4800, "complex")]),
    placeOf("hut", "Sample Hills", [routeOf("hut-1", 1100, "simple")]),
    placeOf("woods", "Sample Hills", [routeOf("woods-1", 900, "simple")]),
  ],
  starts: [{ id: "city", name: "Sample City", lat: 45, lon: -150 }],
  drives: {
    city: {
      meadow: { "meadow-1": 140, "meadow-2": 155, "meadow-3": 155 },
      bowl: { "bowl-1": 145 },
      peak: { "peak-1": 110 },
      hut: { "hut-1": 90 },
      woods: { "woods-1": 70 },
    },
  },
  forecast_names: {},
};
const wish = (more: Partial<Wish> = {}): Wish => ({
  kind: "any",
  town: "city",
  limit: null,
  date: DAY,
  ...more,
});
const route = (more: Partial<FlowRoute>): FlowRoute => ({ ...(meadow.routes[0] as FlowRoute), ...more });

test("the limits of each kind of day", () => {
  const date = DAY;
  const fits = (kind: Wish["kind"], more: Partial<FlowRoute>) => fitsKind(kind, route(more), meadow, date);
  assert.equal(fits("gentler", { terrain_class: terrain("simple") }), true);
  for (const other of [terrain("challenging"), terrain("complex"), terrain("easy"), null])
    assert.equal(fits("gentler", { terrain_class: other }), false);
  const chill = (ft: number, name: string) => fits("chill", { climb: climb(ft), terrain_class: terrain(name) });
  assert.deepEqual([chill(1500, "simple"), chill(1500, "challenging")], [true, true]);
  assert.deepEqual([chill(1501, "simple"), chill(900, "complex"), chill(900, "other")], [false, false, false]);
  assert.equal(fits("workout", { climb: climb(3000) }), true);
  assert.equal(fits("workout", { climb: climb(2999) }), false);
});

test("a value that is not known never fits, and Anything takes all", () => {
  const date = DAY;
  const bare = route({ climb: null, terrain_class: null });
  for (const kind of ["gentler", "chill", "workout"] as const)
    assert.equal(fitsKind(kind, bare, meadow, date), false, kind);
  assert.equal(fitsKind("any", bare, meadow, date), true);
  assert.equal(fitsKind("chill", route({ climb: climb(900), terrain_class: null }), meadow, date), false);
});

test("fresh snow needs 4 in and gusts under 40 mph", () => {
  const made = (median: number | null, gusts: (number | null)[]): FlowPlace => ({
    ...meadow,
    five_days: [
      {
        date: "2027-01-16",
        fresh_snow_in: median === null ? null : { median, low: 0, high: 9, centers: 5 },
        forecasts: Object.fromEntries(
          gusts.map((gust_mph, i) => [
            "f" + i,
            { snow_in: 1, high_f: 20, low_f: 10, gust_mph, model: "m" },
          ]),
        ),
      },
    ],
  });
  const fits = (place: FlowPlace) => fitsKind("fresh", route({}), place, "2027-01-16");
  assert.equal(fits(made(4, [39, 20])), true);
  assert.equal(fits(made(3.9, [20])), false);
  assert.equal(fits(made(9, [20, 40])), false);
  assert.equal(fits(made(9, [null, null])), false);
  assert.equal(fits(made(9, [])), false);
  assert.equal(fits(made(null, [20])), false);
  assert.deepEqual(snowOn(made(9, [20]), "2027-01-17"), { fresh: null, gust: null });
});

test("the shortest drive shows, and both ends when they are over 10 minutes apart", () => {
  const text = (low: number, high: number) => tripText({ low, mid: low, high });
  assert.equal(text(80, 90), "1 h 20");
  assert.equal(text(80, 91), "1 h 20 to 1 h 31");
  assert.equal(text(80, 120), "1 h 20 to 2 h");
  assert.equal(text(45, 45), "45 min");
  assert.equal(text(0, 0), "0 min");
  assert.equal(tripText(null), "not known");
});

test("each spot has a letter of its own, also after Z", () => {
  assert.deepEqual([0, 1, 25, 26, 27, 52].map(letter), ["A", "B", "Z", "AA", "AB", "BA"]);
});

test("only routes that fit count for the drive, and a gap is named", () => {
  const [near, far, last] = meadow.routes as [FlowRoute, FlowRoute, FlowRoute];
  const made = tripOf(answer.drives, wish({ limit: 145 }), meadow, [near]);
  assert.deepEqual([made.time, made.note, made.isOver, made.longest], ["2 h 20", "", false, 155]);
  assert.equal(tripOf(answer.drives, wish(), meadow, [near, far, last]).time, "2 h 20 to 2 h 35");
  const none = tripOf(answer.drives, wish({ limit: 120 }), meadow, []);
  assert.deepEqual([none.time, none.note, none.isOver], ["2 h 20 to 2 h 35", "over your limit", true]);
  const drives = structuredClone(answer.drives);
  const own = drives.city?.meadow as Record<string, number | null>;
  own["meadow-2"] = null;
  const gap = tripOf(drives, wish(), meadow, [near, far]);
  assert.deepEqual([gap.time, gap.note, gap.longest], ["2 h 20", "1 with no known drive", null]);
  const empty = tripOf({}, wish(), meadow, []);
  assert.deepEqual([empty.time, empty.note, empty.longest], ["not known", "", null]);
});

test("each route is checked against the limit by itself", () => {
  const crest = areasOf(answer, wish({ limit: 145 }), day).find((a) => a.name === "Sample Crest");
  const pick = crest?.picks.find((p) => p.place.id === "meadow");
  assert.deepEqual(pick?.routes.map((r) => r.id), ["meadow-1"]);
  assert.equal(pick?.trip.time, "2 h 20");
  assert.equal(pick?.text, "1 of 3 routes fits");
  const two = { ...answer, places: [{ ...meadow, routes: meadow.routes.slice(0, 2) }] };
  assert.equal(areasOf(two, wish(), day)[0]?.picks[0]?.text, "Both routes fit");
});

test("each place is in one area, also one that has no area", () => {
  const bare = { ...answer, places: answer.places.map((p) => (p.id === "hut" ? { ...p, area: null } : p)) };
  for (const from of [answer, bare]) {
    const areas = areasOf(from, wish(), day);
    const ids = areas.flatMap((a) => a.picks.map((p) => p.place.id));
    assert.deepEqual(ids.sort(), answer.places.map((p) => p.id).sort());
  }
  assert.ok(areasOf(bare, wish(), day).some((a) => a.name === OTHER));
});

test("areas with a route that fits come first, the nearest on top", () => {
  const areas = areasOf(answer, wish({ kind: "workout", limit: 145 }), day);
  const fit = areas.filter((a) => a.count);
  assert.ok(fit.length && fit.length < areas.length);
  assert.deepEqual(areas.slice(0, fit.length), fit);
  assert.deepEqual(
    fit.map((a) => [a.name, a.countText, a.trips]),
    [
      ["Sample Volcano", "1 route", "1 h 50"],
      ["Sample Crest", "1 route", "2 h 25"],
    ],
  );
  for (const a of areas.slice(fit.length)) assert.equal(a.countText, "No route fits");
  for (const a of areas)
    for (const p of a.picks)
      for (const r of p.routes) assert.ok((r.climb?.ft ?? 0) >= 3000);
});

test("with a limit, a route whose drive is not known does not fit", () => {
  const empty = { ...answer, drives: {} };
  assert.ok(areasOf(empty, wish({ limit: 180 }), day).every((a) => a.count === 0));
  const all = areasOf(empty, wish({ limit: null }), day);
  for (const { count, countText } of all.filter((a) => a.count))
    assert.ok(countText.endsWith(", " + count + " with no known drive"), countText);
  assert.ok(all.every((a) => a.count > 0 && a.trips === "Drive not known"));
});

test("the order never crosses a rank, and High stands after the ranked", () => {
  const picks = areasOf(answer, wish(), day).flatMap((a) => a.picks);
  const names = (all: typeof picks) => inOrder(all).map((p) => p.place.id);
  // Woods and hut share a number, and the drive to the woods is shorter.
  assert.deepEqual(names(picks), ["woods", "hut", "meadow", "peak", "bowl"]);
  assert.deepEqual(names([...picks].reverse()), ["woods", "hut", "meadow", "peak", "bowl"]);
  const far = picks.map((p) => (p.place.id === "woods" ? { ...p, trip: { ...p.trip, longest: null } } : p));
  assert.deepEqual(names(far), ["hut", "woods", "meadow", "peak", "bowl"]);
  const none = picks.map((p) => (p.place.id === "woods" ? { ...p, routes: [] } : p));
  assert.deepEqual(names(none), ["hut", "meadow", "peak", "bowl", "woods"]);
  assert.equal(picks.length, spotsOf(day).length);
});

test("the climb is exact, so that it never stands on the wrong side of a limit", () => {
  const of = (...all: (number | null)[]) => climbText(all.map((ft) => route({ climb: ft === null ? null : climb(ft) })));
  assert.equal(of(1520), "1,520 ft"); // no chill day
  assert.equal(of(2975), "2,975 ft"); // no big workout
  assert.equal(of(900, 1462, null), "900 to 1,462 ft");
  assert.equal(of(null), "not known");
});

test("a field that an old answer does not have is not known", () => {
  const old = route({ distance: "4 miles" });
  delete (old as Partial<FlowRoute>).miles_up;
  assert.equal(milesText(old), "4 miles");
  assert.equal(milesText(route({ miles_up: 2.4, distance: "4 miles" })), "2.4 mi up");
  assert.equal(milesText(route({ miles_up: null, distance: null })), null);
});

test("a closed road has its dates, and a strange date is not guessed", () => {
  const road = { name: "Sample Road", from: "11-01", until: "05-15", url: "https://example.org/road" };
  assert.equal(closureText(road), "Sample Road is closed from November 1 to May 15");
  for (const until of ["", "13-45"])
    assert.equal(closureText({ ...road, until }), "Sample Road has a closure. Its dates are not known");
});

test("with no known drive the spot does not say that the drive is too long", () => {
  const unknown = { ...answer, drives: { city: { ...answer.drives.city, bowl: {} } } };
  const text = (from: Answer, limit: number) =>
    areasOf(from, wish({ limit }), day).flatMap((a) => a.picks).find((p) => p.place.id === "bowl")?.text;
  assert.equal(text(unknown, 300), "Drive not known");
  assert.equal(text(answer, 60), "Longer than your drive");
});

test("middle of the forecasts", () => {
  assert.deepEqual(spread([3, null, 1, 2]), { low: 1, mid: 2, high: 3 });
  assert.equal(spread([4, 1, 2, 3])?.mid, 2.5);
  assert.equal(spread([null, undefined]), null);
});

test("a past day with no number is named, and never counts as 0", () => {
  const day = (date: string, snow_in: number | null) => ({ date, snow_in, high_f: 33, gust_mph: null });
  const made = pastText([day("a", 2), day("b", null), day("c", 5.4)], (d) => "day " + d);
  assert.equal(made.head, "7 in of snow");
  assert.deepEqual(made.lines, [
    "Most on day c: 5.4 in.",
    "One day is not known and not in the sum.",
    "3 of 3 days went above freezing.",
  ]);
  assert.equal(pastText([day("a", null)], String).head, "Snow not known");
});

test("the map: north is up, and all points are inside", () => {
  const points = [
    { lat: 45, lon: -150 },
    { lat: 46, lon: -149 },
    { lat: 45.5, lon: -148 },
  ];
  const frame = { width: 390, height: 336, top: 90, side: 40, bottom: 50 };
  const { at, scale } = projection(points, frame);
  const made = points.map(at);
  for (const p of made) {
    assert.ok(p.x >= 39.9 && p.x <= 350.1, "x " + p.x);
    assert.ok(p.y >= 89.9 && p.y <= 286.1, "y " + p.y);
  }
  assert.ok((made[1]?.y ?? 0) < (made[0]?.y ?? 0));
  assert.ok((made[2]?.x ?? 0) > (made[1]?.x ?? 0));
  assert.ok(scale > 0);
  const one = projection([{ lat: 45, lon: -150 }], frame);
  assert.ok(one.scale < 40 && Number.isFinite(one.at({ lat: 45, lon: -150 }).x));
  assert.ok(scaleBar(scale, 390) * scale <= 98);
});

test("pins leave room for a finger, and no name covers a pin", () => {
  const made = apart([{ x: 50, y: 50 }, { x: 50, y: 50 }, { x: 60, y: 52 }], 44);
  for (const [i, a] of made.entries())
    for (const b of made.slice(i + 1)) assert.ok(Math.hypot(a.x - b.x, a.y - b.y) >= 42);
  const name = "Sample Meadow";
  const pin = (x: number, y = 50) => ({ x, y, name });
  assert.deepEqual(sides([pin(60)], 390), ["right"]);
  assert.deepEqual(sides([pin(330)], 390), ["left"]);
  assert.deepEqual(sides([pin(180), pin(235)], 390), ["left", "right"]);
  assert.deepEqual(sides([pin(30), pin(80)], 150), ["under", null]);
  assert.deepEqual(sides([pin(30), pin(80)], 100), [null, null]);
  // A town is small, so its name has room where the name of a pin has none.
  const town = { ...pin(118), isTown: true };
  assert.deepEqual(sides([town, pin(160)], 390), ["left", "right"]);
  assert.deepEqual(sides([{ ...town, isTown: false }, pin(160)], 390), ["under", "right"]);
});

test("the address keeps area, place and tab", () => {
  assert.equal(readAddress("#places"), null);
  assert.equal(readAddress("#backcountry2"), null);
  assert.deepEqual(readAddress("#backcountry"), HOME);
  for (const at of [
    HOME,
    { ...HOME, area: "sample-crest" },
    { ...HOME, place: "meadow", tab: "weather" as const },
  ])
    assert.deepEqual(readAddress(writeAddress(at)), at);
  assert.equal(readAddress("#backcountry/place/meadow/else")?.tab, "beta");
});
