import assert from "node:assert/strict";
import { test } from "node:test";
import {
  callLinks,
  cautionCount,
  clockIsRight,
  fairDay,
  headline,
  isOver,
  limitText,
  type Lists,
  linksOf,
  listWarning,
  NO_CALL,
  newSnow,
  sentence,
  sourcesText,
  type Spot,
  spotsOf,
  warningOf,
  withoutRatings,
} from "./backcountry.ts";

// Invented values.
const WORD = ["", "Low", "Moderate", "Considerable", "High", "Extreme"];
const credit = (danger: number) => ({
  center: "Sample Avalanche Center",
  zone: "Sample Zone",
  band: "near_treeline",
  rating: WORD[danger] ?? "",
  danger,
  issued_at: "2027-01-16T02:00:00Z",
  valid_from: "2027-01-16T02:00:00Z",
  valid_to: "2027-01-17T02:00:00Z",
  read_at: "2027-01-16T03:00:00Z",
  url: "https://example.org/sample-forecast",
});
function spot(place: string, rank: number | null, danger: number, more: Partial<Spot> = {}): Spot {
  return {
    place,
    name: "Sample " + place,
    rank,
    published: {
      danger,
      word: WORD[danger] ?? "",
      valid_from: "2027-01-16T02:00:00Z",
      valid_to: "2027-01-17T02:00:00Z",
      credits: [credit(danger)],
      bands_text: null,
    },
    terrain: { class: "challenging", slope_above: { state: "known", notice: null }, notes: ["Note"] },
    ours: "Ours",
    cautions: [],
    no_caution: null,
    new_snow: { value: 8.7, unit: "in", text: "New snow", counted: null },
    reasons: [],
    high: null,
    conflicts: [],
    official_forecast: "https://example.org/sample-forecast",
    notes: [],
    incomplete: false,
    high_may_apply: null,
    sources_not_read: { count: 0, text: null },
    ...more,
  };
}
const RANKED = "Lowest published danger first";
function day(ranked: Spot[], high: Spot[] = [], rest: Spot[] = [], more: Partial<Lists> = {}): Lists {
  return {
    ski_day: "2027-01-16",
    call: { text: ranked.length ? RANKED : NO_CALL },
    ranked,
    high_or_extreme: high,
    not_ranked: rest,
    list_missing: null,
    late: "Late",
    good_until: "2027-01-17T02:00:00Z",
    ...more,
  };
}
const ranks = (d: Lists) => spotsOf(d).map((s) => s.rank);
const only = (d: Lists, place: string) => spotsOf(d).find((s) => s.place === place) as Spot;

test("complete data passes through unchanged", () => {
  const d = day([spot("a", 1, 2), spot("b", 1, 2), spot("c", 3, 3)], [spot("d", null, 4)]);
  const made = fairDay(d);
  assert.deepEqual(ranks(made), [1, 1, 3, null]);
  assert.equal(made.call.text, RANKED);
  assert.deepEqual(made.high_or_extreme.map((s) => s.place), ["d"]);
});

test("one gap ends the order for all, and every place is still listed", () => {
  const broken: [string, Partial<Spot>][] = [
    ["class is null", { terrain: null }],
    ["strange class name", { terrain: { class: "easy" } }],
    ["no slope result", { terrain: { class: "simple", slope_above: null } }],
    ["strange slope result", { terrain: { class: "simple", slope_above: { state: "x", notice: null } } }],
    ["has a reason", { reasons: [{ code: "x", text: "Weather not known" }] }],
    ["completeness not sent", { incomplete: undefined }],
    ["gaps in the area", { incomplete: true }],
    ["source count not sent", { sources_not_read: undefined }],
    ["source count is null", { sources_not_read: { count: null, text: null } }],
    ["count without its sentence", { sources_not_read: { count: 2, text: null } }],
    ["open High", { high: { text: "Newer", official_forecast: null, sources: [] } }],
  ];
  for (const [name, change] of broken) {
    const made = fairDay(day([spot("a", 1, 1), spot("b", 2, 2, change)]));
    assert.deepEqual(ranks(made), [null, null], name);
    assert.deepEqual(made.ranked, [], name);
    assert.equal(spotsOf(made).length, 2, name);
    assert.notEqual(made.call.text, RANKED, name);
    assert.ok(only(made, "a").reasons.length, name);
  }
});

