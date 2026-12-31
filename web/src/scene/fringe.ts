// The land has an end, because we have the heights of a piece only. It fades into a
// bank of mist there: the outer strips are drawn half seen through, over what is behind.
// No run and no lift stands in a strip.

import type { About } from "./pack.ts";

/** Meters from the edge to the land that is fully clear. mountains.py leaves 420 m
 * of land around the runs and lifts. */
const REACH = 400;

/** Meters from the edge of the land to the end of the mist around it. */
export const MIST = 1500;

/** The middle, and then the strips in the west, east, south and north. */
export const MIDDLE = 0;
const [WEST, EAST, SOUTH, NORTH] = [1, 2, 3, 4];
export const PARTS = [MIDDLE, WEST, EAST, SOUTH, NORTH];

export interface Part {
  from: number;
  count: number;
}
/** Where the middle ends, in meters on the plane, and how wide the fade is. */
export interface Inner {
  west: number;
  east: number;
  south: number;
  north: number;
  fade: number;
}

/** How many cells of the grid a strip is wide. Small land keeps half of itself. */
function wide(about: About, step: number, row: number, rows: number): number {
  const cells = Math.floor(REACH / (about.heights.cell * step));
  return Math.max(0, Math.min(cells, Math.floor((Math.min(row, rows) - 1) / 4)));
}

/** The triangles of the grid, part by part, so that each part can be drawn alone. */
export function cells(about: About, step: number): { index: Uint32Array; parts: Part[]; row: number; inner: Inner } {
  const { nx, ny, cell } = about.heights;
  const row = Math.ceil((nx - 1) / step) + 1;
  const rows = Math.ceil((ny - 1) / step) + 1;
  const k = wide(about, step, row, rows);
  const [right, top] = [row - 1 - k, rows - 1 - k];
  const ranges = [
    [k, right, k, top],
    [0, k, 0, rows - 1],
    [right, row - 1, 0, rows - 1],
    [k, right, 0, k],
    [k, right, top, rows - 1],
  ];
  const index = new Uint32Array((row - 1) * (rows - 1) * 6);
  let at = 0;
  const parts = ranges.map(([i0, i1, j0, j1]) => {
    const from = at;
    for (let j = j0; j < j1; j++)
      for (let i = i0; i < i1; i++) {
        const o = j * row + i;
        index.set([o, o + 1, o + row + 1, o, o + row + 1, o + row], at);
        at += 6;
      }
    return { from, count: at - from };
  });
  const { half_x, half_y } = about;
  const inner = {
    west: k * step * cell - half_x,
    east: right * step * cell - half_x,
    south: k * step * cell - half_y,
    north: top * step * cell - half_y,
  };
  // The last cell of a row can be a smaller one.
  const fade = Math.min(inner.west + half_x, half_x - inner.east, inner.south + half_y, half_y - inner.north);
  return { index, parts, row, inner: { ...inner, fade } };
}

function partOf(x: number, y: number, inner: Inner): number {
  if (x < inner.west) return WEST;
  if (x > inner.east) return EAST;
  if (y < inner.south) return SOUTH;
  return y > inner.north ? NORTH : MIDDLE;
}

/** The trees, part by part. Inside a part they keep their order, which is random. */
export function sortTrees(trees: Float32Array, inner: Inner): Float32Array[] {
  const lists: number[][] = PARTS.map(() => []);
  for (let i = 0; i < trees.length; i += 4)
    lists[partOf(trees[i], trees[i + 1], inner)].push(i);
  return lists.map((list) => {
    const out = new Float32Array(list.length * 4);
    list.forEach((from, k) => out.set(trees.subarray(from, from + 4), k * 4));
    return out;
  });
}

/**
 * The strips behind the middle, and those between it and the eye, each from the back
 * to the front. A ray crosses the border of a strip one time only. So a strip is in
 * front of all the middle when the eye is on its side of the border, else behind it.
 * The corners belong to the west and the east.
 */
export function order([x, y]: [number, number], inner: Inner): { behind: number[]; before: number[] } {
  const near = new Set<number>();
  if (x < inner.west) near.add(WEST);
  if (x > inner.east) near.add(EAST);
  if (y < inner.south) near.add(SOUTH);
  if (y > inner.north) near.add(NORTH);
  return {
    behind: [WEST, EAST, SOUTH, NORTH].filter((p) => !near.has(p)),
    before: [SOUTH, NORTH, WEST, EAST].filter((p) => near.has(p)),
  };
}

const VEIL_CELL = 50;
const between = (v: number, low: number, high: number) => Math.min(1, Math.max(0, (v - low) / (high - low)));

/**
 * Where mist lies on the land, from 0 to 255 on a coarse grid. It is near the edge only,
 * and never within 250 m of a run or lift, so that the land ends in the shape of the resort.
 */
export function veil(about: About, points: Iterable<readonly number[]>): { data: Uint8Array; nx: number; ny: number } {
  const { half_x, half_y } = about;
  const nx = Math.round((2 * half_x) / VEIL_CELL);
  const ny = Math.round((2 * half_y) / VEIL_CELL);
  const far = new Float32Array(nx * ny).fill(1e6);
  for (const [x, y] of points) {
    const i = Math.min(nx - 1, Math.max(0, Math.floor((x + half_x) / VEIL_CELL)));
    const j = Math.min(ny - 1, Math.max(0, Math.floor((y + half_y) / VEIL_CELL)));
    far[j * nx + i] = 0;
  }
  // The way to the nearest line, in two walks over the grid.
  const walk = (i: number, j: number, d: number) => {
    const at = j * nx + i;
    const look = (di: number, dj: number, way: number) => {
      const [a, b] = [i + di, j + dj];
      if (a >= 0 && a < nx && b >= 0 && b < ny) far[at] = Math.min(far[at], far[b * nx + a] + way * VEIL_CELL);
    };
    look(-d, 0, 1);
    look(0, -d, 1);
    look(-d, -d, Math.SQRT2);
    look(d, -d, Math.SQRT2);
  };
  for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) walk(i, j, 1);
  for (let j = ny - 1; j >= 0; j--) for (let i = nx - 1; i >= 0; i--) walk(i, j, -1);
  const data = new Uint8Array(nx * ny);
  for (let j = 0; j < ny; j++)
    for (let i = 0; i < nx; i++) {
      const edge = (Math.min(i, nx - 1 - i, j, ny - 1 - j) + 0.5) * VEIL_CELL;
      data[j * nx + i] = Math.round(255 * between(far[j * nx + i], 350, 750) * (1 - between(edge, 450, 1100)));
    }
  return { data, nx, ny };
}
