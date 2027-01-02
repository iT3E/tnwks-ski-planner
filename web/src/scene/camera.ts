import { heightAt, type Mountain } from "./pack.ts";

/** Heights are drawn a little taller than they are. The page says so. */
export const TALLER = 1.4;
/** Half of the view angle, from left to right. */
const HALF_ANGLE = 0.262;
const K = 1 / Math.tan(HALF_ANGLE);
/** From low to high: the first one that fills the room wins. */
const FRONT = [0.34, 0.4, 0.46, 0.52, 0.58, 0.64, 0.7, 0.76, 0.82];
/** The turns from the direction of the lifts, in degrees, that the first view may take. */
const TURNS = [-15, 15, -30, 30, -45, 45, -60, 60];
/** The part of the runs that may be past the left or the right edge. */
const RUNS_PAST = 0.03;

export interface View {
  /** 0 looks to the west, and it grows against the clock. */
  yaw: number;
  pitch: number;
  /** Kilometers from the eye to the target. */
  far: number;
  /** The target, in meters on the plane of the resort. */
  x: number;
  y: number;
}

type Vec3 = [number, number, number];
const dot = (a: Vec3, b: Vec3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

export class Camera {
  private eye: Vec3 = [0, 0, 0];
  private ahead: Vec3 = [0, 0, 0];
  private right: Vec3 = [0, 0, 0];
  private up: Vec3 = [0, 0, 0];
  private ky = 1;
  private near = 0.1;
  private back = 20;
  private far = 8;
  /** Moves the picture down, below the bar with the days. */
  shift = -0.06;
  width = 1;
  height = 1;

  private readonly land: Mountain;
  /** The height, in meters above the lowest cell, that is 0 in the scene. */
  readonly middle: number;

  constructor(land: Mountain, middle: number) {
    this.land = land;
    this.middle = middle;
  }

  /** The point of the land under the eye, in meters on the plane of the resort. */
  get over(): [number, number] {
    return [this.eye[0] * 1000, -this.eye[2] * 1000];
  }

  /** Nothing nearer than this is drawn, in kilometers. */
  get closest(): number {
    return this.near;
  }

  /** A place in the scene, in kilometers. */
  place(x: number, y: number, h: number): Vec3 {
    return [x / 1000, ((h - this.middle) * TALLER) / 1000, -y / 1000];
  }

  look(view: View, width: number, height: number): void {
    this.width = width;
    this.height = height;
    const target = this.place(view.x, view.y, heightAt(this.land, view.x, view.y));
    const flat = Math.cos(view.pitch) * view.far;
    this.eye = [
      target[0] + flat * Math.cos(view.yaw),
      target[1] + Math.sin(view.pitch) * view.far,
      target[2] - flat * Math.sin(view.yaw),
    ];
    const a: Vec3 = [
      (target[0] - this.eye[0]) / view.far,
      (target[1] - this.eye[1]) / view.far,
      (target[2] - this.eye[2]) / view.far,
    ];
    const l = Math.hypot(a[0], a[2]);
    const r: Vec3 = [-a[2] / l, 0, a[0] / l];
    this.ahead = a;
    this.right = r;
    this.up = [r[1] * a[2] - r[2] * a[1], r[2] * a[0] - r[0] * a[2], r[0] * a[1] - r[1] * a[0]];
    this.ky = (K * width) / height;
    this.far = view.far;
    this.near = Math.max(0.05, view.far * 0.12);
    this.back = view.far + 14;
  }

  /** The size of lines and chairs: 1 on a desk, and less where a pixel is more land. */
  get size(): number {
    const meters = (this.far * 1000 * 2) / (K * this.width);
    return Math.min(1.25, Math.max(0.6, (6.5 / meters) ** 0.75));
  }

  /** How the depth of a place grows with its distance. */
  get deep(): number {
    return (this.back + this.near) / (this.back - this.near);
  }

  /** The matrix for WebGL, column by column. */
  matrix(): Float32Array {
    const { eye, ahead: f, right: r, up: u, near: n, back: b } = this;
    const a = (b + n) / (b - n);
    const q = (-2 * b * n) / (b - n);
    const m = new Float32Array(16);
    for (let i = 0; i < 3; i++) {
      m[i * 4] = r[i] * K;
      m[i * 4 + 1] = u[i] * this.ky + f[i] * this.shift;
      m[i * 4 + 2] = f[i] * a;
      m[i * 4 + 3] = f[i];
    }
    const depth = -dot(f, eye);
    m[12] = -dot(r, eye) * K;
    m[13] = -dot(u, eye) * this.ky + depth * this.shift;
    m[14] = depth * a + q;
    m[15] = depth;
    return m;
  }

  /** Where a place is on the screen, in CSS pixels, and how far it is. */
  project(x: number, y: number, h: number): [number, number, number] {
    const p = this.place(x, y, h);
    const v: Vec3 = [p[0] - this.eye[0], p[1] - this.eye[1], p[2] - this.eye[2]];
    const z = Math.max(1e-6, dot(v, this.ahead));
    const px = (dot(v, this.right) * K) / z;
    const py = (dot(v, this.up) * this.ky) / z + this.shift;
    return [(px * 0.5 + 0.5) * this.width, (0.5 - py * 0.5) * this.height, z];
  }

  /** The land under a point of the screen, or null for the sky. */
  ground(px: number, py: number): [number, number] | null {
    const a = ((px / this.width) * 2 - 1) / K;
    const b = (1 - (py / this.height) * 2 - this.shift) / this.ky;
    const way = this.ahead.map((v, i) => v + this.right[i] * a + this.up[i] * b);
    const { half_x, half_y } = this.land.about;
    for (let t = this.near; t < this.back; t += 0.02) {
      const x = (this.eye[0] + way[0] * t) * 1000;
      const y = -(this.eye[2] + way[2] * t) * 1000;
      if (Math.abs(x) > half_x || Math.abs(y) > half_y) continue;
      const h = ((this.eye[1] + way[1] * t) * 1000) / TALLER + this.middle;
      if (h <= heightAt(this.land, x, y)) return [x, y];
    }
    return null;
  }

  /** The top of the land between two columns of the picture, in CSS pixels. */
  skyline(left: number, right: number): number {
    const { half_x, half_y } = this.land.about;
    let top = this.height;
    for (let i = -40; i <= 40; i++)
      for (let j = -40; j <= 40; j++) {
        const [x, y] = [(i / 41) * half_x, (j / 41) * half_y];
        const [px, py, far] = this.project(x, y, heightAt(this.land, x, y));
        if (far > this.near && px >= left && px <= right) top = Math.min(top, py);
      }
    return top;
  }

  /** If no land is between the eye and a place. */
  sees(x: number, y: number, h: number): boolean {
    const dx = this.eye[0] * 1000 - x;
    const dy = -this.eye[2] * 1000 - y;
    const dh = (this.eye[1] * 1000) / TALLER + this.middle - h;
    const l = Math.hypot(dx, dy);
    const { half_x, half_y } = this.land.about;
    for (let k = 1; k < 22; k++) {
      const s = (k * k * 6 + k * 18) / l;
      if (s >= 1) return true;
      const ax = x + dx * s;
      const ay = y + dy * s;
      if (Math.abs(ax) > half_x || Math.abs(ay) > half_y) return true;
      if (heightAt(this.land, ax, ay) > h + dh * s + 3) return false;
    }
    return true;
  }
}

/** Up the lifts, on average: the eye stands at the base and looks up. */
export function startYaw(lifts: { points: number[] }[], up: (x: number, y: number) => number) {
  let x = 0;
  let y = 0;
  for (const { points: p } of lifts) {
    const [ax, ay, bx, by] = [p[0], p[1], p[p.length - 2], p[p.length - 1]];
    const sign = up(bx, by) >= up(ax, ay) ? 1 : -1;
    x += (bx - ax) * sign;
    y += (by - ay) * sign;
  }
  // The eye is on the other side of the target.
  return x || y ? Math.atan2(-y, -x) : -Math.PI / 2;
}

/** The distance from which all the given places are in the picture. */
export function fit(
  camera: Camera,
  view: View,
  places: [number, number, number][],
  width: number,
  height: number,
  room: { side: number; top: number; bottom: number },
): number {
  let low = 1;
  let high = 40;
  for (let k = 0; k < 24; k++) {
    const far = (low + high) / 2;
    camera.look({ ...view, far }, width, height);
    const inside = places.every(([x, y, h]) => {
      const [px, py] = camera.project(x, y, h);
      return (
        px >= room.side && px <= width - room.side && py >= room.top && py <= height - room.bottom
      );
    });
    if (inside) high = far;
    else low = far;
  }
  return high;
}

type Point = [number, number, number];
export interface Front {
  pitch: number;
  far: number;
  x: number;
  y: number;
}

/** A few of the points, or all when there are not many. */
function some(points: Point[], most: number): Point[] {
  const step = Math.max(1, Math.ceil(points.length / most));
  return points.filter((_, k) => k % step === 0);
}

/** The whole front, from as low as it still fills the room, with its foot on the lower edge. So
 * the sky stays free above. It sets the shift of the camera. Of the runs, a few in a hundred
 * points may be past a side, or one long road would make the mountain small. */
export function front(
  camera: Camera,
  view: View,
  places: Point[],
  width: number,
  height: number,
  room: { side: number; top: number; bottom: number },
  runs: Point[] = [],
): Front {
  const free = height - room.top - room.bottom;
  let { x, y } = view;
  const look = (pitch: number, far: number) => {
    camera.shift = 0;
    camera.look({ yaw: view.yaw, pitch, far, x, y }, width, height);
    const all = places.map((p) => camera.project(...p));
    const more = runs.map((p) => camera.project(...p));
    const sides = more.map((p) => p[0]).sort((a, b) => a - b);
    const past = Math.floor(sides.length * RUNS_PAST);
    const inner = sides.length ? [sides[past], sides[sides.length - 1 - past]] : [];
    const xs = [...all.map((p) => p[0]), ...inner];
    const both = [...all, ...more];
    const ys = both.map((p) => p[1]);
    return {
      left: Math.min(...xs),
      right: Math.max(...xs),
      top: Math.min(...ys),
      bottom: Math.max(...ys),
      near: Math.min(...both.map((p) => p[2])),
    };
  };
  const nearest = (pitch: number) => {
    let low = 1;
    let high = 40;
    for (let k = 0; k < 16; k++) {
      const far = (low + high) / 2;
      const b = look(pitch, far);
      const isIn = b.near > 0.1 && b.left >= room.side && b.right <= width - room.side;
      if (isIn && b.bottom - b.top <= free) high = far;
      else low = far;
    }
    return high;
  };
  let best = { pitch: FRONT[0], far: 40 };
  for (const pitch of FRONT) {
    // The near side of the land looks wider, so the middle on the map is not the one here.
    const b = look(pitch, nearest(pitch));
    const aside = ((b.left + b.right - width) * nearest(pitch) * 1000) / (K * width);
    x -= Math.sin(view.yaw) * aside;
    y += Math.cos(view.yaw) * aside;
    best = { pitch, far: nearest(pitch) };
    const c = look(pitch, best.far);
    if (c.bottom - c.top >= free * 0.88) break;
  }
  const foot = look(best.pitch, best.far).bottom;
  camera.shift = ((foot - (height - room.bottom)) * 2) / height;
  camera.look({ yaw: view.yaw, ...best, x, y }, width, height);
  return { ...best, x, y };
}

/**
 * The side to begin with. The eye looks up the lifts. It turns only when that is clearly better:
 * when land hides runs, or when a wide row of hills would be a low strip in a high picture.
 */
export function face(
  camera: Camera,
  view: View,
  lifts: Point[],
  runs: Point[],
  width: number,
  height: number,
  room: { side: number; top: number; bottom: number },
): { view: View; turn: number; seen: number; fill: number } {
  const [lines, points] = [some(lifts, 90), some(runs, 220)];
  const all = [...lines, ...points];
  const measure = (turn: number, top: number) => {
    const yaw = view.yaw + (turn * Math.PI) / 180;
    const at = front(camera, { ...view, yaw }, lines, width, height, { ...room, top }, points);
    const on = all.map((p) => camera.project(...p));
    const isSeen = (p: Point, k: number) =>
      on[k][0] >= 0 && on[k][0] <= width && on[k][1] <= height && camera.sees(...p);
    const seen = all.filter(isSeen).length / Math.max(1, all.length);
    const fill = (height - room.bottom - Math.min(...on.map((p) => p[1]))) / (height - top - room.bottom);
    const worth = seen * Math.sqrt(Math.min(1, fill / 0.6) * Math.cos((turn * Math.PI) / 180));
    return { view: { yaw, ...at }, turn, seen, fill, worth };
  };
  let best = measure(0, room.top);
  for (const turn of TURNS) {
    const other = measure(turn, room.top);
    if (other.worth > best.worth * 1.04) best = other;
  }
  // Land behind the lifts can be higher than they are. It stays under the big number.
  let { top } = room;
  const skyline = (under: number, right: number) => {
    measure(best.turn, under);
    return camera.skyline(0, right);
  };
  for (let k = 0; k < 3; k++) {
    const over = room.top - skyline(top, width * (width > 700 ? 0.36 : 0.62));
    if (over < 8 || top > height * 0.55) break;
    top += over;
  }
  return measure(best.turn, top);
}
