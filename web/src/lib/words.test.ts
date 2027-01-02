import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import type { Call, Report, Results, Summary } from "./api.ts";
import {
  ageOf,
  avalancheState,
  confidenceText,
  dayEnd,
  dayStart,
  duration,
  hasTop,
  heldWhere,
  HOLD_MS,
  inches,
  liftsOpen,
  longDay,
  most,
  noneOpen,
  officialLinks,
  spokenDuration,
  spokenTimes,
  outOfTerm,
  ratingsMissing,
  ratingWhere,
  removedText,
  soundsHigh,
  sourceText,
  standing,
  summaryAfter,
  summaryEnds,
  summaryHeld,
  summaryItems,
  summaryPublished,
  summaryRatings,
  summaryTerms,
  summaryTimes,
  summaryTop,
  summaryUnsourced,
  surelyBelow,
  terrainClasses,
  unnamedRuns,
} from "./words.ts";

const NOW = Date.parse("2027-01-05T15:00:00Z");
const report = (fields: Report["fields"]): Report => ({ state: "read", url: "https://example.org/", fields });

test("a missing value is never a number", () => {
  assert.equal(inches(null), null);
  assert.equal(inches(0), "0.0");
  assert.equal(most([]), null);
  assert.equal(liftsOpen(report({ time: "2027-01-05T14:00:00Z", lifts_open: null }), 24, NOW), null);
  assert.equal(liftsOpen({ state: "link_only", url: "https://example.org/", fields: {} }, 24, NOW), null);
});

test("dates and times are in the words of the US", () => {
  assert.equal(longDay("2027-01-05"), "Tuesday, January 5");
  assert.equal(duration(135), "2 h 15");
  assert.equal(duration(120), "2 h");
  assert.equal(duration(125), "2 h 05");
  assert.equal(duration(45), "45 min");
});

test("a screen reader gets each time in full words", () => {
  for (const min of [0, 1, 45, 60, 61, 125, 135]) assert.equal(spokenTimes(duration(min)), spokenDuration(min));
  assert.equal(spokenTimes("2 h 20 to 2 h 35"), "2 hours 20 minutes to 2 hours 35 minutes");
  assert.equal(spokenTimes("Limit of 1 h 05 to 2 h, as now"), "Limit of 1 hour 5 minutes to 2 hours, as now");
  assert.equal(spokenTimes("Climb 2,400 ft, drive not known"), "Climb 2,400 ft, drive not known");
});

test("a report of zero lifts is a warning, and an old one is not shown", () => {
  const fresh = { read_at: "2027-01-05T14:00:00Z", none_open: "lifts" as const };
  assert.match(noneOpen(report({ ...fresh, none_open_time: "2027-01-05T14:00:00Z" }), 24, NOW) ?? "", /0 lifts running, as of Tue.+6:00.AM/);
  assert.match(noneOpen(report({ ...fresh, none_open_time: null }), 24, NOW) ?? "", /gives no time/);
  // An old snow report does not make a new count old.
  const beside = { ...fresh, time: "2027-01-01T14:00:00Z", none_open_time: "2027-01-05T14:00:00Z" };
  assert.ok(noneOpen(report(beside), 24, NOW));
  assert.equal(noneOpen(report({ ...fresh, none_open_time: "2027-01-01T14:00:00Z" }), 24, NOW), null);
  assert.equal(noneOpen(report({ ...fresh, read_at: "2027-01-01T14:00:00Z" }), 24, NOW), null);
  assert.equal(noneOpen(report({}), 24, NOW), null);
});

test("runs with no name are one line, and it says what they are", () => {
  const line = { area: false, points: [0, 0, 30, 40] };
  const bowl = { area: true, points: [0, 0, 100, 0, 100, 100, 0, 0] };
  assert.equal(unnamedRuns([]), null);
  assert.equal(unnamedRuns([line]), "1 short connector with no name");
  assert.equal(unnamedRuns([line, line]), "2 short connectors with no name");
  assert.equal(unnamedRuns([bowl]), "1 open bowl with no name");
  assert.equal(unnamedRuns([line, bowl]), "2 runs with no name");
  assert.equal(unnamedRuns([{ area: false, points: [0, 0, 0, 900] }]), "1 run with no name");
});

test("a resort that is not the pick says where it stands", () => {
  const call = {
    pick: "a",
    runner_up: "b",
    ranking: [
      { id: "a", removed: null },
      { id: "b", removed: null },
      { id: "c", removed: "over_limit" },
    ],
  } as unknown as Call;
  const names = { a: "Alpha", b: "Beta", c: "Gamma" };
  assert.equal(removedText(call, "a"), null);
  assert.equal(removedText(null, "c"), null);
  assert.equal(removedText(call, "c"), "over your limit");
  assert.match(standing(call, "b", names), /pick is Alpha\. This one is next/);
  assert.equal(standing(call, "c", names), "Not in the choice: over your limit. The pick is Alpha.");
  assert.match(standing({ ...call, pick: null, runner_up: null }, "b", names), /no pick for this day/);
  assert.match(standing(null, "a", names), /Add your start/);
});

test("the age of the forecasts", () => {
  const data = (run_at: string) => ({ run_at, old_after_hours: 12, too_old_after_hours: 24 }) as Results;
  assert.equal(ageOf(data("2027-01-05T10:00:00Z"), NOW), "new");
  assert.equal(ageOf(data("2027-01-05T01:00:00Z"), NOW), "old");
  assert.equal(ageOf(data("2027-01-03T01:00:00Z"), NOW), "too_old");
  assert.equal(ageOf(data("not a time"), NOW), "too_old");
});

