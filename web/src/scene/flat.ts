// The map from above, for a browser with no WebGL 2. The same data, and north is up.
import { inside, liftPath, type Path, runPath } from "./land.ts";
import { LIFT_COLOR } from "./overlay.ts";
import { type Level, LEVELS, type Mountain } from "./pack.ts";
import { type Choice, LEVEL_COLORS, type MapScene, type Options } from "./scene.ts";
import { SUN } from "./shaders.ts";

export class FlatScene implements MapScene {
  private readonly canvas: HTMLCanvasElement;
  private readonly land: Mountain;
  private readonly options: Options;
  private readonly ground: HTMLCanvasElement;
  private readonly runs: Path[];
  private readonly lifts: Path[];
  private readonly size: ResizeObserver;
  private readonly stop = new AbortController();
  private shown: ReadonlySet<Level> = new Set(LEVELS);
  private choice: Choice | null = null;
  private near = 1;
  private readonly box: [number, number, number, number];
  private middle: [number, number] = [0, 0];

  constructor(canvas: HTMLCanvasElement, land: Mountain, options: Options) {
    this.canvas = canvas;
    this.land = land;
    this.options = options;
    this.runs = land.about.runs.map((r) => runPath(land, r));
    this.lifts = land.about.lifts.map((l) => liftPath(land, l));
    this.ground = this.paint();
    const all = (this.lifts.length ? this.lifts : this.runs).flatMap((p) => p.points);
    const [xs, ys] = [all.map((p) => p[0]), all.map((p) => p[1])];
    this.box = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    this.middle = this.center();
    this.size = new ResizeObserver(() => this.draw());
    this.size.observe(canvas);
    let from: [number, number] | null = null;
    let moved = 0;
    const signal = this.stop.signal;
    canvas.addEventListener("pointerdown", (e) => {
      from = [e.clientX, e.clientY];
      moved = 0;
      canvas.setPointerCapture(e.pointerId);
    }, { signal });
    canvas.addEventListener("pointermove", (e) => {
      if (!from) return;
      const [dx, dy] = [e.clientX - from[0], e.clientY - from[1]];
      moved += Math.abs(dx) + Math.abs(dy);
      from = [e.clientX, e.clientY];
      if (moved > 5) this.move(-dx / this.scale(), dy / this.scale());
    }, { signal });
    canvas.addEventListener("pointercancel", () => { from = null; }, { signal });
    canvas.addEventListener("pointerup", (e) => {
      from = null;
      const r = canvas.getBoundingClientRect();
      if (moved <= 6) options.onChoose(this.hit(e.clientX - r.left, e.clientY - r.top));
    }, { signal });
    canvas.dataset.detail = "flat";
    canvas.dataset.ready = String(Math.round(performance.now()));
  }

  private paint(): HTMLCanvasElement {
    const { nx, ny, cell } = this.land.about.heights;
    const trees = this.land.about.trees;
    const h = this.land.heights;
    const out = document.createElement("canvas");
    out.width = nx;
    out.height = ny;
    const g = out.getContext("2d");
    if (!g) throw new Error("no canvas");
    const picture = g.createImageData(nx, ny);
    for (let j = 0; j < ny; j++)
      for (let i = 0; i < nx; i++) {
        const dx = (h[j * nx + Math.min(nx - 1, i + 1)] - h[j * nx + Math.max(0, i - 1)]) / (2 * cell);
        const dy = (h[Math.min(ny - 1, j + 1) * nx + i] - h[Math.max(0, j - 1) * nx + i]) / (2 * cell);
        const light = Math.max(0, (-dx * SUN[0] - dy * SUN[2] + SUN[1]) / Math.hypot(1, dx, dy));
        const s = Math.min(1, 0.12 + light);
        let wood = 0;
        if (trees && this.land.trees) {
          const [a, b] = [Math.round((i * cell) / trees.cell), Math.round((j * cell) / trees.cell)];
          wood = this.land.trees[b * trees.nx + a] / 3;
        }
        const at = ((ny - 1 - j) * nx + i) * 4;
        const snow = [130 + 124 * s, 160 + 92 * s, 204 + 45 * s];
        const forest = [40 + 70 * s, 68 + 76 * s, 80 + 72 * s];
        for (let k = 0; k < 3; k++) picture.data[at + k] = snow[k] + (forest[k] - snow[k]) * wood * 0.8;
        picture.data[at + 3] = 255;
      }
    g.putImageData(picture, 0, 0);
    return out;
  }

  private scale(): number {
    const [west, east, south, north] = this.box;
    const { clientWidth: w, clientHeight: h } = this.canvas;
    // On the one screen the map has its box for itself, with no bars over it.
    const [side, bars] = this.options.front ? [24, 24] : [60, 190];
    return Math.min((w - side) / (east - west), (h - bars) / (north - south)) * this.near;
  }

  /** A bit to the south, because the bars at the bottom are taller. */
  private center(): [number, number] {
    const [west, east, south, north] = this.box;
    const down = this.options.front ? 0 : 0.03 * (north - south);
    return [(west + east) / 2, (south + north) / 2 - down];
  }

