import assert from "node:assert/strict";
import { test } from "node:test";
import type { Call, Report, Resort, Row, Vote } from "./api.ts";
import { heights, lessSnow, link, otherLimit, reportFacts, runText, snowAt, snowText, votesHead } from "./why.ts";

const NOW = Date.parse("2027-01-05T12:00:00Z");
const NAMES = { a: "Alpha", b: "Beta" };
const flip = (pick: string | null, more: object) => ({
  pick,
  reason: pick ? "pick" : "no_resort_in_limits",
  nearest: null,
  ...more,
});
const call = {
  pick: "a",
  ranking: [
    { id: "a", rank: 1, removed: null, backers: ["ecmwf", "noaa"], median_in: 6 },
    { id: "b", rank: 2, removed: null, backers: [], median_in: 7 },
    { id: "c", rank: null, removed: "over_limit", backers: [], median_in: 20 },
  ],
  flips: {
    snow: [
      flip("a", { less_in: 0 }),
      flip("a", { less_in: 0.5 }),
      flip("b", { less_in: 1 }),
      flip("b", { less_in: 1.5 }),
    ],
    limit: [
      flip(null, { limit_min: 60 }),
      flip("a", { limit_min: 65 }),
      flip("a", { limit_min: 70 }),
    ],
  },
} as unknown as Call;
const row = (more: object) => ({ id: "a", votes_arrived: 5, median_in: 6, ...more }) as unknown as Row;

test("the votes: backers in the choice, else only how many have a value", () => {
  assert.equal(votesHead(call, row({})), "2 of 5 forecasts put it near their best");
  assert.equal(votesHead(call, row({ id: "c" })), "5 of 5 forecasts have a value");
  assert.equal(votesHead(null, row({ votes_arrived: 3 })), "3 of 5 forecasts have a value");
});

test("the snow is compared only with resorts in the choice", () => {
  assert.equal(snowText(call, row({}), 5900), "1 resort in your limit gets more");
  assert.equal(snowText(call, row({ id: "b", median_in: 7 }), 5900), "No resort in your limit gets more");
  assert.match(snowText(call, row({ median_in: null }), 5900), /at 5,900 ft$/);
  assert.match(snowText(null, row({}), 5900), /^The middle one/);
});

test("the snow at a height, and no number when there is no table", () => {
  const table: [number, number][] = [[4000, 2], [6000, 8]];
  assert.equal(snowAt(table, 5000), 5);
  assert.equal(snowAt(table, 1000), 2);
  assert.equal(snowAt(table, 9000), 8);
  assert.equal(snowAt(null, 5000), null);
  assert.equal(snowAt([], 5000), null);
  const resort = { top_ft: 7000, mid_ft: 5000, base_ft: 4000 } as Resort;
  assert.deepEqual(
    heights(resort, row({ snow_by_elevation: null })).map((h) => h.snow),
    [null, 6, null],
  );
});

test("the time of a model run, and that a time is our estimate", () => {
  const vote = { source_time: "2027-01-05T06:00:00Z", source_time_basis: "estimated" } as Vote;
  assert.match(runText(vote, NOW), /6 hours ago \(our estimate/);
  assert.equal(runText({ ...vote, source_time: null }, NOW), "not known");
  assert.match(runText({ ...vote, source_time: "2027-01-05T11:00:00Z" }, NOW), /, 1 hour ago/);
});

test("a report shows numbers only when it is new, and no missing one as 0", () => {
  const report = (time: string | null) =>
    ({
      state: "read",
      url: "https://example.com",
      fields: { time, read_at: "2027-01-05T11:00:00Z", new_24h_in: 0, base_in: null, lifts_open: 4 },
    }) as Report;
  assert.deepEqual(reportFacts(report("2027-01-05T10:00:00Z"), 24, NOW).facts, [
    ["New snow, 24 hours", "0.0 in"],
    ["Open lifts", "4"],
  ]);
  assert.deepEqual(reportFacts(report("2027-01-03T10:00:00Z"), 24, NOW).facts, []);
  assert.deepEqual(reportFacts(report(null), 24, NOW).facts, []);
  const none: Report = { state: "link_only", url: "https://example.com", fields: {} };
  assert.match(reportFacts(none, 24, NOW).head, /do not read/);
});

test("what would change it: one line for each answer", () => {
  assert.deepEqual(lessSnow(call, NAMES), [
    { what: "As forecast, and up to 0.5 in less", answer: "Alpha", now: true },
    { what: "1.0 in less, or more", answer: "Beta", now: false },
  ]);
  const limits = otherLimit(call, 65, NAMES);
  assert.deepEqual(limits.map((p) => p.now), [false, true]);
  assert.equal(limits[0]?.what, "Limit of 1 h");
  assert.equal(limits[1]?.what, "Limit of 1 h 05 to 1 h 10, as now");
  assert.equal(limits[1]?.answer, "Alpha");
});

test("only a web address becomes a link", () => {
  assert.equal(link("https://example.com/a"), "https://example.com/a");
  assert.equal(link("javascript:alert(1)"), null);
  assert.equal(link(null), null);
});