test("no full credit means no rating and no class", () => {
  const good = spot("a", null, 3);
  const published = good.published as NonNullable<Spot["published"]>;
  const broken = [
    { ...published, credits: [] },
    { ...published, credits: [{ ...credit(3), center: "" }] },
    { ...published, credits: [credit(3), { ...credit(3), url: "http://example.org" }] },
    { ...published, credits: [{ ...credit(3), read_at: "" }] },
    { ...published, valid_to: "" },
    { ...published, word: "Low" },
  ];
  for (const part of broken) {
    const made = only(fairDay(day([], [], [{ ...good, published: part }])), "a");
    assert.equal(made.published, null);
    assert.equal(made.terrain, null);
    assert.ok(made.reasons.length);
  }
});

test("High without credit turns into a caution and ends the call", () => {
  const high = spot("b", null, 4);
  const bare: Spot = {
    ...high,
    published: high.published && { ...high.published, credits: [] },
  };
  const made = fairDay(day([spot("a", 1, 2)], [bare]));
  assert.deepEqual(ranks(made), [null, null]);
  assert.equal(made.call.text, NO_CALL);
  assert.ok(only(made, "b").high);
  assert.equal(headline(made).head, NO_CALL);
});

test('"may be High" hides a milder number', () => {
  const high = { text: "Newer", official_forecast: null, sources: [] };
  const made = only(fairDay(day([], [], [spot("a", null, 2, { high })])), "a");
  assert.equal(made.published, null);
  assert.equal(made.terrain, null);
});

test("gaps in the drawn area cost only the place itself", () => {
  const made = fairDay(
    day([spot("a", 1, 2)], [], [spot("b", null, 1, { incomplete: true, high_may_apply: "A High may apply here too." })]),
  );
  assert.deepEqual(ranks(made), [1, null]);
  assert.equal(only(made, "b").published, null);
  assert.equal(only(made, "b").terrain, null);
});

test("a High at a place with gaps stays a warning and ends the order", () => {
  const high = { text: "Newer", official_forecast: null, sources: [] };
  const words = "A High may apply here too.";
  for (const high_may_apply of [undefined, null, words]) {
    const made = fairDay(day([spot("a", 1, 2)], [], [spot("b", null, 0, { incomplete: true, high, high_may_apply, published: null })]));
    assert.equal(only(made, "b").high?.text, "Newer");
    assert.equal(warningOf(only(made, "b")), "May be High");
    assert.deepEqual(ranks(made), [null, null]);
    assert.equal(made.call.text, NO_CALL);
    const over = withoutRatings(made);
    assert.ok(only(over, "b").high, "also when the day is over");
  }
  // A level there is no proof, so it hides. But a High does not go without a word.
  const level = fairDay(day([spot("a", 1, 2)], [], [spot("b", null, 4, { incomplete: true })]));
  assert.equal(only(level, "b").published, null);
  assert.equal(warningOf(only(level, "b")), "May be High");
  assert.equal(level.call.text, NO_CALL);
});

test("no call for the day means no rank, whatever the lists say", () => {
  const made = fairDay(day([spot("a", 1, 1), spot("b", 2, 2)], [], [], { call: { text: NO_CALL } }));
  assert.deepEqual(ranks(made), [null, null]);
  assert.deepEqual(made.ranked, []);
  assert.equal(made.call.text, NO_CALL);
  for (const s of spotsOf(made)) {
    assert.ok(s.reasons.length, "it says why");
    assert.ok(s.published, "the published danger stays");
  }
});

test("unread sources are always mentioned", () => {
  assert.equal(sourcesText(spot("a", 1, 2)), null);
  const two = { count: 2, text: "We could not read 2 of its sources" };
  assert.equal(sourcesText(spot("a", 1, 2, { sources_not_read: two })), two.text);
  for (const field of [undefined, null, { count: null, text: null }, { count: 2, text: null }])
    assert.match(sourcesText(spot("a", 1, 2, { sources_not_read: field })) ?? "", /cannot say/);
});

test("nothing of a day outlives its end", () => {
  const d = day([spot("a", 1, 2)], [spot("b", null, 4)]);
  const end = Date.parse("2027-01-17T02:00:00Z");
  assert.equal(isOver(d, end - 1), false);
  assert.equal(isOver(d, end), true);
  assert.equal(isOver({ ...d, good_until: "x" }, end - 1), true);
  assert.equal(isOver({ ...d, good_until: null }, end), false);
  const made = withoutRatings(d);
  for (const s of spotsOf(made)) {
    assert.deepEqual([s.rank, s.published, s.terrain], [null, null, null]);
    assert.deepEqual(s.cautions, []);
    assert.equal(newSnow(s), "not known");
  }
  const calm = withoutRatings(day([spot("a", 1, 2)]));
  assert.match(calm.call.text, /have ended/);
  // A High leaves a trace.
  assert.equal(made.call.text, NO_CALL);
  assert.ok(only(made, "b").high);
  assert.equal(only(made, "a").high, null);
});