test("the text says what the app cannot check", () => {
  const call = { confidence_steps: ["open_status_not_known", "pass_status_not_known"] } as Call;
  assert.equal(confidenceText(call), "We cannot check yet if the resort is open and if the pass is open.");
});

test("a summary goes away with its time, its sources or an avalanche rating", () => {
  const source = { name: "Page of the resort", place: "a", url: "https://example.com/" };
  const item = { kind: "missing", text: "One.", conflict: false, sources: [source], credit: null };
  const made = (change: object, until: string | null = "2027-01-05T15:00:01Z"): Summary => ({
    label: "Automatic summary",
    good_until: until,
    more_conflicts: 0,
    items: [{ ...item, ...change }],
  });
  assert.equal(summaryItems(made({}), NOW).length, 1);
  assert.equal(summaryItems(made({}, "2027-01-05T15:00:00Z"), NOW).length, 0);
  assert.equal(summaryItems(made({}, null), NOW).length, 0);
  assert.equal(summaryItems(made({ sources: [] }), NOW).length, 0);
  assert.equal(summaryItems(made({ sources: [{ ...source, url: "javascript:x" }] }), NOW).length, 0);
  assert.equal(summaryItems(made({ kind: "published_danger" }), NOW).length, 0);
  assert.equal(summaryItems(made({ credit: { center: "A" } }), NOW).length, 0);
  assert.deepEqual(summaryItems(null, NOW), []);
  // A line about the weather with no source is counted, and one about a rating is not.
  const bad = { ...source, url: "http://example.com/" };
  const count = (change: object) => summaryUnsourced(made(change), NOW);
  assert.deepEqual([{}, { sources: [] }, { sources: [bad] }, { sources: [bad, source] }].map(count), [0, 1, 1, 0]);
  assert.equal(count({ sources: [], kind: "published_danger" }), 0);
  assert.equal(summaryUnsourced(made({ sources: [] }), NOW + 1000), 0);
  assert.equal(summaryUnsourced(null, NOW), 0);
});

test("a published rating has all of its credit, or the page says that it is missing", () => {
  const credit = {
    center: "Example Avalanche Center",
    rating: "Considerable",
    issued_at: "2027-01-05T02:00:00Z",
    valid_from: "2027-01-05T02:00:00Z",
    valid_to: "2027-01-06T02:00:00Z",
    url: "https://example.org/forecast",
    line: "Source: Example Avalanche Center.",
  };
  const sources = [{ name: "Example", place: "p-1", url: "https://example.org/forecast" }];
  const sentence = { kind: "published_danger", text: "One.", conflict: false, sources };
  const made = (items: object[], ratings?: object[]) =>
    ({
      label: "Automatic summary",
      good_until: "2027-01-05T15:00:01Z",
      more_conflicts: 0,
      items,
      ratings_not_shown: ratings,
    }) as unknown as Summary;
  const rating = { places: [], zone: "Example Zone", band: null, credit };
  // With no sentence the list still shows, and in the order of the server.
  const two = made([], [rating, { ...rating, zone: "Zone 2" }]);
  assert.deepEqual(summaryRatings(two, NOW).list.map((r) => r.zone), ["Example Zone", "Zone 2"]);
  assert.equal(summaryRatings(two, NOW).missing, 0);
  assert.deepEqual(summaryRatings(two, NOW + 1000), { list: [], missing: 0 });
  // A sentence of ours has to say that it is ours.
  const ours = { ...credit, ours: "This sentence is ours." };
  assert.equal(summaryItems(made([{ ...sentence, credit: ours }]), NOW).length, 1);
  assert.equal(summaryItems(made([{ ...sentence, credit }]), NOW).length, 0);
  assert.equal(summaryRatings(made([{ ...sentence, credit }]), NOW).missing, 1);
  // A part of the credit is gone: not shown, and counted.
  for (const key of Object.keys(credit)) {
    const found = summaryRatings(made([], [{ ...rating, credit: { ...credit, [key]: "" } }]), NOW);
    assert.deepEqual([found.list.length, found.missing], [0, 1], key);
  }
  assert.equal(summaryRatings(made([]), NOW).missing, 0);
});

test("the height of a rating is in plain words, and a new value stays as it is", () => {
  const where = (zone: string | null, band: string | null) => ratingWhere({ zone, band }, []);
  assert.equal(where("Zone 1", "below_treeline"), "Zone 1, below treeline");
  assert.equal(where("Zone 1", "near_treeline"), "Zone 1, near treeline");
  assert.equal(where(null, "above_treeline"), "Above treeline");
  assert.equal(where("Zone 1", "Some_new band"), "Zone 1, Some_new band");
  assert.equal(where("Zone 1", null), "Zone 1");
  assert.equal(ratingWhere({ zone: null, band: null }, ["Place"]), "Place");
});

