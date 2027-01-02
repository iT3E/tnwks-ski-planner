import assert from "node:assert/strict";
import { test } from "node:test";
import { Camera, face, fit, front, startYaw, type View } from "./camera.ts";
import { cells, MIDDLE, order, sortTrees, veil } from "./fringe.ts";
import { areas, corridors, downPath, inside, liftPath, plant, routePath, runPath, spread } from "./land.ts";
import {
  type About,
  decode,
  groundSources,
  heightAt,
  isSketch,
  load,
  type Mountain,
  ROUTE_COLORS,
  routeLabel,
} from "./pack.ts";
import { firstDetail, isSoftware, Steps, Watch } from "./quality.ts";

const about: About = {
  schema: 1,
  id: "test",
  half_x: 100,
  half_y: 200,
  heights: { cell: 10, nx: 21, ny: 41, low_m: 1000, step_m: 0.1 },
  trees: { cell: 5, nx: 41, ny: 81, photo_year: "2023" },
  runs: [
    { id: "way/1", name: "Bowl", level: "expert", area: true, points: [-50, -50, 50, -50, 50, 50, -50, 50, -50, -50] },
    { id: "way/2", level: "easy", area: false, points: [90, 0, 0, 0, -90, 50] },
  ],
  lifts: [{ id: "way/3", name: "Chair", kind: "chair_lift", seats: 4, points: [-90, 0, 90, 0] }],
  map_date: "2026-12-31",
};
// A plane that rises to the west, packed in the same way as mountains.py does.
const plane = (i: number, _j: number) => (20 - i) * 50;
function packed(): ArrayBuffer {
  const { nx, ny } = about.heights;
  const size = nx * ny;
  const out = new Uint8Array(size * 2 + Math.ceil((41 * 81) / 4)).fill(255, size * 2);
  for (let j = 0; j < ny; j++)
    for (let i = 0; i < nx; i++) {
      const left = i ? plane(i - 1, j) : 0;
      const under = j ? plane(i, j - 1) : 0;
      const corner = i && j ? plane(i - 1, j - 1) : 0;
      const rest = plane(i, j) - left - under + corner;
      const zigzag = rest >= 0 ? rest * 2 : -rest * 2 - 1;
      out[j * nx + i] = zigzag & 255;
      out[size + j * nx + i] = zigzag >> 8;
    }
  return out.buffer;
}
const land: Mountain = decode(about, packed());

test("the heights come back from the file", () => {
  assert.equal(land.heights[0], 100);
  assert.ok(Math.abs(heightAt(land, 0, 0) - 50) < 1e-3);
  assert.ok(heightAt(land, -100, 0) > heightAt(land, 100, 0));
  assert.throws(() => decode(about, new ArrayBuffer(8)));
});

test("ground with no named source is not for drawing", () => {
  const named = { title: "Sample survey", url: "https://example.org/survey" };
  const from = (ground_sources: unknown) => groundSources({ ...about, ground_sources } as About);
  assert.deepEqual(from([named]), [named]);
  assert.deepEqual(from([{ title: "Made up" }, named]), [{ title: "Made up" }, named]);
  for (const bad of [undefined, null, [], {}, "Sample survey", [null], [{}], [{ title: " " }], [{ title: 3 }]])
    assert.equal(from(bad), null, JSON.stringify(bad));
  // One source with no title is enough, because part of the ground then has no source.
  assert.equal(from([named, { url: named.url }]), null);
  // The map of a resort has no such field, and is read as before.
  assert.equal(groundSources(about), null);
  assert.equal(land.about, about);
});

test("chairs go up, also when the map has the line from the top", () => {
  const { points, low, high } = liftPath(land, about.lifts[0]);
  assert.equal(points[0][0], 90);
  assert.ok(points[0][2] < (points.at(-1)?.[2] ?? 0));
  assert.ok(high > low);
  assert.equal(Math.round(runPath(land, about.runs[1]).high - runPath(land, about.runs[1]).low), 90);
});

