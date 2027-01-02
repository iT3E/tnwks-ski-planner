// What lies on top of the mountain: the chairs that move, and the names.
import type { Camera } from "./camera.ts";
import type { Path } from "./land.ts";
import { heightAt, type Lift, type Mountain } from "./pack.ts";

export const LIFT_COLOR = "#d2231f";
const INK = "#10202f";
const FONT = '650 12px "Hanken Grotesk Variable", system-ui, sans-serif';
const ROW = 20;
const MARK = -2; // in the place of the number of a lift

interface Spot {
  x: number;
  y: number;
  seen: boolean;
}
interface Label {
  x: number;
  y: number;
  width: number;
  text: string;
  lift: number;
}

export const shortName = (name: string) =>
  name.replace(/ Express$/, "").replace(/^Mt\. Rainier /, "");

export class Overlay {
  private readonly canvas: HTMLCanvasElement;
  /** The canvas on top gets the fingers. */
  get element(): HTMLCanvasElement {
    return this.canvas;
  }
  private readonly land: Mountain;
  private readonly lifts: { lift: Lift; path: Path; spots: Spot[]; long: number }[];
  private readonly order: number[];
  private labels: Label[] = [];
  private scale = 1;
  private extra: { spot: Spot; text: string } | null = null;
  /** Places with a dot and a word, as x, y and height. */
  marks: { at: [number, number, number]; text: string }[] = [];
  private dots: { spot: Spot; text: string }[] = [];
  /** Names of lines, without a dot. They come last, so they give way to all others. */
  names: { at: [number, number, number]; text: string }[] = [];
  private others: { spot: Spot; text: string }[] = [];
  /** Only the chosen lift or run has its name. */
  isQuiet = false;

  constructor(canvas: HTMLCanvasElement, land: Mountain, paths: Path[]) {
    this.canvas = canvas;
    this.land = land;
    this.lifts = land.about.lifts.map((lift, i) => {
      const p = paths[i].points;
      const [a, b] = [p[0], p[p.length - 1]];
      return { lift, path: paths[i], spots: [], long: Math.hypot(b[0] - a[0], b[1] - a[1]) };
    });
    // The long lifts get their names first.
    this.order = this.lifts.map((_, i) => i).sort((a, b) => this.lifts[b].long - this.lifts[a].long);
  }

  /** Find each place again after a movement of the camera. */
  aim(camera: Camera, chosen: { lift: number; name: string; at: [number, number] } | null): void {
    for (const one of this.lifts)
      one.spots = one.path.points.map(([x, y, h]) => {
        const [px, py] = camera.project(x, y, h);
        return { x: px, y: py, seen: camera.sees(x, y, h) };
      });
    this.extra = null;
    if (chosen && chosen.lift < 0 && chosen.name) {
      const h = heightAt(this.land, ...chosen.at) + 4;
      const [x, y] = camera.project(...chosen.at, h);
      this.extra = { spot: { x, y, seen: true }, text: chosen.name };
    }
    const place = ({ at, text }: { at: [number, number, number]; text: string }) => {
      const [x, y] = camera.project(...at);
      return { spot: { x, y, seen: camera.sees(...at) }, text };
    };
    this.dots = this.marks.map(place);
    this.others = this.names.map(place);
    this.scale = camera.size;
    this.name(camera, chosen?.lift ?? -1);
  }

  private name(camera: Camera, chosen: number): void {
    const g = this.canvas.getContext("2d");
    if (!g) return;
    g.font = FONT;
    this.labels = [];
    const put = (spot: Spot, text: string, lift: number) => {
      const width = g.measureText(text).width + 14;
      const places = [
        [spot.x - width / 2, spot.y - ROW - 6],
        [spot.x + 9, spot.y - ROW / 2],
        [spot.x - width - 9, spot.y - ROW / 2],
        [spot.x - width / 2, spot.y + 8],
      ];
      for (const [px, py] of places) {
        const x = Math.max(6, Math.min(camera.width - width - 6, px));
        const y = py;
        if (y < this.top || y + ROW > camera.height - this.bottom) continue;
        const { wide, high } = this.corner;
        if (x + width > camera.width - wide && y + ROW > camera.height - high) continue;
        const free = this.labels.every(
          (l) => x > l.x + l.width + 3 || x + width + 3 < l.x || y > l.y + ROW + 2 || y + ROW + 2 < l.y,
        );
        if (!free) continue;
        this.labels.push({ x, y, width, text, lift });
        return;
      }
    };
    for (const { spot, text } of this.dots) if (spot.seen) put(spot, text, MARK);
    if (this.extra) put(this.extra.spot, this.extra.text, -1);
    for (const { spot, text } of this.others) if (spot.seen && text) put(spot, text, MARK);
    const first = chosen >= 0 ? [chosen] : [];
    const rest = this.isQuiet ? [] : this.order.filter((k) => k !== chosen);
    for (const i of [...first, ...rest]) {
      const { lift, spots } = this.lifts[i];
      const top = this.lifts[i].path.points[0][2] > this.lifts[i].path.points.at(-1)![2] ? spots[0] : spots.at(-1)!;
      if (!lift.name || (!top.seen && i !== chosen)) continue;
      const wide = Math.hypot(spots[0].x - spots.at(-1)!.x, spots[0].y - spots.at(-1)!.y);
      const full = this.labels.length >= camera.width / 72;
      if (i !== chosen && (full || wide < 46)) continue;
      if (top.x < 0 || top.x > camera.width) continue;
      put(top, shortName(lift.name), i);
    }
  }