test("the ratings that may not show come with their reasons, the possible High first", () => {
  const reason = { code: "a", text: "A reason." };
  const row = {
    places: ["p-1"],
    zone: "Zone 1",
    band: "below_treeline",
    may_be_high: true,
    text: "A warning.",
    call: "No call for this day",
    reasons: [reason],
    official_forecast: "https://example.org/forecast",
    source: null,
  };
  const after = { text: "Out of date.", official_forecasts: ["https://example.org/forecast", "http://x"] };
  const made = (change: object) =>
    ({
      label: "Automatic summary",
      good_until: "2027-01-05T15:00:01Z",
      more_conflicts: 0,
      items: [],
      after_good_until: after,
      ratings_not_usable: [
        { ...row, may_be_high: false, text: null, official_forecast: "javascript:x" },
        row,
        { ...row, band: "new_band" },
        { ...row, places: [], zone: null, band: null },
      ],
      ...change,
    }) as Summary;
  const names = { "p-1": "Example Place" };
  const { high, other } = summaryHeld(made({}), NOW, names);
  // Those that say the same are one row with all of their spots.
  assert.deepEqual(high.map((h) => h.where), [
    ["Example Place, Zone 1, below treeline", "Example Place, Zone 1, new_band", "Place not known"],
  ]);
  assert.deepEqual([high[0]?.text, high[0]?.call, high[0]?.reasons], ["A warning.", "No call for this day", [reason]]);
  assert.deepEqual(other.map((h) => [h.text, h.official_forecast]), [[null, null]]);
  // A place with no name keeps its ID, so that it is not lost.
  assert.match(summaryHeld(made({}), NOW, {}).high[0]?.where[0] ?? "", /^p-1, /);

  // At the end only the text for that time stays, and nothing when there is none.
  assert.equal(summaryAfter(made({}), NOW), null);
  // A possible High waits a moment for the new answer, and the others do not.
  assert.deepEqual(summaryHeld(made({}), NOW + 1000, names), { high, other: [] });
  assert.deepEqual(summaryHeld(made({}), NOW + 1000 + HOLD_MS, names), { high: [], other: [] });
  assert.deepEqual(summaryAfter(made({}), NOW + 1000), {
    text: "Out of date.",
    links: ["https://example.org/forecast"],
  });
  assert.equal(summaryAfter(made({ after_good_until: null }), NOW + 1000), null);
  // No end: the server gives none when the weather is too old and no time is known.
  assert.equal(summaryHeld(made({ good_until: null }), NOW, names).high.length, 1);
  // The part is off, or the server does not know the fields.
  const off = made({ ratings_not_usable: undefined, after_good_until: undefined });
  assert.deepEqual(summaryHeld(off, NOW, names), { high: [], other: [] });
  assert.equal(summaryAfter(off, NOW + 1000), null);
  assert.equal(summaryAfter(null, NOW), null);
  assert.deepEqual([made({}), off, null].map(hasTop), [true, false, false]);
  assert.equal(hasTop(made({ ratings_not_usable: [{ ...row, may_be_high: false }] })), false);
});

test("the source of a possible High stays when a part of it is not known", () => {
  const source = {
    center: "Example Avalanche Center",
    issued_at: "2027-01-05T01:00:00Z",
    valid_from: "2027-01-05T02:00:00Z",
    valid_to: "2027-01-06T02:00:00Z",
    read_at: "2027-01-05T03:30:00Z",
    url: "https://example.org/forecast",
  };
  assert.equal(
    sourceText(source),
    "Source: Example Avalanche Center. Issued 5:00 PM Monday, January 4. " +
      "Valid 6:00 PM Monday, January 4 to 6:00 PM Tuesday, January 5. Read 7:30 PM Monday, January 4.",
  );
  const issued = "Source: Example Avalanche Center. Issued 5:00 PM Monday, January 4. ";
  const read = " Read 7:30 PM Monday, January 4.";
  assert.equal(
    sourceText({ ...source, valid_to: null }),
    issued + "Valid from 6:00 PM Monday, January 4, end not known." + read,
  );
  assert.equal(
    sourceText({ ...source, valid_from: "" }),
    issued + "Valid to 6:00 PM Tuesday, January 5, start not known." + read,
  );
  assert.match(sourceText({ ...source, read_at: "x" }) ?? "", /January 5\. Read time not known\.$/);
  assert.match(sourceText({ ...source, issued_at: null }) ?? "", /Center\. Issue time not known\. Valid 6/);
  assert.equal(
    sourceText({ ...source, center: null, issued_at: null, valid_from: null, valid_to: null, read_at: null }),
    "Source: name not known. Issue time not known. Valid time not known. Read time not known.",
  );
  assert.equal(sourceText(null), null);
});

const CREDIT = {
  center: "Example Avalanche Center",
  rating: "High",
  issued_at: "2027-01-05T02:00:00Z",
  valid_from: "2027-01-05T02:00:00Z",
  valid_to: "2027-01-06T02:00:00Z",
  url: "https://example.org/forecast",
  line: "Source: Example Avalanche Center.",
};
const HELD = {
  places: ["p-1"],
  zone: "Zone 1",
  band: "below_treeline",
  may_be_high: true,
  text: "A warning.",
  call: "No call for this day",
  reasons: [{ code: "a", text: "A reason." }],
  official_forecast: "https://example.org/forecast",
  source: null as object | null,
};
const made = (change: object) =>
  ({
    label: "Automatic summary",
    good_until: "2027-01-05T20:00:00Z",
    more_conflicts: 0,
    items: [],
    after_good_until: { text: "Out of date.", official_forecasts: ["https://example.org/forecast"] },
    ...change,
  }) as unknown as Summary;
const row = (change: object = {}, more: object = {}) => ({
  places: ["p-1"],
  zone: "Zone 1",
  band: null,
  conflict: false,
  credit: { ...CREDIT, ...change },
  ...more,
});