test("the eye stands at the base, and the matrix agrees with the projection", () => {
  const yaw = startYaw(about.lifts, (x, y) => heightAt(land, x, y));
  assert.ok(Math.abs(yaw) < 1e-9, "the land rises to the west, so the eye is in the east");
  const camera = new Camera(land, 40);
  const view: View = { yaw: 0.4, pitch: 0.7, far: 2, x: 10, y: -20 };
  camera.look(view, 400, 300);
  const m = camera.matrix();
  const p = [...camera.place(30, 60, 55), 1];
  const clip = [0, 1, 2, 3].map((r) => p.reduce((sum, v, c) => sum + v * m[c * 4 + r], 0));
  const [x, y, z] = camera.project(30, 60, 55);
  assert.ok(Math.abs((clip[0] / clip[3] / 2 + 0.5) * 400 - x) < 1e-3);
  assert.ok(Math.abs((0.5 - clip[1] / clip[3] / 2) * 300 - y) < 1e-3);
  assert.ok(Math.abs(clip[3] - z) < 1e-5);
  const spot = camera.ground(...(camera.project(30, 60, heightAt(land, 30, 60)).slice(0, 2) as [number, number]));
  assert.ok(spot && Math.hypot(spot[0] - 30, spot[1] - 60) < 45);
});

test("the first view holds each place", () => {
  const camera = new Camera(land, 40);
  const places: [number, number, number][] = [[-90, -150, 90], [90, 150, 5]];
  const room = { side: 20, top: 60, bottom: 40 };
  const far = fit(camera, { yaw: 0, pitch: 0.7, far: 1, x: 0, y: 0 }, places, 390, 440, room);
  camera.look({ yaw: 0, pitch: 0.7, far, x: 0, y: 0 }, 390, 440);
  for (const p of places) {
    const [x, y] = camera.project(...p);
    assert.ok(x >= 19 && x <= 371 && y >= 59 && y <= 401);
  }
});

test("an open bowl fills its cells, and trees stand only in the forest", () => {
  const mask = areas(land, 5, 41, 81);
  assert.equal(mask[(40 * 41 + 20) * 4 + 3], 255);
  assert.equal(mask[(2 * 41 + 2) * 4 + 3], 0);
  assert.ok(inside(about.runs[0].points, 0, 0) && !inside(about.runs[0].points, 60, 0));
  assert.ok(plant(land, null, 10).length > 0);
  assert.equal(plant({ ...land, trees: new Uint8Array(41 * 81) }, null, 10).length, 0);
  assert.equal(plant({ ...land, trees: null }, null, 10).length, 0);
});

// The land of a spot: no runs and no lifts, only a route. It goes up to the west here.
const routes = [{ id: "route-1", name: "Route", points: [80, -100, 0, 0, -80, 100] }];
const spot: Mountain = { ...land, about: { ...about, runs: [], lifts: [], routes } };

test("a route lies on the ground, from its start to its end", () => {
  const { points, low, high } = routePath(spot, routes[0]);
  assert.deepEqual([points[0][0], points[0][1]], [80, -100]);
  assert.deepEqual([points.at(-1)?.[0], points.at(-1)?.[1]], [-80, 100]);
  for (const [x, y, h] of points) assert.ok(Math.abs(h - 2 - heightAt(spot, x, y)) < 1e-3);
  assert.ok(Math.abs(high - low - 80) < 0.5);
  const yaw = startYaw(routes, (x, y) => heightAt(spot, x, y));
  assert.ok(Math.cos(yaw) > 0, "the eye stands on the side of the start");
});

test("no tree stands on a route", () => {
  const { cell, nx, ny } = about.heights;
  const free = corridors(spot, cell, nx, ny);
  assert.equal(free[20 * nx + 10], 255);
  assert.equal(free[20 * nx + 0], 0);
  assert.equal(Math.max(...corridors({ ...spot, about: { ...spot.about, routes: undefined } }, cell, nx, ny)), 0);
});

test("a way down has its own line, and an unknown one has none", () => {
  const down = [-80, 100, 60, 60, 80, -100];
  const { points } = downPath(spot, { ...routes[0], down });
  assert.deepEqual([points[0][0], points[0][1]], [-80, 100]);
  assert.deepEqual([points.at(-1)?.[0], points.at(-1)?.[1]], [80, -100]);
  for (const none of [undefined, null, []]) assert.deepEqual(downPath(spot, { ...routes[0], down: none }).points, []);
  const { cell, nx, ny } = about.heights;
  const free = (d?: number[]) =>
    corridors({ ...spot, about: { ...spot.about, routes: [{ ...routes[0], down: d }] } }, cell, nx, ny);
  const at = Math.round((60 + about.half_y) / cell) * nx + Math.round((60 + about.half_x) / cell);
  assert.equal(free()[at], 0);
  assert.equal(free(down)[at], 255, "no tree stands on the way down");
});

test("a line is a sketch until the file says that it is not", () => {
  for (const sketch of [undefined, null, true]) {
    assert.equal(isSketch({ ...routes[0], sketch }), true);
    assert.equal(routeLabel({ ...routes[0], sketch }), "Route (our sketch)");
  }
  assert.equal(routeLabel({ ...routes[0], sketch: false }), "Route");
});

