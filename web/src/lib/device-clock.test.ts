import assert from "node:assert/strict";
import { test } from "node:test";
import type { Results } from "./api.ts";
import { CLOCK_OFF_MS, clockFits, HIGH_HIDDEN, highDays, wentBack, withoutRatings } from "./device-clock.ts";

const NOW = Date.parse("2027-01-05T15:00:00Z");
const MINUTE = 60_000;
const at = (ms: number) => new Date(NOW + ms).toISOString();
const made = (change: object): Results =>
  ({ avalanche_state: "ok", server_time: at(0), days: [], ...change }) as unknown as Results;

test("the clock of the device has to fit to the one of the server", () => {
  assert.equal(CLOCK_OFF_MS, 5 * MINUTE);
  for (const [off, fits] of [
    [0, true],
    [5 * MINUTE, true],
    [-5 * MINUTE, true],
    [5 * MINUTE + 1000, false],
    [-5 * MINUTE - 1000, false],
    [3 * 60 * MINUTE, false],
    [-3 * 60 * MINUTE, false],
  ] as const)
    assert.equal(clockFits(made({}), NOW + off, NOW + off), fits, String(off));
});

test("no time of the server is no proof", () => {
  for (const time of [undefined, null, "", "x", "2027-99-01T00:00:00Z"])
    for (const state of ["ok", "missing", "a_new_word"])
      assert.equal(clockFits(made({ server_time: time, avalanche_state: state }), NOW, NOW), false);
  for (const state of ["off", undefined])
    assert.equal(clockFits(made({ server_time: undefined, avalanche_state: state }), NOW, NOW), true);
});

test("a clock that goes back while the page is open", () => {
  // The page stays open for hours with no new answer, and that is no fault of the clock.
  assert.equal(clockFits(made({}), NOW, NOW + 9 * 60 * MINUTE), true);
  assert.equal(clockFits(made({}), NOW, NOW - 4 * MINUTE), true);
  assert.equal(clockFits(made({}), NOW, NOW - 6 * MINUTE), false);
});

test("only the ratings go", () => {
  const weather = { kind: "most_snow", credit: null };
  const bare = { kind: "published_danger", credit: null };
  const rating = { kind: "published_danger", credit: { rating: "High" } };
  const possible = [{ may_be_high: true, text: "Not clear" }];
  const summary = {
    good_until: at(MINUTE),
    items: [rating, weather, bare],
    ratings_not_shown: [{ credit: { rating: "Low" } }],
    ratings_not_usable: possible,
  };
  const data = made({ run_at: "x", days: [{ date: "a", summary }, { date: "b", summary: null }] });
  const left = withoutRatings(data);
  assert.deepEqual(left.days[0]?.summary, {
    good_until: at(MINUTE),
    items: [weather],
    ratings_not_shown: [],
    ratings_not_usable: possible,
  });
  assert.equal(left.days[1]?.summary, null);
  assert.equal(left.run_at, "x");
  assert.equal(data.days[0]?.summary?.items.length, 3); // the answer itself stays
});

test("with a wrong clock a High keeps a caution with no level, for its days", () => {
  const credit = (rating: string) => ({
    center: "Example Avalanche Center",
    rating,
    issued_at: at(-20 * 60 * MINUTE),
    valid_from: at(-13 * 60 * MINUTE),
    valid_to: at(11 * 60 * MINUTE),
    url: "https://example.org/forecast",
    line: "Source: Example Avalanche Center.",
  });
  const sources = [{ name: "Example", place: "p", url: "https://example.org/forecast" }];
  const item = (rating: string) => ({
    kind: "published_danger",
    text: "One.",
    sources,
    credit: { ...credit(rating), ours: "This sentence is ours." },
  });
  const day = (date: string, change: object) => ({
    date,
    summary: { good_until: at(MINUTE), items: [], ratings_not_shown: [], ratings_not_usable: [], ...change },
  });
  const days = [
    day("high", { items: [item("High")] }),
    day("extreme", { ratings_not_shown: [{ places: ["p"], credit: credit("Extreme") }] }),
    day("possible", { ratings_not_usable: [{ places: ["p"], may_be_high: true }] }),
    day("low", { items: [item("Low")], ratings_not_shown: [{ places: ["p"], credit: credit("Considerable") }] }),
    day("no data", { ratings_not_usable: [{ places: ["p"], may_be_high: false }] }),
    { date: "nothing", summary: null },
  ];
  const data = made({ days });
  assert.deepEqual(highDays(data), ["high", "extreme", "possible"]);
  // It takes no time, so a device that is hours ahead or behind has the same days.
  assert.equal(highDays.length, 1);
  // The day is found in the answer itself. Without the ratings a published High is gone.
  assert.deepEqual(highDays(withoutRatings(data)), ["possible"]);
  assert.equal(
    HIGH_HIDDEN,
    "The last answer of our server had a rating that is or may be High. No call for this day.",
  );
});

test("a rating that is over does not come back when the clock goes back", () => {
  // The answer came at NOW, a Low ended 6 hours later, and then the clock went back 5 hours.
  const ended = NOW + 6 * 60 * MINUTE;
  const now = ended - 5 * 60 * MINUTE;
  assert.equal(clockFits(made({}), NOW, now), true); // still after the answer, so it looks good
  assert.equal(wentBack(ended, now), true);
  assert.equal(clockFits(made({}), NOW, now, wentBack(ended, now)), false);
  // A small step back is a normal correction of the clock.
  assert.equal(wentBack(ended, ended - 5 * MINUTE), false);
  assert.equal(wentBack(ended, ended - 5 * MINUTE - 1000), true);
  assert.equal(wentBack(0, NOW), false); // with no answer yet
  // With the part off there is no rating, so the clock does not matter.
  assert.equal(clockFits(made({ avalanche_state: "off" }), NOW, now, true), true);
});
