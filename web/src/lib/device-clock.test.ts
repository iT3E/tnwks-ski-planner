import assert from "node:assert/strict";
import { test } from "node:test";
import type { Results } from "./api.ts";
import { CLOCK_OFF_MS, clockFits, withoutRatings } from "./device-clock.ts";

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
