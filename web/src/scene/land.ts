// The shapes that the scene needs, from the data of the resort. No drawing here.
import { heightAt, LEVELS, type Lift, type Mountain, type Route, type Run } from "./pack.ts";

/** A steady "random" number from 0 to 1 for a place. */
export function hash(x: number, y: number): number {
  const s = Math.sin(x * 127.1 + y * 311.7) * 43758.5453;
  return s - Math.floor(s);
}

/** The line with a point at least each "gap" meters, as [x, y] pairs. */
export function dense(points: number[], gap: number): [number, number][] {
  const out: [number, number][] = [];
  for (let i = 2; i < points.length; i += 2) {
    const [ax, ay, bx, by] = [points[i - 2], points[i - 1], points[i], points[i + 1]];
    const n = Math.max(1, Math.ceil(Math.hypot(bx - ax, by - ay) / gap));
    for (let k = 0; k < n; k++) out.push([ax + ((bx - ax) * k) / n, ay + ((by - ay) * k) / n]);
  }
  out.push([points[points.length - 2], points[points.length - 1]]);
  return out;
}

/** Cut the corners two times, so that a line of the map looks like a turn. */
export function round(points: number[]): number[] {
  let p = points;
  for (let z = 0; z < 2; z++) {
    const r = [p[0], p[1]];
    for (let i = 2; i < p.length; i += 2) {
      const [ax, ay, bx, by] = [p[i - 2], p[i - 1], p[i], p[i + 1]];
      r.push(ax * 0.75 + bx * 0.25, ay * 0.75 + by * 0.25);
      r.push(ax * 0.25 + bx * 0.75, ay * 0.25 + by * 0.75);
    }
    r.push(p[p.length - 2], p[p.length - 1]);
    p = r;
  }
  return p;
}

export interface Path {
  /** x, y and height for each point. */
  points: [number, number, number][];
  low: number;
  high: number;
}

export const runPath = (m: Mountain, run: Run) => onGround(m, run.area ? run.points : round(run.points));
export const routePath = (m: Mountain, route: Route) => onGround(m, round(route.points));
/** The way down. With no known one it has no points. */
export const downPath = (m: Mountain, route: Route): Path =>
  route.down?.length ? onGround(m, round(route.down)) : { points: [], low: 0, high: 0 };
function onGround(m: Mountain, line: number[]): Path {
  const flat = dense(line, 16);
  const points = flat.map(([x, y]): [number, number, number] => [x, y, heightAt(m, x, y) + 2]);
  const h = points.map((p) => p[2] - 2);
  return { points, low: Math.min(...h), high: Math.max(...h) };
}

const CABLE = 12; // meters above the ground
export function liftPath(m: Mountain, lift: Lift): Path {
  let line = dense(lift.points, 45);
  const [first, last] = [line[0], line[line.length - 1]];
  // The chairs go up, also when the map has the line from the top.
  if (heightAt(m, ...first) > heightAt(m, ...last)) line = line.reverse();
  const ground = line.map(([x, y]) => heightAt(m, x, y));
  // A cable hangs over a dip and does not follow it.
  const at = (i: number, r: number, pick: (v: number[]) => number, from: number[]) =>
    pick(from.slice(Math.max(0, i - r), i + r + 1));
  const top = ground.map((_, i) => at(i, 2, (v) => Math.max(...v), ground));
  const even = top.map((_, i) => at(i, 3, (v) => v.reduce((a, b) => a + b, 0) / v.length, top));
  const points = line.map(([x, y], i): [number, number, number] => {
    const end = Math.min(1, Math.min(i, line.length - 1 - i) / 3);
    const h = Math.max(ground[i], even[i] * end + ground[i] * (1 - end));
    return [x, y, h + CABLE];
  });
  const [a, b] = [ground[0], ground[ground.length - 1]];
  return { points, low: Math.min(a, b), high: Math.max(a, b) };
}

/** 1 near a run, a lift or a route and 0 far from it, for each cell of the trees. */
export function corridors(m: Mountain, cell: number, nx: number, ny: number): Uint8Array {
  const out = new Uint8Array(nx * ny);
  const stamp = (points: number[], wide: number) => {
    const reach = Math.ceil(wide / cell);
    for (const [x, y] of dense(points, cell)) {
      const a = Math.round((x + m.about.half_x) / cell);
      const b = Math.round((y + m.about.half_y) / cell);
      for (let j = Math.max(0, b - reach); j <= Math.min(ny - 1, b + reach); j++)
        for (let i = Math.max(0, a - reach); i <= Math.min(nx - 1, a + reach); i++) {
          const d = Math.hypot(i - a, j - b) * cell;
          const v = Math.round(255 * Math.min(1, Math.max(0, (wide - d) / (wide * 0.6))));
          if (v > out[j * nx + i]) out[j * nx + i] = v;
        }
    }
  };
  for (const run of m.about.runs) if (!run.area) stamp(run.points, run.level === "expert" ? 8 : 14);
  for (const lift of m.about.lifts) stamp(lift.points, 9);
  for (const route of m.about.routes ?? []) {
    stamp(route.points, 12);
    if (route.down?.length) stamp(route.down, 12);
  }
  return out;
}

