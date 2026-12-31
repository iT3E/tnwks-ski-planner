import assert from "node:assert/strict";
import { test } from "node:test";
import type { Call, Report, Results, Summary } from "./api.ts";
import { ageOf, confidenceText, duration, inches, liftsOpen, longDay, most, noneOpen, ratingWhere, removedText, standing, summaryItems, summaryRatings, unnamedRuns } from "./words.ts";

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