test("a published High is at the top, and nowhere a second time", () => {
  const high = ["High", "high", "Extreme", "4 - High", "5", "4.0"];
  const under = ["Low", "Moderate", "Considerable", "No rating", "Higher ground", "14", "0.4", ""];
  assert.deepEqual(high.map(soundsHigh), high.map(() => true));
  assert.deepEqual(under.map(soundsHigh), under.map(() => false));

  const ours = { ...CREDIT, ours: "This sentence is ours." };
  const item = { kind: "published_danger", text: "One.", conflict: true, sources: [], credit: ours };
  const all = made({
    items: [item, { ...item, text: "Two.", credit: { ...ours, rating: "Low" } }],
    ratings_not_shown: [
      row({}, { zone: "Zone 2" }),
      row({}, { zone: "Zone 3", places: undefined }),
      row({ rating: "Extreme" }),
      row({ rating: "Low" }),
      row({ line: "" }),
    ],
  });
  const found = summaryPublished(all, NOW, { "p-1": "Example Place" });
  // Extreme first. Rows with the same credit are one, with all of their spots.
  assert.deepEqual(found.map((p) => [p.credit.rating, p.text, p.where, p.conflict]), [
    ["Extreme", null, ["Zone 1, Example Place"], false],
    ["High", "One.", [], true],
    ["High", null, ["Zone 2, Example Place", "Zone 3"], false],
  ]);
  assert.deepEqual(summaryItems(all, NOW).map((i) => i.text), ["Two."]);
  assert.deepEqual(summaryRatings(all, NOW).list.map((r) => r.credit.rating), ["Low"]);
  assert.equal(summaryRatings(all, NOW).missing, 1);
  assert.equal(hasTop(all), true);
  assert.equal(hasTop(made({ ratings_not_shown: [row({ rating: "Low" })] })), false);
  // After the end only the text for that time is there.
  const later = Date.parse("2027-01-05T20:00:00Z") + HOLD_MS;
  assert.deepEqual(summaryTop(all, later, {}), {
    published: [],
    possible: [],
    terms: [],
    after: { text: "Out of date.", links: ["https://example.org/forecast"] },
  });
});

test("a rating is over at its own end and hidden before its own start", () => {
  const term = { valid_from: "2027-01-05T10:00:00Z", valid_to: "2027-01-05T18:00:00Z" };
  const at = (iso: string) => outOfTerm(term, Date.parse("2027-01-05T" + iso + "Z"));
  assert.deepEqual(
    ["09:59:59", "10:00:00", "17:59:59", "18:00:00"].map(at),
    ["early", null, null, "late"],
  );
  // The start counts for the shown day: for a High up to 5 PM, for one below it 7 AM.
  assert.equal(new Date(dayStart("2027-01-06")).toISOString(), "2027-01-06T15:00:00.000Z");
  assert.equal(new Date(dayStart("2027-04-06")).toISOString(), "2027-04-06T14:00:00.000Z");
  assert.equal(new Date(dayEnd("2027-01-06")).toISOString(), "2027-01-07T01:00:00.000Z");
  const DAY = "2027-01-06";
  const evening = Date.parse("2027-01-06T04:00:00Z");
  const eight = Date.parse("2027-01-06T16:00:00Z");
  const from = (iso: string) => ({ valid_from: iso, valid_to: "2027-01-07T20:00:00Z" });
  for (const [start, high, below, atEight] of [
    ["2027-01-06T15:00:00Z", null, null, null], // 7:00 AM
    ["2027-01-06T15:01:00Z", null, "early", null], // 7:01 AM
    ["2027-01-06T18:00:00Z", null, "early", "early"], // 10:00 AM
    ["2027-01-07T00:00:00Z", null, "early", "early"], // 4:00 PM
    ["2027-01-07T00:59:59Z", null, "early", "early"],
    ["2027-01-07T01:00:00Z", "early", "early", "early"], // 5:00 PM
  ] as const) {
    assert.equal(outOfTerm(from(start), evening, DAY), high, start);
    assert.equal(outOfTerm(from(start), eight, DAY), high, start);
    assert.equal(outOfTerm(from(start), evening, DAY, true), below, start);
    assert.equal(outOfTerm(from(start), eight, DAY, true), atEight, start);
    // The same in all that the page shows, and a level that is not known counts as a High.
    for (const [now, low] of [[evening, below], [eight, atEight]] as const) {
      const source = { ...CREDIT, read_at: null, ...from(start) };
      const { may_be_high: _m, ...unknown } = HELD;
      const all = made({
        good_until: "2027-01-07T04:00:00Z",
        ratings_not_shown: [
          row(from(start)),
          row({ ...from(start), rating: "Moderate" }),
          row({ ...from(start), rating: "A new word" }),
          row({ ...from(start), rating: "Considerable to High" }),
        ],
        ratings_not_usable: [{ ...HELD, source }, { ...unknown, places: ["p-2"], source }],
      });
      const top = summaryTop(all, now, {}, DAY);
      assert.deepEqual(
        top?.published.map((p) => p.credit.rating),
        high ? [] : ["High", "Considerable to High", "A new word"],
        start,
      );
      const possible = top?.possible[0];
      assert.deepEqual(
        [possible?.text, possible?.where.length, possible?.call],
        high ? [undefined, undefined, undefined] : ["A warning.", 2, "No call for this day"],
        start,
      );
      assert.equal(top?.terms.length, high ? 1 : 0, start);
      const list = summaryRatings(all, now, DAY).list.map((r) => r.credit.rating);
      assert.deepEqual(list, low ? [] : ["Moderate"], start);
    }
  }
  // With no day to compare, a start that is to come is early.
  assert.equal(outOfTerm(from("2027-01-06T15:00:00Z"), evening), "early");
  // Its end does not wait for the day.
  assert.equal(outOfTerm(term, Date.parse("2027-01-05T18:00:00Z"), "2027-01-06"), "late");
  assert.deepEqual(["Low", "moderate", "2 - Moderate", "3"].map(surelyBelow), [true, true, true, true]);
  // A text with a lower word and High is not surely below High.
  const mixed = ["Considerable to High", "Low, High above treeline", "3 - 4", "Moderate / Extreme"];
  assert.deepEqual(mixed.map(surelyBelow), [false, false, false, false]);
  assert.deepEqual(["High", "4", "No rating", "", "Example"].map(surelyBelow), [false, false, false, false, false]);
  // A time that nobody can read hides nothing.
  for (const bad of [null, undefined, {}, { valid_from: null, valid_to: "" }, { valid_from: "x", valid_to: "y" }])
    assert.equal(outOfTerm(bad as null, NOW), null);

  for (const [change, words] of [
    [{ valid_to: "2027-01-05T15:00:00Z" }, "ended 7:00 AM Tuesday, January 5."],
    [{ valid_from: "2027-01-05T15:00:01Z" }, "starts 7:00 AM Tuesday, January 5."],
  ] as const) {
    const source = { ...CREDIT, read_at: null, ...change };
    const all = made({
      items: [
        { kind: "published_danger", text: "One.", conflict: false, sources: [], credit: { ...source, ours: "Ours." } },
      ],
      ratings_not_shown: [row(change), row({ rating: "Low", ...change })],
      ratings_not_usable: [{ ...HELD, source }, { ...HELD, may_be_high: false, source }],
    });
    const top = summaryTop(all, NOW, {});
    assert.deepEqual([top?.published, top?.possible, top?.after], [[], [], null]);
    // It does not go without a word, and the line does not say the rating.
    const line = {
      text: "An avalanche rating is not shown now. Its valid time " + words,
      url: "https://example.org/forecast",
    };
    assert.deepEqual(summaryTerms(all, NOW), { high: [line], other: [line] });
    assert.deepEqual(summaryItems(all, NOW), []);
    assert.deepEqual(summaryRatings(all, NOW), { list: [], missing: 0 });
    assert.deepEqual(summaryHeld(all, NOW, {}), { high: [], other: [] });
    assert.ok(summaryTimes(all).includes(Date.parse(Object.values(change)[0] ?? "")));
  }
  assert.deepEqual(summaryTimes(made({ good_until: "x", ratings_not_shown: [row({ valid_to: "x", valid_from: "x" })] })), []);
});