test("a device clock that is off by minutes", () => {
  const at = Date.parse("2027-01-16T05:00:00Z");
  const min = 60_000;
  assert.equal(clockIsRight("2027-01-16T05:00:00Z", at, at, at), true);
  assert.equal(clockIsRight("2027-01-16T05:00:00Z", at + 6 * min, at, at + 6 * min), false);
  assert.equal(clockIsRight("2027-01-16T05:00:00Z", at, at + 20 * min, at + 10 * min), false);
  assert.equal(clockIsRight("", at, at, at), false);
});

test("headline and cause", () => {
  const made = headline(
    fairDay(
      day([spot("a", 1, 2), spot("b", 2, 3)], [], [spot("c", null, 1, { incomplete: true })]),
    ),
  );
  assert.equal(made.head, "Considerable danger");
  assert.match(made.text, /One place has no rating/);
  const high = { text: "Something newer exists. Look there", official_forecast: null, sources: [] };
  const stop = headline(fairDay(day([], [], [spot("a", null, 2), spot("b", null, 2, { high })])));
  assert.equal(stop.head, NO_CALL);
  assert.equal(stop.stop, "Something newer exists. Look there.");
  assert.match(stop.text, /about Sample b\./);
  const extreme = headline(day([], [spot("a", null, 5)]));
  assert.equal(extreme.head, NO_CALL);
  assert.match(extreme.stop ?? "", /Extreme/);
  assert.equal(headline(day([], [], [], { list_missing: "No list" })).head, NO_CALL);
});

test("a High at a place with gaps stops the call only when no rank is left", () => {
  const gap = spot("c", null, 1, { incomplete: true, high_may_apply: "A High may apply here too." });
  const good = fairDay(day([spot("a", 1, 2)], [], [gap]));
  assert.equal(good.call.text, RANKED);
  const held = fairDay(day([spot("a", 1, 2, { sources_not_read: undefined })], [], [gap]));
  assert.deepEqual(ranks(held), [null, null]);
  assert.equal(held.call.text, NO_CALL);
});

test("with no call the center of a High at a place with gaps has its name there", () => {
  const north = { center: "Sample North Center", url: "https://example.org/north" };
  const same = { center: "Sample Avalanche Center", url: "https://example.org/sample-forecast" };
  const gap = spot("c", null, 1, { incomplete: true, high_may_apply: "A High may apply here too." });
  const call = { text: NO_CALL, sources: [north, north, same] };
  const names = (d: Lists, top: Spot | null = null) => callLinks(d, top).map((l) => l.name);
  const stopped = fairDay(day([], [], [gap], { call }));
  assert.deepEqual(names(stopped), [north.center, same.center]);
  // A center that stands there with the top rating is not named two times.
  assert.deepEqual(names(stopped, spot("a", null, 2)), [north.center]);
  // No link without an address that is safe, and no name while there is a call.
  const bad = [{ ...north, url: "http://example.org" }, { url: north.url }, { center: "x" }];
  assert.deepEqual(names(fairDay(day([], [], [gap], { call: { ...call, sources: bad } }))), []);
  assert.deepEqual(names(fairDay(day([spot("a", 1, 2)], [], [gap], { call: { ...call, text: RANKED } }))), []);
  // An older answer names nobody. When the values run out, the names stay beside the same words.
  assert.deepEqual(names(fairDay(day([], [], [gap], { call: { text: NO_CALL } }))), []);
  assert.deepEqual(names(withoutRatings(stopped)), [north.center, same.center]);
});

test("the words that nobody may miss", () => {
  assert.equal(warningOf(spot("a", 1, 3)), null);
  assert.equal(warningOf(spot("a", null, 4)), "High danger");
  assert.equal(warningOf(spot("a", null, 5)), "Extreme danger");
  const high = { text: "Newer", official_forecast: null, sources: [] };
  assert.equal(warningOf(spot("a", null, 2, { published: null, high })), "May be High");
  assert.equal(warningOf(spot("a", null, 2, { published: null, high_may_apply: "Text" })), "Text");
  assert.match(warningOf(null) ?? "", /No avalanche data/);
});