test("no route has a color of the danger scale", () => {
  for (const color of ROUTE_COLORS) {
    const [r, g, b] = [1, 3, 5].map((i) => Number.parseInt(color.slice(i, i + 2), 16));
    assert.ok(b >= 0x30 && Math.max(r, g, b) > 0x50, "not black and not pure");
    assert.ok(r < 0xa0 && g < 0xa0, "no red, orange, yellow or green");
  }
  assert.equal(new Set(ROUTE_COLORS).size, ROUTE_COLORS.length);
});

test("the files of a spot come from the folder that the answer names", async () => {
  const before = globalThis.fetch;
  const asked: string[] = [];
  globalThis.fetch = (async (url: string) => {
    asked.push(url);
    if (url.endsWith("index.json")) return Response.json(["test"]);
    return url.endsWith(".json") ? Response.json(spot.about) : new Response(packed());
  }) as typeof fetch;
  try {
    const made = await load("test", undefined, "/folder/");
    assert.deepEqual(made?.about.routes, routes);
    assert.equal(await load("other", undefined, "/folder/"), null);
    assert.deepEqual(asked, ["/folder/index.json", "/folder/test.json", "/folder/test.bin", "/folder/index.json"]);
  } finally {
    globalThis.fetch = before;
  }
});

test("a slow device gets less detail", () => {
  assert.equal(firstDetail("Google SwiftShader"), 2);
  assert.equal(firstDetail("Apple GPU"), 0);
  assert.equal(firstDetail("Adreno", 8, 4), 1);
  const watch = new Watch();
  const middles = [];
  for (let k = 1; k < 25; k++) middles.push(watch.frame(k * 60));
  assert.deepEqual(middles.filter((m) => m !== null), [60]);
  assert.equal(new Steps().next(0, 60), "lower");
  assert.equal(new Steps().next(0, 16), "keep");
});

test("a device that stays too slow at the lowest detail gets the flat map", () => {
  assert.ok(isSoftware("ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device), SwiftShader)"));
  assert.ok(isSoftware("llvmpipe (LLVM 19)"));
  assert.ok(!isSoftware("Apple GPU"));
  const steps = new Steps();
  assert.equal(steps.next(2, 60), "keep", "slow, but a person can turn it");
  assert.equal(steps.next(2, 400), "keep", "one slow moment is not enough");
  assert.equal(steps.next(2, 60), "keep");
  assert.equal(steps.next(2, 400), "keep");
  assert.equal(steps.next(2, 400), "flat");
});

test("very slow frames count, and a hidden tab does not", () => {
  const slow = new Watch();
  const middles = [];
  for (let k = 1; k < 9; k++) middles.push(slow.frame(k * 1200));
  assert.ok(middles.includes(1200));
  const hidden = new Watch();
  let now = 1000;
  hidden.frame(now);
  now += 60_000;
  assert.equal(hidden.frame(now), null);
  let middle = null;
  while (middle === null) middle = hidden.frame((now += 16));
  assert.equal(middle, 16);
});

test("a larger forest does not get more trees than that of Crystal Mountain", () => {
  assert.equal(spread(land), 1);
  assert.equal(spread({ ...land, trees: null }), 1);
  const nx = 1200;
  const trees = { cell: 6.25, nx, ny: nx, photo_year: "2023" };
  const wide = { ...land, about: { ...land.about, trees }, trees: new Uint8Array(nx * nx).fill(3) };
  const area = (nx * 6.25) ** 2;
  assert.ok(Math.abs(area / spread(wide) ** 2 - 14_300_000) < 1);
});

/** Land of 3 by 4 km, large enough for strips of the full width. */
const large: About = { ...about, half_x: 1500, half_y: 2000, heights: { ...about.heights, nx: 301, ny: 401 } };

test("the parts of the grid hold each cell one time", () => {
  for (const [land, step] of [[large, 1], [large, 2], [about, 1], [about, 2]] as const) {
    const { index, parts, row, inner } = cells(land, step);
    const rows = Math.ceil((land.heights.ny - 1) / step) + 1;
    const first = new Set<number>();
    for (let at = 0; at < index.length; at += 6) first.add(index[at]);
    assert.equal(index.length, (row - 1) * (rows - 1) * 6);
    assert.equal(first.size, (row - 1) * (rows - 1));
    assert.equal(parts.reduce((sum, part) => sum + part.count, 0), index.length);
    // All corners of the middle lie inside its border.
    const { from, count } = parts[MIDDLE];
    assert.ok(count > 0);
    for (const point of index.subarray(from, from + count)) {
      const x = (point % row) * step * land.heights.cell - land.half_x;
      const y = Math.floor(point / row) * step * land.heights.cell - land.half_y;
      assert.ok(x >= inner.west && x <= inner.east && y >= inner.south && y <= inner.north);
    }
  }
});

