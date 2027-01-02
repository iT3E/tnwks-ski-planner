import assert from "node:assert/strict";
import { test } from "node:test";
import type { Call, Resort, Results, Row } from "./api.ts";
import * as week from "./week.ts";
import { driveText, spoken, tall, tooOld, whole } from "./week.ts";

const NOW = Date.parse("2027-01-02T12:00:00Z");
const DATE = "2027-01-03";
const row = (id: string, median_in: number | null, votes_arrived = 5) =>
  ({ id, median_in, votes_arrived, votes: { ecmwf: null, noaa: null, canada: null, dwd: null, ukmo: null } }) as unknown as Row;
const resort = (id: string) => ({ id, name: id.toUpperCase() }) as Resort;
const call = (change: Partial<Call> & { out?: Record<string, string> } = {}) => {
  const { out = {}, ...rest } = change;
  return {
    date: DATE,
    pick: "b",
    reason: "pick",
    drives: [{ state: {}, minutes: { a: 200, b: 126, c: 60, d: 30, e: 400 } }],
    ranking: ["a", "b", "c", "d", "e"].map((id) => ({ id, rank: null, removed: out[id] ?? null, backers: [], median_in: null })),
    ...rest,
  } as unknown as Call;
};
const at = (isTooOld = false): week.At => ({ isTooOld, now: NOW, reportHours: 24 });
type Asked = Call | null | undefined;
type Days = Parameters<typeof week.shownOn>[0];
const shownOn = (d: Days, c: Asked, chosen: string | null, isTooOld = false) =>
  week.shownOn(d, c, chosen, at(isTooOld));
const linesOf = (all: Resort[], r: Row[], c: Asked) => week.linesOf(all, r, c, at());
type Gap = Omit<Parameters<typeof week.gapsOf>[0], "rows" | "isTooOld"> & { rows?: Row[]; isTooOld?: boolean };
const gapsOf = (gap: Gap) => week.gapsOf({ rows, isTooOld: false, ...gap });
const rows = [row("a", 14.2), row("b", 13.6), row("c", null), row("d", 20), row("e", 30)];
const day = { date: DATE, resorts: rows };
const results = (hours: number) =>
  ({ run_at: new Date(NOW - hours * 3_600_000).toISOString(), old_after_hours: 9, too_old_after_hours: 36 }) as Results;

test("the pick is the one of the server, also when another place has more snow", () => {
  assert.deepEqual(shownOn(day, call(), null), { date: DATE, state: "pick", id: "b", inches: 13.6 });
  assert.equal(linesOf(rows.map((r) => resort(r.id)), rows, call())[0].id, "b");
});

test("only a day that the server looked at is a Stay home", () => {
  for (const reason of ["no_new_snow", "no_resort_in_limits", "no_open_resort"] as const)
    assert.equal(shownOn(day, call({ pick: null, reason }), null).state, "home");
  for (const reason of ["drives_not_known", "no_forecast", "forecasts_too_old"] as const)
    assert.equal(shownOn(day, call({ pick: null, reason }), null).state, "unknown");
  assert.equal(shownOn(day, null, null).state, "unknown");
  assert.equal(shownOn(day, undefined, null).state, "waits");
});

test("a number that is not known is null, and never 0", () => {
  assert.deepEqual(shownOn(day, call(), "c"), { date: DATE, state: "unknown", id: "c", inches: null });
  assert.match(spoken(shownOn(day, call(), "c"), "C", 60), /snow not known/);
  const zero = shownOn({ date: DATE, resorts: [row("a", 0)] }, call(), "a");
  assert.deepEqual([zero.state, zero.inches], ["place", 0]);
});

test("a closed place has no inches, also with a lot of snow, and comes last", () => {
  const closed = call({ out: { d: "closed", e: "over_limit" } });
  assert.deepEqual(shownOn(day, closed, "d"), { date: DATE, state: "closed", id: "d", inches: null });
  const lines = linesOf(rows.map((r) => resort(r.id)), rows, closed);
  assert.deepEqual(lines.map((l) => l.id), ["b", "a", "c", "e", "d"]);
  assert.deepEqual([lines[4].inches, lines[4].isClosed, lines[3].isOut], [null, true, true]);
});

