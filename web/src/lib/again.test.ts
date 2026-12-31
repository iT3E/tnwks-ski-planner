import assert from "node:assert/strict";
import { test } from "node:test";
import { cameOver, due, READ_AGAIN_MS } from "./again.ts";

const MIN = 60_000;
const T = Date.parse("2027-01-05T15:00:00Z");
const made = (change: object) => ({ read: T, tried: T, fails: 0, overs: 0, busy: false, ...change });

test("the results are read again when the last read is over 10 minutes old", () => {
  assert.equal(due(made({}), T + READ_AGAIN_MS), false);
  assert.equal(due(made({}), T + READ_AGAIN_MS + 1), true);
  assert.equal(due(made({ busy: true }), T + 60 * MIN), false);
  // The clock of the device went back.
  assert.equal(due(made({}), T - MIN), true);
});

test("a failed read waits longer each time, and is no new read", () => {
  // The page looks each minute, and the server is away for 2 hours.
  let tries = made({});
  const at: number[] = [];
  for (let k = 1; k <= 120; k++) {
    if (!due(tries, T + k * MIN)) continue;
    at.push(k);
    tries = { ...tries, tried: T + k * MIN, fails: tries.fails + 1 };
  }
  assert.deepEqual(at.slice(0, 6), [11, 12, 14, 18, 26, 36]);
  assert.equal(at.length, 14);
  // One that works starts from new.
  assert.equal(due(made({ read: T + 120 * MIN }), T + 121 * MIN), false);
});

test("the results are read again when one of their ends comes", () => {
  const end = T + 3 * MIN;
  assert.equal(due(made({}), end - 1, [end]), false);
  assert.equal(due(made({}), end, [end, end + MIN]), true);
  assert.equal(due(made({ busy: true }), end, [end]), false);
  // An end of before this answer is no reason.
  assert.equal(due(made({ read: end + 5 * MIN, tried: end + 5 * MIN }), end + 6 * MIN, [end]), false);
  // A read that failed waits here too.
  const failed = made({ tried: end, fails: 1 });
  assert.equal(due(failed, end + MIN - 1, [end]), false);
  assert.equal(due(failed, end + MIN, [end]), true);
});

test("ends close together and answers that are over make no storm", () => {
  // Each second for 9 minutes, with a server that gives the same old answer each time.
  const run = (ends: number[], fail: boolean) => {
    let tries = made({});
    let count = 0;
    for (let at = T + 1000; at < T + 9 * MIN; at += 1000) {
      if (!due(tries, at, ends)) continue;
      count++;
      const overs = cameOver(ends, at) ? tries.overs + 1 : 0;
      tries = fail
        ? { ...tries, tried: at, fails: tries.fails + 1 }
        : { ...tries, read: at, tried: at, fails: 0, overs };
    }
    return count;
  };
  assert.equal(run([T + MIN], false), 4);
  assert.equal(run([T + MIN], true), 4);
  const many = Array.from({ length: 60 }, (_, k) => T + MIN + k * 1000);
  assert.ok(run(many, false) <= 9, String(run(many, false)));
  assert.equal(run([], false), 0);
});
