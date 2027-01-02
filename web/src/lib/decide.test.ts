import assert from "node:assert/strict";
import { test } from "node:test";
import { inspect } from "node:util";
import {
  choicesOf,
  countsText,
  type DayAnswer,
  FACTORS,
  fairKept,
  fittingText,
  fromLink,
  gearFor,
  highKey,
  highOf,
  type Place,
  type Question,
  startSettings,
  toLink,
  type Tour,
  usable,
  warningsAt,
  withPart,
} from "./decide.ts";

const START = startSettings();
const question = (ready: boolean | null = true): Question => ({
  date: "2027-01-16",
  starts: [{ town: "city", limit_min: 180 }],
  kind: "gentler",
  weights: START.weights,
  group: { gear_and_training: ready, passes: null },
});
const credit = {
  center: "Sample Avalanche Center",
  url: "https://example.org/sample-forecast",
  valid_from: "2027-01-16T02:00:00Z",
  valid_to: "2027-01-17T02:00:00Z",
};
const danger = {
  state: "ranked",
  level: 2,
  word: "Moderate",
  credits: [credit],
  official_forecast: credit.url,
};
const tour: Tour = {
  place: "hut",
  name: "Sample Hut",
  route_name: "Hut road",
  drive_min: 70,
  fitting: 3,
  drive_not_known: 0,
};
const value = { value: 1, unit: "in", text: "1 in" };
const fact = (factor: string) => ({
  factor,
  label: factor,
  weight: "matters" as const,
  side: null,
  size: 0,
  missing: false,
  resort: value,
  tour: value,
  text: "No side",
});
const go = (more: object = {}) => ({
  schema: 1,
  date: "2027-01-16",
  sample: true,
  sample_text: "Sample",
  call: "backcountry",
  reason: "compared",
  score: 1,
  headline: "Backcountry day",
  text: "Read the forecast",
  conditions: [],
  warnings: [],
  resort: null,
  tour,
  danger,
  facts: [fact("new_snow"), fact("avalanche_danger")],
  forecasts: null,
  good_until: "2027-01-17T02:00:00Z",
  ...more,
});
const isShown = (more: object, ready: boolean | null = true) => usable(go(more), question(ready), true);

test("a go needs all of its proof", () => {
  assert.ok(isShown({}));
  assert.ok(!isShown({}, null), "nobody said that everyone has gear and training");
  assert.ok(!isShown({}, false));
  const faults = {
    tour: { tour: null },
    danger: { danger: null },
    "no level": { danger: { ...danger, level: null, word: null } },
    "another state": { danger: { ...danger, state: "possible_high" } },
    "an open condition": { conditions: [{ code: "no_rating", text: "No rating" }] },
    "no end": { good_until: null },
    "a broken end": { good_until: "soon" },
  };
  for (const [name, more] of Object.entries(faults)) assert.ok(!isShown(more), name);
});

test("no credit, no rating, and a level has its own word", () => {
  for (const call of ["backcountry", "resort", "close"]) {
    for (const credits of [
      [],
      undefined,
      [null],
      [{ ...credit, center: " " }],
      [{ ...credit, url: "http://example.org" }],
      [{ ...credit, valid_to: credit.valid_from }],
      [{ ...credit, valid_from: undefined }],
      [credit, { ...credit, center: undefined }],
    ])
      assert.ok(!isShown({ call, danger: { ...danger, credits } }), call + JSON.stringify(credits));
    assert.ok(!isShown({ call, danger: { ...danger, word: "Low" } }));
    assert.ok(!isShown({ call, danger: { ...danger, level: 9, word: "Moderate" } }));
  }
});

test("with High there is no tour", () => {
  const high = { ...danger, state: "high", level: 4, word: "High" };
  assert.ok(isShown({ call: "resort", reason: "high_danger", tour: null, danger: high }));
  for (const call of ["backcountry", "backcountry_if", "close"])
    assert.ok(!isShown({ call, tour: null, danger: high, conditions: [{ code: "x", text: "x" }] }), call);
  assert.ok(!isShown({ call: "resort", danger: high }), "a tour beside High");
  assert.ok(!isShown({ call: "resort", danger: { ...high, state: "ranked" } }), "the level alone");
  assert.ok(!isShown({ call: "resort", danger: { ...danger, state: "high" } }), "the state alone");
  assert.ok(!isShown({ call: "resort", reason: "high_danger" }), "the reason alone");
});