test("with forecasts that are too old there is no number at all", () => {
  for (const chosen of [null, "a"])
    assert.deepEqual(shownOn(day, call(), chosen, true).inches, null);
  const shown = shownOn(day, call(), "a", true);
  const text = gapsOf({ data: results(50), now: NOW, since: null, shown, row: rows[0], call: call() });
  assert.match(text ?? "", /too old/);
});

test("the mark is there only when something is old or missing", () => {
  const at = { data: results(1), now: NOW, since: null, row: rows[0], call: call() as Call | null, shown: shownOn(day, call(), "a") };
  assert.equal(gapsOf(at), null);
  assert.equal(gapsOf({ ...at, data: results(12) }), "Read 12 hours ago.");
  assert.equal(gapsOf({ ...at, row: row("a", 14, 3) }), "3 of 5 forecasts.");
  assert.match(gapsOf({ ...at, since: NOW }) ?? "", /^Not read again since /);
  assert.match(gapsOf({ ...at, call: null }) ?? "", /^No answer/);
  const noDrive = call({ drives: [{ state: {}, minutes: {} }] });
  assert.equal(gapsOf({ ...at, call: noDrive }), "No drive time.");
});

test("the numbers as the picture has them", () => {
  assert.deepEqual([126, 60, 45].map(driveText), ["2 h 6 min", "1 h", "45 min"]);
  assert.deepEqual([13.6, 0.4, 0].map(whole), ["14", "0", "0"]);
  assert.equal(tall(15, [15, 3, null]), 100);
  // Two inches is no full bar in a week with little snow.
  assert.ok(tall(2, [2, 1, 0]) < 40);
  assert.equal(tall(null, [null]), 0);
});

const shutRow = (hours: number) => ({
  ...row("d", 20),
  report: { state: "read", url: "", fields: { open_status: "closed", time: new Date(NOW - hours * 3_600_000).toISOString() } },
}) as unknown as Row;

test("a place that says it is closed has no inches, with no call too", () => {
  for (const none of [null, undefined]) {
    const fresh = { date: DATE, resorts: [shutRow(1)] };
    assert.deepEqual(shownOn(fresh, none, "d"), { date: DATE, state: "closed", id: "d", inches: null });
    const line = linesOf([resort("d")], fresh.resorts, none)[0];
    assert.deepEqual([line.isClosed, line.inches], [true, null]);
    // An old report does not say that it is closed today, and the page does not guess.
    const old = { date: DATE, resorts: [shutRow(25)] };
    assert.equal(shownOn(old, none, "d").inches, null);
    assert.equal(linesOf([resort("d")], old.resorts, none)[0].inches, null);
  }
  assert.equal(shownOn({ date: DATE, resorts: [shutRow(25)] }, null, "d").state, "unknown");
  // The server has the word when it gave one.
  assert.equal(shownOn({ date: DATE, resorts: [shutRow(25)] }, call(), "d").state, "place");
});

test("a day at home has the mark when a place that counts has a gap", () => {
  const gap = (out: Record<string, string>, days: Row[]) => {
    const made = call({ pick: null, reason: "no_new_snow", out });
    const shown = shownOn({ date: DATE, resorts: days }, made, null);
    assert.equal(shown.state, "home");
    return gapsOf({ data: results(1), now: NOW, since: null, shown, row: undefined, rows: days, call: made });
  };
  assert.equal(gap({}, [row("a", 0), row("b", 1)]), null);
  assert.equal(gap({}, [row("a", 0, 4), row("b", 1, 1)]), "1 of 5 forecasts.");
  assert.equal(gap({ b: "drive_not_known" }, [row("a", 0), row("b", 14)]), "No drive time.");
  assert.equal(gap({ a: "closed", b: "over_limit" }, [row("a", 0, 1), row("b", 1, 1), row("c", 0)]), null);
});

test("the server says that the forecasts are too old, and the clock here does not", () => {
  const old = call({ pick: null, reason: "forecasts_too_old", ranking: [] });
  assert.equal(tooOld(results(1), NOW, { [DATE]: old }), true);
  assert.equal(tooOld(results(1), NOW, { [DATE]: call(), other: null }), false);
  assert.equal(tooOld(results(50), NOW, {}), true);
  const shown = shownOn(day, old, "a", true);
  assert.deepEqual([shown.state, shown.inches], ["unknown", null]);
  const text = gapsOf({ data: results(1), now: NOW, since: null, shown, row: rows[0], call: old, isTooOld: true });
  assert.equal(text, "The forecasts are too old.");
});
