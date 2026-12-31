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

/** The browser draws 3D with the processor, because it has no graphics chip. */
export function isSoftware(renderer: string): boolean {
  return /swiftshader|llvmpipe|software|basic render/i.test(renderer);
}

export function firstDetail(renderer: string, cores?: number, memory?: number): number {
  if (isSoftware(renderer)) return 2;
  if ((cores ?? 8) <= 4 || (memory ?? 8) <= 3) return 2;
  if ((cores ?? 8) < 8 || (memory ?? 8) <= 4) return 1;
  return 0;
}

const SLOW_MS = 34;
/** Under 10 pictures in a second nobody can turn a mountain. */
const STUCK_MS = 100;
const FRAMES = 18;
/** A very slow device does not need to draw all the frames to show it. */
const FEW = 5;
const ENOUGH_MS = 1500;

/** Less detail when the frames are slow, and the flat map when that is no help. */
export class Steps {
  private stuck = 0;

  next(detail: number, middle: number): "keep" | "lower" | "flat" {
    if (detail < DETAILS.length - 1) return middle > SLOW_MS ? "lower" : "keep";
    // One slow moment can be another app, so it takes two in a row.
    this.stuck = middle > STUCK_MS ? this.stuck + 1 : 0;
    return this.stuck > 1 ? "flat" : "keep";
  }
}

/** Gives the middle frame time of a movement, each time it has enough frames. */
export class Watch {
  private times: number[] = [];
  private last = 0;
  private gap = false;
  /** The middle frame time of the last movements, for the tests. */
  middle = 0;

  rest(): void {
    this.last = 0;
    this.gap = false;
  }

  frame(now: number): number | null {
    const took = now - this.last;
    const first = !this.last;
    this.last = now;
    if (first) return null;
    // One long gap is a hidden tab. More of them in a row are slow frames.
    const hidden = took > 1000 && !this.gap;
    this.gap = took > 1000;
    if (hidden) return null;
    this.times.push(took);
    const all = this.times.reduce((a, b) => a + b, 0);
    if (this.times.length < FRAMES && (this.times.length < FEW || all < ENOUGH_MS)) return null;
    this.middle = this.times.sort((a, b) => a - b)[this.times.length >> 1];
    this.times = [];
    return this.middle;
  }
}