test("an end that nobody can read counts as over", () => {
  const all = (good_until: string) =>
    made({ good_until, ratings_not_shown: [row()], ratings_not_usable: [HELD] });
  assert.equal(summaryTop(all("2027-01-05T20:00:00Z"), NOW, {})?.after, null);
  for (const bad of ["x", "2027-13-45T99:00:00Z", "soon"]) {
    const top = summaryTop(all(bad), NOW, {});
    assert.deepEqual([top?.published, top?.possible, top?.after?.text], [[], [], "Out of date."], bad);
    assert.deepEqual(summaryRatings(all(bad), NOW).list, [], bad);
  }
});

const SOURCE = { ...CREDIT, rating: undefined, line: undefined, read_at: "2027-01-05T03:00:00Z" };
const heldOf = (...rows: object[]) => summaryHeld(made({ ratings_not_usable: rows }), NOW, {});
const OTHER_SOURCES = [
  null,
  { ...SOURCE, center: "Another Center" },
  { ...SOURCE, issued_at: "2027-01-05T02:30:00Z" },
  { ...SOURCE, valid_from: "2027-01-05T02:30:00Z" },
  { ...SOURCE, valid_to: "2027-01-06T02:30:00Z" },
  { ...SOURCE, read_at: "2027-01-05T03:30:00Z" },
  { ...SOURCE, url: "https://example.org/another" },
];

test("rows that say something else are apart, whether they may be High or not", () => {
  for (const may_be_high of [true, false]) {
    const first = { ...HELD, may_be_high, source: SOURCE };
    const count = (change: object) => {
      const { high, other } = heldOf(first, { ...first, places: ["p-2"], ...change });
      return high.length + other.length;
    };
    assert.equal(count({ zone: "Zone 2", band: null }), 1);
    for (const change of [
      { may_be_high: !may_be_high },
      { text: "Another warning." },
      { call: "Another call" },
      { reasons: [] },
      { reasons: [{ code: "b", text: "A reason." }] },
      { reasons: [{ code: "a", text: "Another reason." }] },
      { reasons: [...HELD.reasons, { code: "b", text: "One more reason." }] },
      { official_forecast: "https://example.org/another" },
      { official_forecast: null },
    ])
      assert.equal(count(change), 2, JSON.stringify(change));
    // Another source is a part of the box of a possible High. The other rows stay apart.
    for (const source of OTHER_SOURCES)
      assert.equal(count({ source }), may_be_high ? 1 : 2, JSON.stringify(source));
  }
});