  /** Room for the bars that lie over the picture, in CSS pixels. */
  top = 82;
  bottom = 84;
  /** The hint stands on the legend, and the zoom buttons in the right corner. */
  hint = 128;
  corner = { wide: 62, high: 174 };

  draw(time: number, chosen: number, pixels: number, faded: boolean): void {
    const { canvas } = this;
    const [w, h] = [canvas.clientWidth, canvas.clientHeight];
    const [a, b] = [Math.round(w * pixels), Math.round(h * pixels)];
    if (canvas.width !== a || canvas.height !== b) {
      canvas.width = a;
      canvas.height = b;
    }
    const g = canvas.getContext("2d");
    if (!g) return;
    g.setTransform(pixels, 0, 0, pixels, 0, 0);
    g.clearRect(0, 0, w, h);
    const z = this.scale;
    this.lifts.forEach(({ spots, long }, i) => {
      if (!spots.length) return;
      const wide = Math.hypot(spots[0].x - spots.at(-1)!.x, spots[0].y - spots.at(-1)!.y);
      const n = Math.max(2, Math.round(Math.min(long / 130, wide / 20)));
      g.globalAlpha = faded && i !== chosen ? 0.45 : 1;
      for (let k = 0; k < n; k++) {
        const at = ((k / n + (time * 0.0026) / long) % 1) * (spots.length - 1);
        const j = Math.floor(at);
        const [p, q] = [spots[j], spots[Math.min(j + 1, spots.length - 1)]];
        if (!p.seen || !q.seen) continue;
        const x = p.x + (q.x - p.x) * (at - j);
        const y = p.y + (q.y - p.y) * (at - j);
        g.fillStyle = "#ffffff";
        g.fillRect(x - 2.4 * z, y - 1.2 * z, 4.8 * z, 5.8 * z);
        g.fillStyle = LIFT_COLOR;
        g.fillRect(x - 1.6 * z, y - 0.4 * z, 3.2 * z, 4.2 * z);
      }
    });
    g.globalAlpha = 1;
    for (const { spot } of this.dots) {
      if (!spot.seen) continue;
      g.beginPath();
      g.arc(spot.x, spot.y, 5, 0, Math.PI * 2);
      g.fillStyle = INK;
      g.fill();
      g.lineWidth = 2;
      g.strokeStyle = "#ffffff";
      g.stroke();
    }
    g.font = FONT;
    for (const l of this.labels) {
      const on = l.lift === -1 || l.lift === chosen;
      g.fillStyle = on ? LIFT_COLOR : INK;
      if (l.lift === -1) g.fillStyle = "#2456e6";
      g.beginPath();
      g.roundRect(l.x, l.y, l.width, ROW, ROW / 2);
      g.fill();
      g.fillStyle = "#ffffff";
      g.fillText(l.text, l.x + 7, l.y + 14);
    }
  }

  /** The lift under a finger: by its name or by its line. */
  hit(x: number, y: number, reach: number): { lift: number; far: number } | null {
    for (const l of this.labels)
      if (l.lift >= 0 && x >= l.x - 4 && x <= l.x + l.width + 4 && y >= l.y - 8 && y <= l.y + ROW + 8)
        return { lift: l.lift, far: 0 };
    let best: { lift: number; far: number } | null = null;
    this.lifts.forEach(({ spots }, i) => {
      for (const s of spots) {
        const far = Math.hypot(s.x - x, s.y - y);
        if (s.seen && far < (best?.far ?? reach)) best = { lift: i, far };
      }
    });
    return best;
  }
}