/** The areas of the map (open bowls): one channel for each level. */
export function areas(m: Mountain, cell: number, nx: number, ny: number): Uint8Array {
  const out = new Uint8Array(nx * ny * 4);
  for (const run of m.about.runs) {
    if (!run.area) continue;
    const channel = LEVELS.indexOf(run.level);
    const p = run.points;
    for (let j = 0; j < ny; j++) {
      const y = j * cell - m.about.half_y;
      const cuts: number[] = [];
      for (let i = 2; i < p.length; i += 2) {
        const [ax, ay, bx, by] = [p[i - 2], p[i - 1], p[i], p[i + 1]];
        if (ay > y !== by > y) cuts.push(ax + ((y - ay) / (by - ay)) * (bx - ax));
      }
      cuts.sort((a, b) => a - b);
      for (let k = 0; k + 1 < cuts.length; k += 2) {
        const from = Math.max(0, Math.ceil((cuts[k] + m.about.half_x) / cell));
        const to = Math.min(nx - 1, Math.floor((cuts[k + 1] + m.about.half_x) / cell));
        for (let i = from; i <= to; i++) out[(j * nx + i) * 4 + channel] = 255;
      }
    }
  }
  return out;
}

export function inside(p: number[], x: number, y: number): boolean {
  let odd = false;
  for (let i = 2; i < p.length; i += 2) {
    const [ax, ay, bx, by] = [p[i - 2], p[i - 1], p[i], p[i + 1]];
    if (ay > y !== by > y && x < ax + ((y - ay) / (by - ay)) * (bx - ax)) odd = !odd;
  }
  return odd;
}

const SHARE = [0, 0.3, 0.68, 1];
/** The forest of Crystal Mountain in square meters, the one tried on a phone. */
const MOST_FOREST = 14_300_000;

/** How much wider the trees stand, so that a larger forest has no more of them. */
export function spread(m: Mountain): number {
  if (!m.trees || !m.about.trees) return 1;
  let sum = 0;
  for (const step of m.trees) sum += SHARE[step];
  return Math.max(1, Math.sqrt((sum * m.about.trees.cell ** 2) / MOST_FOREST));
}

/**
 * The trees, as x, y, size and a random number for each. They stand where the
 * photo shows trees, and the exact place inside a cell is drawn. The order is
 * random, so the first part of the list is a thinner forest of the same shape.
 */
export function plant(m: Mountain, corridor: Uint8Array | null, gap: number): Float32Array {
  const cover = m.trees;
  const about = m.about.trees;
  if (!cover || !about) return new Float32Array(0);
  const spots: number[] = [];
  const { half_x, half_y } = m.about;
  for (let y = -half_y + gap; y < half_y - gap; y += gap) {
    for (let x = -half_x + gap; x < half_x - gap; x += gap) {
      const jx = x + (hash(x, y) - 0.5) * gap * 0.95;
      const jy = y + (hash(y, x + 9) - 0.5) * gap * 0.95;
      const i = Math.round((jx + half_x) / about.cell);
      const j = Math.round((jy + half_y) / about.cell);
      const at = j * about.nx + i;
      if (hash(jx + 3, jy + 7) >= SHARE[cover[at]]) continue;
      if (corridor && corridor[at] > 120) continue;
      // A tree at the edge of the forest, or alone, is smaller.
      const size = (0.74 + 0.5 * hash(jy, jx)) * (0.72 + 0.28 * SHARE[cover[at]]);
      spots.push(jx, jy, size, hash(jx, jy + 5));
    }
  }
  const n = spots.length / 4;
  const order = Array.from({ length: n }, (_, i) => i).sort(
    (a, b) => hash(a, 1.7) - hash(b, 1.7),
  );
  const out = new Float32Array(n * 4);
  order.forEach((from, to) => {
    for (let k = 0; k < 4; k++) out[to * 4 + k] = spots[from * 4 + k];
  });
  return out;
}