test("possible Highs that say the same are one box, and nothing of a row gets lost", () => {
  const b = { code: "b", text: "Reason B." };
  const reasons = [...HELD.reasons, b];
  const sources = [SOURCE, ...OTHER_SOURCES];
  const rows = Array.from({ length: 24 }, (_, k) => ({
    ...HELD,
    places: ["p-" + k],
    zone: "Zone " + (k % 8),
    source: sources[k % 8],
    // The same reasons in another order are the same reasons.
    reasons: k % 2 ? reasons : [...reasons].reverse(),
  }));
  const { high, other } = heldOf(...rows);
  assert.deepEqual([high.length, other.length], [1, 0]);
  const [box] = high;
  assert.deepEqual(box?.where, rows.map((r) => heldWhere(r as never, {})));
  assert.equal(new Set(box?.where).size, 24);
  assert.deepEqual([box?.text, box?.call, box?.official_forecast], [HELD.text, HELD.call, HELD.official_forecast]);
  assert.deepEqual(new Set(box?.reasons.map((r) => r.text)), new Set(reasons.map((r) => r.text)));
  // Each source once, beside its own places.
  assert.deepEqual(box?.parts.map((p) => p.source), sources);
  box?.parts.forEach((part, k) =>
    assert.deepEqual(part.where, rows.filter((r) => r.source === sources[k]).map((r) => heldWhere(r as never, {}))),
  );
  // Two rows that differ in one reason only: two boxes, each with its own places.
  const two = heldOf({ ...HELD, reasons }, { ...HELD, places: ["p-2"] }).high;
  assert.deepEqual(two.map((h) => [h.where, h.reasons.length]), [
    [["p-1, Zone 1, below treeline"], 2],
    [["p-2, Zone 1, below treeline"], 1],
  ]);
  // A published High of the same place is never in the box.
  const top = summaryTop(made({ ratings_not_shown: [row()], ratings_not_usable: rows }), NOW, {});
  assert.deepEqual([top?.published.length, top?.possible.length], [1, 1]);
  assert.deepEqual(top?.published[0]?.where, ["Zone 1, p-1"]);
});

test("that the forecast is not out yet is said only when the server says so", () => {
  const plain = "The forecast for this day is not out yet.";
  const about = "This warning is about a rating from Example Center that ends before this ski day starts.";
  const named = plain + " " + about;
  const out = { ...HELD, not_out: true, center: "Example Center" };
  const said = (...rows: object[]) =>
    heldOf(...rows).high.map((h) => [h.notOut, h.parts.map((p) => p.notOut)]);
  assert.deepEqual(said(out), [[named, [null]]]);
  for (const center of [null, undefined, "", " ", 5, {}])
    assert.deepEqual(said({ ...out, center }), [[plain, [null]]], String(center));
  for (const not_out of [false, undefined, null, "true", 1, {}, []])
    assert.deepEqual(said({ ...out, not_out }), [[null, [null]]], String(not_out));
  const { not_out: _n, ...absent } = out;
  assert.deepEqual(said(absent), [[null, [null]]]);
  // Only the field counts, and not a reason of the server.
  const why = { ...out, reasons: [{ code: "forecast_not_out", text: "It ends before." }] };
  assert.deepEqual(said(why), [[named, [null]]]);
  assert.deepEqual(said({ ...why, center: null }), [[plain, [null]]]);
  assert.deepEqual(said({ ...why, not_out: false }), [[null, [null]]]);
  // The warning and the call stay.
  const [box] = heldOf(out).high;
  assert.deepEqual([box?.text, box?.call, box?.where.length], ["A warning.", "No call for this day", 1]);
  // Once for a box with many sources, and only beside its own places when it is not so for all.
  const more = { ...out, places: ["p-2"], source: SOURCE };
  assert.deepEqual(said(out, more), [[named, [null, null]]]);
  assert.deepEqual(said(out, { ...more, not_out: false }), [[null, [named, null]]]);
  assert.deepEqual(said({ ...out, not_out: false }, more), [[null, [null, named]]]);
  assert.deepEqual(said(out, { ...more, source: null, center: null }), [[null, [named, plain]]]);
  assert.deepEqual(said(out, { ...more, source: null, not_out: false }), [[null, [named, null]]]);
  // Nothing about a row that is not a possible High.
  assert.deepEqual(heldOf({ ...out, may_be_high: false }).other.map((h) => h.notOut), [null]);
});

test("a published word that is not surely below High is at the top", () => {
  const words = ["Low", "2 - Moderate", "Considerable", "A new word", "High", "Considerable to High", "No rating", "Extreme"];
  const all = made({ ratings_not_shown: words.map((rating) => row({ rating })) });
  assert.deepEqual(summaryPublished(all, NOW, {}).map((p) => p.credit.rating), [
    "Extreme",
    "High",
    "Considerable to High",
    "A new word",
  ]);
  // "No rating" is in the lower list, with its credit.
  const list = summaryRatings(all, NOW).list;
  assert.deepEqual(list.map((r) => r.credit.rating), [...words.slice(0, 3), "No rating"]);
  assert.equal(list[3]?.credit.line, CREDIT.line);
  const isTop = (rating: string) => hasTop(made({ ratings_not_shown: [row({ rating })] }));
  assert.deepEqual(["No rating", "NO RATING", "  no rating "].map(isTop), [false, false, false]);
  const others = ["No rating yet", "No", "Rating", "No rating, High above treeline", "No  rating"];
  assert.deepEqual(others.map(isTop), others.map(() => true));
  assert.equal(hasTop(made({ ratings_not_shown: [row({ rating: "A new word" })] })), true);
  // The same for a sentence.
  const item = { kind: "published_danger", text: "One.", conflict: false, sources: [] };
  const one = made({ items: [{ ...item, credit: { ...CREDIT, rating: "A new word", ours: "Ours." } }] });
  assert.equal(summaryTop(one, NOW, {})?.published.length, 1);
  assert.equal(summaryItems(one, NOW).length, 0);
});