  private at(x: number, y: number): [number, number] {
    const s = this.scale();
    return [
      this.canvas.clientWidth / 2 + (x - this.middle[0]) * s,
      this.canvas.clientHeight / 2 - (y - this.middle[1]) * s,
    ];
  }

  private draw(): void {
    const { canvas, ground } = this;
    const [w, h] = [canvas.clientWidth, canvas.clientHeight];
    const dense = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = w * dense;
    canvas.height = h * dense;
    const g = canvas.getContext("2d");
    if (!g || !w) return;
    g.scale(dense, dense);
    g.imageSmoothingQuality = "high";
    const s = this.scale() * this.land.about.heights.cell;
    const [x, y] = this.at(-this.land.about.half_x, this.land.about.half_y);
    const [wide, tall] = [ground.width * s, ground.height * s];
    g.drawImage(ground, x, y, wide, tall);
    // Our land has an end. It fades into the sky there and is not cut off.
    const fade = 28;
    g.globalCompositeOperation = "destination-out";
    for (const [x0, y0, x1, y1] of [
      [x, y, x + fade, y],
      [x + wide, y, x + wide - fade, y],
      [x, y, x, y + fade],
      [x, y + tall, x, y + tall - fade],
    ]) {
      const edge = g.createLinearGradient(x0, y0, x1, y1);
      edge.addColorStop(0, "#000");
      edge.addColorStop(1, "transparent");
      g.fillStyle = edge;
      g.fillRect(x - 1, y - 1, wide + 2, tall + 2);
    }
    g.globalCompositeOperation = "source-over";
    g.lineJoin = g.lineCap = "round";
    const line = (path: Path, color: string, wide: number) => {
      g.beginPath();
      path.points.forEach(([px, py], i) => (i ? g.lineTo(...this.at(px, py)) : g.moveTo(...this.at(px, py))));
      for (const [style, width] of [["#fff", wide + 2], [color, wide]] as const) {
        g.strokeStyle = style;
        g.lineWidth = width;
        g.stroke();
      }
    };
    this.runs.forEach((path, i) => {
      const { level } = this.land.about.runs[i];
      const on = this.choice?.kind === "run" && this.choice.index === i;
      if (this.shown.has(level)) line(path, LEVEL_COLORS[level], (level === "expert" ? 1.4 : 2.2) + (on ? 2.4 : 0));
    });
    this.lifts.forEach((path, i) => {
      line(path, LIFT_COLOR, this.choice?.kind === "lift" && this.choice.index === i ? 4 : 1.8);
    });
  }

  private hit(x: number, y: number): Choice | null {
    let best: { choice: Choice; far: number } | null = null;
    const near = (paths: Path[], kind: Choice["kind"]) =>
      paths.forEach((path, index) => {
        if (kind === "run" && !this.shown.has(this.land.about.runs[index].level)) return;
        for (const [px, py] of path.points) {
          const [sx, sy] = this.at(px, py);
          const far = Math.hypot(sx - x, sy - y);
          if (far < (best?.far ?? 24)) best = { choice: { kind, index }, far };
        }
      });
    near(this.runs, "run");
    near(this.lifts, "lift");
    if (best) return (best as { choice: Choice }).choice;
    const s = this.scale();
    const px = (x - this.canvas.clientWidth / 2) / s + this.middle[0];
    const py = (this.canvas.clientHeight / 2 - y) / s + this.middle[1];
    const area = this.land.about.runs.findIndex(
      (r) => r.area && this.shown.has(r.level) && inside(r.points, px, py),
    );
    return area >= 0 ? { kind: "run", index: area } : null;
  }

  private move(dx: number, dy: number): void {
    const { half_x, half_y } = this.land.about;
    this.middle = [
      Math.max(-half_x, Math.min(half_x, this.middle[0] + dx)),
      Math.max(-half_y, Math.min(half_y, this.middle[1] + dy)),
    ];
    this.draw();
  }
  choose(choice: Choice | null): void {
    this.choice = choice;
    if (choice) {
      const path = (choice.kind === "run" ? this.runs : this.lifts)[choice.index].points;
      const [x, y] = path[path.length >> 1];
      this.middle = [x, y];
    }
    this.draw();
  }
  show(levels: ReadonlySet<Level>): void {
    this.shown = levels;
    this.draw();
  }
  zoom(factor: number): void {
    this.near = Math.max(1, Math.min(8, this.near / factor));
    this.options.onView({ yaw: -Math.PI / 2, home: this.near === 1 });
    this.draw();
  }
  turn(yaw: number, pitch: number): void {
    this.move(yaw * 1000, pitch * 1000);
  }
  home(): void {
    this.near = 1;
    this.middle = this.center();
    this.options.onView({ yaw: -Math.PI / 2, home: true });
    this.draw();
  }
  destroy(): void {
    this.stop.abort();
    this.size.disconnect();
  }
}
