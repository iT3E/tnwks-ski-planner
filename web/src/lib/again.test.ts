import assert from "node:assert/strict";
import { test } from "node:test";
import { due, READ_AGAIN_MS } from "./again.ts";

const MIN = 60_000;
const T = Date.parse("2027-01-05T15:00:00Z");
const made = (change: object) => ({ read: T, tried: T, fails: 0, busy: false, ...change });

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