test("a High that may not show any more is still known, and nothing else is one", () => {
  const url = credit.url;
  const end = Date.parse(credit.valid_to);
  const high = { ...danger, state: "high", level: 4, word: "High" };
  const broken = { danger: null, url, end: null };
  assert.deepEqual(highOf(go({ danger: high }), true), { danger: high, url, end });
  assert.deepEqual(highOf(go({ danger: high, good_until: null }), true), { danger: high, url, end });
  assert.deepEqual(highOf(go({ danger: high }), false), broken, "no level from an answer that is not whole");
  for (const more of [
    { danger: { ...danger, state: "high", level: null } },
    { reason: "high_danger" },
    { warnings: [{ code: "high_may_apply", text: "A High may apply here too." }] },
  ])
    for (const isWhole of [true, false]) assert.deepEqual(highOf(go(more), isWhole), broken, inspect(more));
  assert.deepEqual(highOf({ reason: "high_danger" }, false), { danger: null, url: null, end: null });
  assert.equal(highOf(go({ danger: { ...high, official_forecast: "http://example.org" } }), false)?.url, null);
  for (const data of [go(), go({ danger: null, warnings: null }), go({ warnings: [null] }), null, undefined, "High", 4])
    assert.equal(highOf(data, true), null);
});

test("a High belongs to a day, a start and a kind of tour", () => {
  const asked = question();
  const [city, town] = ["city", "town"].map((id) => ({ town: id, limit_min: 180 })) as [Place, Place];
  const same = (more: Partial<Question>) => highKey({ ...asked, ...more }) === highKey(asked);
  assert.ok(same({ group: { gear_and_training: false, passes: ["a"] } }));
  assert.ok(same({ weights: { ...START.weights, drive: "a_lot" } }));
  assert.ok(same({ starts: [{ ...city, limit_min: 240 }] }));
  assert.ok(!same({ date: "2027-01-17" }));
  assert.ok(!same({ kind: "any" }));
  assert.ok(!same({ starts: [town] }));
  assert.ok(!same({ starts: [city, town] }));
  // With two starts a limit can make another tour the closest one.
  const two = (limit_min: number) => highKey({ ...asked, starts: [city, { ...town, limit_min }] });
  assert.notEqual(two(180), two(240));
  const wide = (more: Partial<Question>) => highKey({ ...asked, starts: [city, town], ...more }, true);
  assert.equal(wide({}), wide({ starts: [city, { ...town, limit_min: 240 }] }));
  for (const more of [{ date: "2027-01-17" }, { kind: "any" as const }, { starts: [city] }, { starts: [city, city] }])
    assert.notEqual(wide({}), wide(more), inspect(more));
  const at = (lat: number) => highKey({ ...asked, starts: [{ lat, lon: -122, limit_min: 180 }] });
  assert.notEqual(at(47), at(46));
});

test("a list of credits that is missing or broken is no answer, also with no level", () => {
  const bare = { ...danger, state: "not_known", level: null, word: null };
  const shown = (credits: unknown) => isShown({ call: "resort", danger: { ...bare, credits } });
  assert.ok(shown([]));
  for (const credits of [null, undefined, {}, "x", [null]]) assert.ok(!shown(credits), inspect(credits));
});

test("a maybe names its condition", () => {
  const conditions = [{ code: "no_rating", text: "No rating" }];
  assert.ok(isShown({ call: "backcountry_if", conditions, danger: null }));
  assert.ok(!isShown({ call: "backcountry_if" }));
  assert.ok(!isShown({ call: "backcountry_if", conditions: [{ code: "no_rating", text: " " }] }));
  assert.ok(!isShown({ call: "backcountry_if", conditions, tour: null }));
});

for (const more of [
  { schema: 2 },
  { date: "2027-01-17" },
  { sample: false },
  { sample_text: null },
  { call: "go" },
  { headline: "" },
  { text: undefined },
  { warnings: undefined },
  { warnings: [{ code: "considerable" }] },
  { facts: null },
  { facts: [{ ...fact("wind"), text: null }] },
  { facts: [{ ...fact("wind"), resort: undefined }] },
  { facts: [{ ...fact("wind"), tour: undefined }] },
])
  test("no answer to this question, or a part is missing: " + inspect(more, { depth: 4 }), () => {
    assert.ok(isShown({ call: "resort" }));
    assert.ok(!isShown({ call: "resort", ...more }));
  });

test("what is no answer at all, and a sample on a real site", () => {
  for (const data of [null, undefined, "text", 1, []]) assert.ok(!usable(data, question(), true));
  // A real site never shows an invented answer.
  assert.ok(!usable(go({ call: "resort" }), question(), false));
  assert.ok(usable(go({ call: "resort", sample: false, sample_text: null }), question(), false));
});