test("the land fades only outside of the runs and lifts", () => {
  for (const step of [1, 2]) {
    const { inner } = cells(large, step);
    assert.equal(inner.fade, 400);
    assert.deepEqual([inner.west, inner.east, inner.south, inner.north], [-1100, 1100, -1600, 1600]);
  }
});

test("each tree is in the part of the land under it", () => {
  const { inner } = cells(large, 1);
  const at = [[0, 0], [-1400, 1900], [1400, 0], [0, -1900], [0, 1900], [10, 10]];
  const sorted = sortTrees(new Float32Array(at.flatMap(([x, y], k) => [x, y, 1, k])), inner);
  assert.deepEqual(sorted.map((list) => [...list].filter((_, k) => k % 4 === 3)), [[0, 5], [1], [2], [3], [4]]);
});

test("the strips are drawn from the back to the front", () => {
  const { inner } = cells(large, 1);
  assert.deepEqual(order([0, 0], inner), { behind: [1, 2, 3, 4], before: [] });
  // In the corner the west strip is the nearest one, so it comes last.
  assert.deepEqual(order([-9000, -9000], inner), { behind: [2, 4], before: [3, 1] });
  assert.deepEqual(order([9000, 0], inner), { behind: [1, 3, 4], before: [2] });
});

test("mist lies near the edge of the land only, and never on a run or lift", () => {
  const line = Array.from({ length: 90 }, (_, k) => [-1000 + k * 10, -1500]);
  const { data, nx, ny } = veil(large, line);
  assert.deepEqual([nx, ny, data.length], [60, 80, 4800]);
  const at = (x: number, y: number) => data[Math.floor((y + 2000) / 50) * nx + Math.floor((x + 1500) / 50)];
  for (const [x, y] of line) for (const d of [-200, 0, 200]) assert.equal(at(x, y + d), 0);
  assert.equal(at(1400, 1900), 255);
  assert.equal(at(0, 500), 0, "the middle has none, also far from a line");
});

test("the front stands on its foot, with the sky free above, on a phone and on a desk", () => {
  const camera = new Camera(land, 40);
  const places: [number, number, number][] = [[-90, -150, 90], [90, 150, 5]];
  for (const [w, h, top] of [[390, 600, 210], [1440, 640, 210], [390, 420, 150]]) {
    const view: View = { yaw: 0.2, pitch: 0.7, far: 8, x: 0, y: 0 };
    const found = front(camera, view, places, w, h, { side: 12, top, bottom: 24 });
    assert.ok(found.pitch >= 0.34 && found.pitch <= 0.82);
    camera.look({ ...view, ...found }, w, h);
    const seen = places.map((p) => camera.project(...p));
    for (const [x, y] of seen) assert.ok(x >= 11 && x <= w - 11 && y >= top - 1 && y <= h - 23);
    assert.ok(Math.abs(Math.max(...seen.map((p) => p[1])) - (h - 24)) < 1);
  }
});

test("the first view keeps to the lifts, and turns when the mountain would be a strip", () => {
  // Ten times the land of the other tests, so that it is as large as a resort.
  const { heights } = about;
  const large = { ...about, half_x: about.half_x * 10, half_y: about.half_y * 10 };
  const big: Mountain = {
    ...land,
    about: { ...large, heights: { ...heights, cell: heights.cell * 10 } },
    heights: land.heights.map((h) => h * 10),
  };
  const camera = new Camera(big, 400);
  const room = { side: 6, top: 190, bottom: 6 };
  const view: View = { yaw: 0, pitch: 0.7, far: 8, x: 0, y: 0 };
  const at = (x: number, y: number) => [x, y, heightAt(big, x, y)] as [number, number, number];
  const slope = [at(900, -300), at(-900, -300), at(900, 300), at(-900, 300)];
  assert.equal(face(camera, view, slope, slope, 390, 630, room).turn, 0);
  const row = Array.from({ length: 31 }, (_, k) => at(0, -1500 + k * 100));
  const turned = face(camera, view, row, row, 390, 630, room);
  assert.ok(Math.abs(turned.turn) >= 30, "turn " + turned.turn);
  assert.ok(turned.view.far < front(camera, view, row, 390, 630, room).far);
});