test("a row with a part that is not there does not break the page", () => {
  const { places: _p, reasons: _r, ...bare } = HELD;
  const all = made({
    items: undefined,
    ratings_not_usable: [bare, { ...bare, places: null, reasons: null, zone: null, band: null }],
    ratings_not_shown: [{ credit: CREDIT }, { credit: null }],
    after_good_until: { text: "Out of date." },
  });
  const top = summaryTop(all, NOW, {});
  assert.deepEqual(top?.possible.map((h) => [h.where, h.reasons]), [
    [["Place not known, Zone 1, below treeline", "Place not known"], []],
  ]);
  assert.deepEqual(top?.published.map((p) => p.where), [["Place not known"]]);
  assert.equal(summaryRatings(all, NOW).missing, 1);
  assert.equal(summaryUnsourced(all, NOW), 0);
  assert.deepEqual(summaryAfter(all, NOW + 1e9)?.links, []);
});

test("the state of the avalanche part", () => {
  const data = (state: unknown, summary: Summary | null = made({})) =>
    ({ avalanche_state: state, days: [{ date: "a", resorts: [], summary }] }) as unknown as Results;
  assert.deepEqual([undefined, "off", "ok", "missing", "new_word", null, ""].map((s) => avalancheState(data(s))), [
    "off",
    "off",
    "ok",
    "missing",
    "missing",
    "missing",
    "missing",
  ]);
  assert.equal(avalancheState(null), "off");
  // The part is on, and the day has no summary or is not there.
  assert.equal(ratingsMissing(data("ok"), ["a"]), false);
  assert.equal(ratingsMissing(data("ok", null), ["a"]), true);
  assert.equal(ratingsMissing(data("ok"), ["b"]), true);
  assert.equal(ratingsMissing(data("off", null), ["a"]), false);
  assert.equal(ratingsMissing(data("missing"), []), true);

  const centers = [{ name: "Example Center", url: "https://example.org/forecast" }, null, { name: "X", url: "http://x" }];
  const more = made({ after_good_until: { text: "", official_forecasts: ["https://example.org/forecast", "https://www.example.org/b"] } });
  assert.deepEqual(officialLinks(centers, data("missing", more)), [
    { name: "Example Center", url: "https://example.org/forecast" },
    { name: "example.org/b", url: "https://www.example.org/b" },
  ]);
  assert.deepEqual(officialLinks([], null), []);
});

test("a High that is only in the list of ratings with no sentence is at the top", () => {
  const all = made({ ratings_not_shown: [row()] });
  assert.equal(hasTop(all), true);
  const top = summaryTop(all, NOW, { "p-1": "Example Place" });
  assert.deepEqual(top?.published.map((p) => [p.text, p.where, p.credit.line]), [
    [null, ["Zone 1, Example Place"], "Source: Example Avalanche Center."],
  ]);
  assert.deepEqual([top?.possible, top?.terms, top?.after], [[], [], null]);
  // Below the warnings it is not a second time.
  assert.deepEqual(summaryRatings(all, NOW).list, []);
});

test("when one of two High ratings ends, the other stays until the new answer", () => {
  const end = "2027-01-05T18:00:00Z";
  const at = Date.parse(end);
  const source = { ...CREDIT, read_at: null, valid_to: end };
  const all = made({
    good_until: end,
    ratings_not_shown: [
      row({}, { zone: "Zone 2" }),
      row({ valid_to: end }, { zone: "Zone 3" }),
      row({ rating: "Low" }),
    ],
    ratings_not_usable: [{ ...HELD, source }, { ...HELD, source: null, places: ["p-2"] }, { ...HELD, may_be_high: false }],
  });
  const zones = (now: number) => summaryTop(all, now, {})?.published.flatMap((p) => p.where);
  assert.deepEqual(zones(at - 1), ["Zone 2, p-1", "Zone 3, p-1"]);
  for (const now of [at, at + HOLD_MS - 1]) {
    const top = summaryTop(all, now, {});
    assert.deepEqual(zones(now), ["Zone 2, p-1"]);
    assert.deepEqual(top?.possible.map((h) => h.where), [["p-2, Zone 1, below treeline"]]);
    assert.equal(top?.after, null);
    // All that is not a warning goes at the end.
    assert.deepEqual(summaryRatings(all, now).list, []);
    assert.deepEqual(summaryHeld(all, now, {}).other, []);
    assert.deepEqual(summaryTerms(all, now).other, []);
  }
  const top = summaryTop(all, at + HOLD_MS, {});
  assert.deepEqual([top?.published, top?.possible, top?.terms, top?.after?.text], [[], [], [], "Out of date."]);
  assert.ok(summaryTimes(all).includes(at + HOLD_MS));
  // Both have ended: nothing waits for the new answer.
  const both = made({ good_until: end, ratings_not_shown: [row({ valid_to: end })] });
  assert.equal(summaryTop(both, at, {})?.after?.text, "Out of date.");
  const days = { days: [{ summary: all }, { summary: null }, { summary: both }, { summary: made({ good_until: "x" }) }] };
  assert.deepEqual(summaryEnds(days as unknown as Results), [at]);
});

test("a sentence about a rating has its own valid time", () => {
  const item = (change: object) => ({
    kind: "published_danger",
    text: "One.",
    conflict: false,
    sources: [],
    credit: { ...CREDIT, rating: "Low", ours: "Ours.", ...change },
  });
  const texts = (change: object) => summaryItems(made({ items: [item(change)] }), NOW).length;
  assert.equal(texts({}), 1);
  assert.equal(texts({ valid_to: "2027-01-05T14:59:59Z" }), 0);
  assert.equal(texts({ valid_from: "2027-01-05T15:00:01Z" }), 0);
});

