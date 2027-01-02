// The two files of a resort, made by ski_planner/web/mountains.py. The plane is
// flat: x is meters to the east, y is meters to the north, from the middle.

export const LEVELS = ["easy", "medium", "hard", "expert"] as const;
export type Level = (typeof LEVELS)[number];

export interface Shape {
  id: string;
  name?: string;
  points: number[];
}
export interface Run extends Shape {
  level: Level;
  area: boolean;
}
export interface Lift extends Shape {
  kind: string;
  seats?: number;
}

/** Where the ground of a spot comes from. The address can be missing, the title can not. */
export interface GroundSource {
  title: string;
  url?: string | null;
}

export interface About {
  schema: number;
  id: string;
  half_x: number;
  half_y: number;
  heights: { cell: number; nx: number; ny: number; low_m: number; step_m: number };
  trees: { cell: number; nx: number; ny: number; photo_year: string | null } | null;
  runs: Run[];
  lifts: Lift[];
  /** Ways up a spot. A resort has none. */
  routes?: Route[];
  /** The sources of the ground. A spot must have them, and a resort file has none. */
  ground_sources?: GroundSource[] | null;
  map_date: string;
  /** Lines that the map calls backcountry. The page does not show them. */
  left_out?: number;
}

export interface Mountain {
  about: About;
  /** Meters above the lowest cell, from the southwest corner, row by row. */
  heights: Float32Array;
  /** Tree cover of each cell from 0 to 3, or null when nobody measured it. */
  trees: Uint8Array | null;
  /** True when it came from the folder of a spot. */
  isSpot?: boolean;
}

export function decode(about: About, file: ArrayBuffer): Mountain {
  const { nx, ny, step_m } = about.heights;
  const size = nx * ny;
  const bytes = new Uint8Array(file);
  const treeCells = about.trees ? about.trees.nx * about.trees.ny : 0;
  if (about.schema !== 1 || bytes.length !== size * 2 + Math.ceil(treeCells / 4))
    throw new Error("the map file has another form");
  // Each height is the difference from what its three neighbors suggest. The
  // low bytes come first.
  const units = new Int32Array(size);
  for (let j = 0, at = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++, at++) {
      const zigzag = bytes[at] | (bytes[size + at] << 8);
      const rest = zigzag & 1 ? -((zigzag + 1) >> 1) : zigzag >> 1;
      const left = i ? units[at - 1] : 0;
      const under = j ? units[at - nx] : 0;
      const corner = i && j ? units[at - nx - 1] : 0;
      units[at] = rest + left + under - corner;
    }
  }
  const heights = new Float32Array(size);
  for (let i = 0; i < size; i++) heights[i] = units[i] * step_m;
  let trees: Uint8Array | null = null;
  if (about.trees) {
    trees = new Uint8Array(treeCells);
    for (let i = 0; i < treeCells; i++) trees[i] = (bytes[size * 2 + (i >> 2)] >> ((i & 3) * 2)) & 3;
  }
  return { about, heights, trees };
}

/** The height of a place, in meters above the lowest cell. */
export function heightAt(m: Mountain, x: number, y: number): number {
  const { cell, nx, ny } = m.about.heights;
  const u = Math.min(nx - 1.001, Math.max(0, (x + m.about.half_x) / cell));
  const v = Math.min(ny - 1.001, Math.max(0, (y + m.about.half_y) / cell));
  const a = Math.floor(u);
  const b = Math.floor(v);
  const s = u - a;
  const t = v - b;
  const o = b * nx + a;
  const h = m.heights;
  return (
    (h[o] * (1 - s) + h[o + 1] * s) * (1 - t) + (h[o + nx] * (1 - s) + h[o + nx + 1] * s) * t
  );
}

/** A route of a spot. "points" is the way up, from the start to the end. */
export interface Route extends Shape {
  /** The way down, from the end to the start. Null or left out: not known. */
  down?: number[] | null;
  /** False: the line comes from a source. Each other value says that we only drew it. */
  sketch?: boolean | null;
}
/** The sources of the ground of a spot. Null when there is none or one has no title: then nobody
 * can say where the ground comes from, and the page must not draw it. An address that is no text
 * counts as missing. */
export function groundSources(about: About): GroundSource[] | null {
  const found: unknown = about.ground_sources;
  if (!Array.isArray(found) || !found.length) return null;
  const hasTitle = (s: Partial<GroundSource> | null) => typeof s?.title === "string" && s.title.trim() !== "";
  if (!found.every(hasTitle)) return null;
  return found.map(({ title, url }) => ({ title, url: typeof url === "string" ? url : null }));
}

/** Only this may go to the view of the resorts. That view does not show the sources of the ground,
 * so it must not draw a spot, with or without a source. */
export const isResort = ({ isSpot, about }: Mountain) =>
  !isSpot && about.routes === undefined && about.ground_sources === undefined;

/** A line that nobody vouches for is a sketch, also when the file says nothing. */
export const isSketch = (route: Route) => route.sketch !== false;
export const routeLabel = (route: Route) => (route.name ?? "") + (isSketch(route) ? " (our sketch)" : "");
/** One color for each route. None of them is a color of the danger scale. */
export const ROUTE_COLORS = ["#2456e6", "#8a2fb8", "#007c8f", "#7a5230"];
/** The number of the first route among all shapes of the scene. */
export const ROUTE_NUMBER = 2000;

const RESORTS = "/mountains/";

/** Null: the folder has no map of it. */
export async function load(id: string, signal?: AbortSignal, from = RESORTS): Promise<Mountain | null> {
  const list = await fetch(from + "index.json", { signal });
  if (!list.ok) throw new Error("no list of the maps");
  if (!((await list.json()) as string[]).includes(id)) return null;
  const [about, file] = await Promise.all([
    fetch(from + id + ".json", { signal }),
    fetch(from + id + ".bin", { signal }),
  ]);
  if (!about.ok || !file.ok) throw new Error("no map file");
  const land = decode((await about.json()) as About, await file.arrayBuffer());
  return from === RESORTS ? land : { ...land, isSpot: true };
}