test("a link holds the weights and the passes, and nothing else", () => {
  const made = { weights: { ...START.weights, new_snow: "a_lot" as const, drive: "no" as const }, passes: ["b", "a"] };
  const link = toLink(made);
  assert.ok(link.startsWith("#day?"), "all of it is after the #");
  assert.deepEqual(fromLink(link), { isOpen: true, settings: made });
  for (const passes of [null, []])
    assert.deepEqual(fromLink(toLink({ ...START, passes })).settings, { ...START, passes });
  const names = [...new URLSearchParams(link.slice(5)).keys()];
  assert.deepEqual(names, [...FACTORS.map(([factor]) => factor), "passes"]);
  const kept = { ...made, gear: { date: "2027-01-16", ready: true } };
  assert.equal(toLink(kept), link, "the answer on gear and training stays on the phone");
});

test("a broken link or an old phone gets the start values", () => {
  assert.deepEqual(fromLink("#day"), { isOpen: true, settings: null });
  assert.deepEqual(fromLink("#day?x=1"), { isOpen: true, settings: null });
  for (const hash of ["", "#", "#days", "#places", "#backcountry"]) assert.equal(fromLink(hash).isOpen, false);
  const odd = fromLink("#day?new_snow=huge&drive=a_lot&avalanche_danger=no&passes=a,<b>,a,").settings;
  assert.deepEqual(odd, { weights: { drive: "a_lot" }, passes: ["a"] });
  for (const text of [null, "", "{", "null", "[]", '{"weights":5,"passes":"a","gear":{"date":1,"ready":"yes"}}'])
    assert.deepEqual(fairKept(text), { ...START, gear: null }, String(text));
});

test("only what is valid in a link counts, and the rest stays as the person has it", () => {
  for (const all of ["new_snow=huge", "wind=", "passes=<b>", "passes=,", "avalanche_danger=no", "drive=&passes=A"])
    assert.deepEqual(fromLink("#day?" + all), { isOpen: true, settings: null }, all);
  const own = { weights: { ...START.weights, wind: "a_lot" as const, ticket_cost: "matters" as const }, passes: ["b"] };
  const over = (all: string) => withPart(own, fromLink("#day?" + all).settings ?? { weights: {}, passes: null });
  assert.deepEqual(over("drive=no&new_snow=huge&passes=<b>"), { ...own, weights: { ...own.weights, drive: "no" } });
  assert.deepEqual(over("passes="), { ...own, passes: [] }, "a group with no pass says so");
  assert.deepEqual(over("passes=a,<b>"), { ...own, passes: ["a"] });
  assert.deepEqual(over("wind=matters"), { ...own, weights: { ...own.weights, wind: "matters" } });
  // A stored list of broken names is no "No pass".
  assert.equal(fairKept('{"passes":["<b>"]}').passes, null);
  assert.deepEqual(fairKept('{"passes":[]}').passes, []);
});

test("the danger always counts, and the answer on gear holds for one day", () => {
  assert.deepEqual(choicesOf("avalanche_danger").map(([weight]) => weight), ["matters", "a_lot"]);
  assert.deepEqual(choicesOf("drive").map(([weight]) => weight), ["no", "matters", "a_lot"]);
  const kept = fairKept('{"gear":{"date":"2027-01-16","ready":false}}');
  assert.equal(gearFor(kept, "2027-01-16"), false);
  assert.equal(gearFor(kept, "2027-01-17"), null);
  assert.equal(countsText(START), "new snow, drive, wind, avalanche danger");
  assert.equal(
    countsText({ ...START, weights: { ...START.weights, drive: "a_lot", wind: "no" } }),
    "new snow, drive (a lot), avalanche danger",
  );
});

test("a route with no known drive is named and not compared", () => {
  assert.equal(fittingText(tour), "The closest of 3 routes that fit");
  assert.equal(fittingText({ ...tour, fitting: 1 }), "The only route that fits");
  assert.equal(
    fittingText({ ...tour, drive_not_known: 2 }),
    "The closest of 3 routes that fit. 2 more with no known drive, so not compared",
  );
});

test("no warning is lost, also with no fact beside it or with a new code", () => {
  const warnings = ["snow_raises_danger", "considerable", "high_may_apply", "new_code"].map((code) => ({ code, text: code }));
  const codes = (facts: string[], factor: string | null) =>
    warningsAt(go({ warnings, facts: facts.map(fact) }) as unknown as DayAnswer, factor).map((w) => w.code);
  const all = ["new_snow", "avalanche_danger"];
  assert.deepEqual(codes(all, "new_snow"), ["snow_raises_danger"]);
  assert.deepEqual(codes(all, "avalanche_danger"), ["considerable", "high_may_apply"]);
  assert.deepEqual(codes(all, null), ["new_code"]);
  assert.deepEqual(codes(["new_snow"], null), ["considerable", "high_may_apply", "new_code"]);
  assert.equal(codes([], null).length, 4);
});