test("each kind of row has its own line when it is outside of its time", () => {
  const late = { valid_to: "2027-01-05T14:00:00Z" };
  const source = { ...CREDIT, read_at: null, ...late };
  const count = (change: object) => {
    const { high, other } = summaryTerms(made(change), NOW);
    return [high.length, other.length];
  };
  const item = { kind: "published_danger", text: "One.", conflict: false, sources: [] };
  assert.deepEqual(count({ items: [{ ...item, credit: { ...source, ours: "Ours." } }] }), [1, 0]);
  assert.deepEqual(count({ ratings_not_shown: [row({ ...late, rating: "Low" })] }), [0, 1]);
  assert.deepEqual(count({ ratings_not_usable: [{ ...HELD, source }] }), [1, 0]);
  assert.deepEqual(count({ ratings_not_usable: [{ ...HELD, may_be_high: false, source }] }), [0, 1]);
  // Lines with another time or another link are apart, and equal ones are one.
  const two = (change: object, more: object = {}) =>
    count({ ratings_not_usable: [{ ...HELD, source }, { ...HELD, ...more, source: { ...source, ...change } }] });
  assert.deepEqual(two({}), [1, 0]);
  assert.deepEqual(two({ valid_to: "2027-01-05T13:00:00Z" }), [2, 0]);
  assert.deepEqual(two({}, { official_forecast: "https://example.org/another" }), [2, 0]);
});

test("a link that is not https is never a link of the page", () => {
  const bad = ["http://example.org/forecast", "javascript:x", ""];
  const source = { ...CREDIT, read_at: null, valid_to: "2027-01-05T14:00:00Z" };
  for (const url of bad) {
    const after = { text: "Out of date.", official_forecasts: [url] };
    const all = made({ after_good_until: after, ratings_not_usable: [{ ...HELD, official_forecast: url, source }] });
    assert.deepEqual(summaryTerms(all, NOW).high.map((t) => t.url), [null], url);
    assert.deepEqual(summaryAfter(all, NOW + 1e9)?.links, [], url);
    const data = { avalanche_state: "missing", days: [{ date: "a", resorts: [], summary: all }] };
    assert.deepEqual(officialLinks([{ name: "Example", url }], data as unknown as Results), [], url);
    const held = made({ ratings_not_usable: [{ ...HELD, official_forecast: url }] });
    assert.equal(summaryHeld(held, NOW, {}).high[0]?.official_forecast, null, url);
  }
});

test("a class without a clear known has the notice, and no rank", () => {
  const notice = "Slope above not known";
  const one = { place: "p", name: "P", text: "Terrain class: Simple", ours: "Ours", notes: ["A", "B"] };
  const look = (more: object) =>
    terrainClasses({ classes: [{ ...one, ...more }] }).map((c) => [c.notice, c.no_rank]);
  const known = { state: "known", notice: null };
  assert.deepEqual(look({ slope_above: known, no_rank: [] }), [[null, []]]);
  assert.deepEqual(look({ slope_above: { state: "known", notice: "Slope above" } }), [["Slope above", []]]);
  assert.deepEqual(look({ slope_above: known, no_rank: ["Weather not known"] }), [[null, ["No rank", "Weather not known"]]]);
  // An answer that contradicts itself: a reason about the slope takes the "known" away.
  for (const why of [notice, "No rank: the rule for the slope above a place has not passed its check yet"])
    assert.equal(look({ slope_above: known, no_rank: [why] })[0]?.[0], notice, why);
  const two = { slope_above: { state: "not_known", notice }, no_rank: ["Weather not known"] };
  assert.deepEqual(look(two), [[notice, ["No rank", "Weather not known"]]]);
  for (const state of ["not_checked", "not_known", "passed", "KNOWN", "", null, undefined])
    assert.deepEqual(look({ slope_above: { state, notice: null }, no_rank: [] }), [[notice, ["No rank"]]], String(state));
  for (const slope_above of [undefined, null, {}])
    assert.deepEqual(look({ slope_above }), [[notice, ["No rank"]]]);
  const why = { slope_above: { state: "not_checked", notice }, no_rank: ["No rank: why"] };
  assert.deepEqual(look(why), [[notice, ["No rank: why"]]]);
  // Our class never shows without its notes and the words that it is ours.
  for (const gone of [{ notes: [] }, { notes: undefined }, { ours: "" }, { text: "" }])
    assert.deepEqual(look({ slope_above: known, ...gone }), [], JSON.stringify(gone));
  assert.deepEqual(terrainClasses({}), []);
  // Each rating on the screen goes through this one part.
  const source = readFileSync(new URL("../components/day-summary.tsx", import.meta.url), "utf8");
  const body = source.split("export function CreditLine")[1]?.split("\n}\n")[0] ?? "";
  assert.ok(body.includes("<Classes credit={credit} />"), body);
});

test("the words about a missing terrain class stay beside the rating", () => {
  const terrain = "Terrain class not known";
  const item = { kind: "published_danger", text: "One.", conflict: false, sources: [] };
  const all = made({
    items: [{ ...item, credit: { ...CREDIT, ours: "Ours.", terrain } }],
    ratings_not_shown: [row({ rating: "Low", terrain }), row({ rating: "High" }), row({ terrain })],
  });
  assert.deepEqual(summaryRatings(all, NOW).list.map((r) => r.credit.terrain), [terrain]);
  // One rating with the words and one without them are never one box.
  const high = summaryPublished(all, NOW, {});
  assert.deepEqual(high.map((p) => p.credit.terrain).sort(), [terrain, terrain, undefined]);
  // Each rating on the screen goes through this one part.
  const source = readFileSync(new URL("../components/day-summary.tsx", import.meta.url), "utf8");
  const body = source.split("export function CreditLine")[1]?.split("\n}\n")[0] ?? "";
  assert.ok(body.includes("{credit.terrain}"), body);
});
