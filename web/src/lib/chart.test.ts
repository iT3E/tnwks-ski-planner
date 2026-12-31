import assert from "node:assert/strict";
import { test } from "node:test";
import { type Dot, placeLabels, tapped, ticks } from "./chart.ts";

const dot = (id: string, x: number, y: number, name = "A resort"): Dot => ({ id, name, x, y });

test("the steps are round and hold the highest value", () => {
  assert.deepEqual(ticks(9, [1, 2, 3, 5, 10]), [0, 2, 4, 6, 8, 10]);
  assert.deepEqual(ticks(4, [1, 2, 3, 5, 10]), [0, 1, 2, 3, 4]);
  assert.deepEqual(ticks(290, [60, 120]), [0, 60, 120, 180, 240, 300]);
  assert.ok((ticks(700, [60, 120]).at(-1) ?? 0) >= 700);
});

test("no label covers another label or a dot, and none leaves the chart", () => {
  const one = placeLabels([dot("a", 100, 100)], 340, 280);
  assert.deepEqual(one, [{ id: "a", x: 110, y: 104, anchor: "start" }]);
  // Next to the right edge the name goes to the left.
  assert.equal(placeLabels([dot("a", 330, 100)], 340, 280)[0]?.anchor, "end");
  // The dot of b is where the name of a would start.
  assert.equal(placeLabels([dot("a", 100, 100), dot("b", 125, 100)], 340, 280)[0]?.anchor, "end");
  // Many dots in one place: the first ones get a name, and the rest none.
  const heap = Array.from({ length: 12 }, (_, i) => dot("d" + i, 170 + (i % 3), 140 + (i % 4)));
  assert.ok(placeLabels(heap, 340, 280).length < 12);
});

test("a second tap in the same place takes the next resort", () => {
  const dots = [dot("a", 100, 100), dot("b", 104, 100), dot("far", 300, 200)];
  assert.equal(tapped(dots, 99, 100, null), "a");
  assert.equal(tapped(dots, 99, 100, "a"), "b");
  assert.equal(tapped(dots, 99, 100, "b"), "a");
  assert.equal(tapped(dots, 200, 20, "a"), null);
});
