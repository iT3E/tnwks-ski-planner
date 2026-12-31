// How much detail a device gets. It starts from what the browser tells, and goes
// down when the frames take too long while a person turns the mountain.

export interface Detail {
  name: "high" | "medium" | "low";
  /** Pixels of the screen for one CSS pixel, at most. */
  pixels: number;
  /** The long side of the baked ground. */
  ground: number;
  /** Meters between two trees of a full forest. */
  gap: number;
  /** Cells between two points of the land. */
  step: number;
}

export const DETAILS: Detail[] = [
  { name: "high", pixels: 2.5, ground: 3072, gap: 10.5, step: 1 },
  { name: "medium", pixels: 2, ground: 2048, gap: 14, step: 1 },
  { name: "low", pixels: 1.25, ground: 1024, gap: 20, step: 2 },
];

export function firstDetail(renderer: string, cores?: number, memory?: number): number {
  if (/swiftshader|llvmpipe|software|basic render/i.test(renderer)) return 2;
  if ((cores ?? 8) <= 4 || (memory ?? 8) <= 3) return 2;
  if ((cores ?? 8) < 8 || (memory ?? 8) <= 4) return 1;
  return 0;
}

const SLOW_MS = 34;
const FRAMES = 18;

/** Tells when the frames of a movement are too slow, one time for each step. */
export class Watch {
  private times: number[] = [];
  private last = 0;
  /** The middle frame time of the last movements, for the tests. */
  middle = 0;

  rest(): void {
    this.last = 0;
  }

  frame(now: number): boolean {
    const took = now - this.last;
    const first = !this.last;
    this.last = now;
    // A long gap is a hidden tab and not a slow frame.
    if (first || took > 1000) return false;
    this.times.push(took);
    if (this.times.length < FRAMES) return false;
    this.middle = this.times.sort((a, b) => a - b)[FRAMES >> 1];
    this.times = [];
    return this.middle > SLOW_MS;
  }
}