test("a list says why a place must be read first, and each cause has its own words", () => {
  const high = { text: "Newer", official_forecast: null, sources: [] };
  const place = (name: string, s: Spot | null) => ({ name, spot: s });
  const calm = place("Calm", spot("a", 1, 3));
  const peak = place("Peak", spot("b", null, 4));
  const bowl = place("Bowl", spot("c", null, 4));
  const top = place("Top", spot("d", null, 5));
  const held = place("Held", spot("e", null, 2, { published: null, high }));
  const ridge = place("Ridge", spot("f", null, 2, { published: null, high_may_apply: "Text" }));
  const bare = place("Bare", null);
  const end = " Read the avalanche part first.";
  assert.equal(listWarning([calm]), null);
  assert.equal(listWarning([calm, peak, bowl])?.text, "High danger at Peak and Bowl." + end);
  assert.equal(listWarning([top])?.text, "Extreme danger at Top." + end);
  // No center published a High for these, so the words do not say that there is one.
  assert.equal(listWarning([held])?.text, "The danger may be High at Held." + end);
  assert.equal(listWarning([ridge])?.text, "A High may apply at Ridge. We cannot tell." + end);
  assert.equal(listWarning([bare])?.text, "No avalanche data for Bare." + end);
  for (const one of [held, ridge, bare]) assert.deepEqual(listWarning([one])?.quoted, []);
  // Each place with a warning is named, the published ones first, and each credit stands once.
  const all = listWarning([calm, bare, ridge, held, peak, bowl, top]);
  assert.match(all?.text ?? "", /^Extreme danger at Top\. High danger at Peak and Bowl\. .*Held.*Ridge.*Bare/);
  assert.doesNotMatch(all?.text ?? "", /Calm/);
  assert.equal(all?.quoted.length, 1);
  const later = spot("g", null, 4);
  if (later.published) later.published.valid_to = "2027-01-18T02:00:00Z";
  assert.equal(listWarning([peak, place("Later", later)])?.quoted.length, 2);
});

test("counting cautions with and without a class", () => {
  const snow = { code: "new_snow", name: "New snow", reason: "x", value: 8.7, unit: "in", limit: 3.9, source: "Made up", votes: 5 };
  assert.equal(cautionCount(spot("a", 1, 2, { cautions: [snow] })), "1 caution");
  const bare = { terrain: null, cautions: [snow, { ...snow, code: "strong_wind" }] };
  assert.equal(cautionCount(spot("a", null, 2, bare)), "2 weather cautions. Terrain not looked at");
  assert.equal(cautionCount(spot("a", null, 2, { terrain: null })), "Terrain not looked at");
  assert.equal(limitText(snow), "Limit 3.9 in. 5 of 5 forecasts. Source: Made up.");
});

test("each center once, and shorter reasons", () => {
  assert.deepEqual(linksOf([spot("a", 1, 2), spot("b", 1, 2)]), [
    { name: "Sample Avalanche Center", url: "https://example.org/sample-forecast" },
  ]);
  assert.equal(
    sentence("The official danger level is missing: the center gave no rating"),
    "The center gave no rating.",
  );
});

test("when the page itself ends the call, the official forecast of the place with gaps is named", () => {
  const north = "https://example.org/north";
  const gap = spot("c", null, 1, { incomplete: true, high_may_apply: "A High may apply here too.", official_forecast: north });
  const links = (d: Lists) => callLinks(d, null);
  // The server still had a call, so it named nobody.
  const stopped = fairDay(day([spot("a", 1, 2, { sources_not_read: undefined })], [], [gap]));
  assert.equal(stopped.call.text, NO_CALL);
  assert.deepEqual(links(stopped), [{ name: "Official forecast", url: north }]);
  const plain = fairDay(day([spot("a", 1, 2, { sources_not_read: undefined })], [], [{ ...gap, official_forecast: "http://example.org" }]));
  assert.deepEqual(links(plain), [], "no address that is not safe");
  // The values ran out: who the server named for its own "No call" stays there.
  const call = { text: NO_CALL, sources: [{ center: "North Center", url: north }] };
  const over = withoutRatings(fairDay(day([], [], [gap], { call })));
  assert.equal(over.call.text, NO_CALL);
  assert.deepEqual(links(over), [{ name: "North Center", url: north }]);
  assert.ok(spotsOf(over).every((s) => s.published === null));
});
