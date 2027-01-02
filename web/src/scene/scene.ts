// The mountain of a resort in WebGL 2. It draws only when something moved, and
// the chairs and the names lie on a second canvas on top.
import { Camera, fit, front, startYaw, type View } from "./camera.ts";
import { cells, type Inner, MIDDLE, MIST, order, type Part, sortTrees, veil } from "./fringe.ts";
import { buffer, type GL, Program, texture } from "./gl.ts";
import { areas, corridors, downPath, inside, liftPath, type Path, plant, routePath, runPath, spread } from "./land.ts";
import { LIFT_COLOR, Overlay } from "./overlay.ts";
import {
  heightAt,
  isSketch,
  LEVELS,
  type Level,
  type Mountain,
  ROUTE_COLORS,
  ROUTE_NUMBER,
  routeLabel,
} from "./pack.ts";
import { type Detail, DETAILS, firstDetail, isSoftware, Steps, Watch } from "./quality.ts";
import * as shaders from "./shaders.ts";

export interface Choice {
  kind: "run" | "lift" | "route";
  index: number;
}
export interface Options {
  /** No movement that nobody asked for. */
  still: boolean;
  detail?: Detail["name"];
  onChoose(choice: Choice | null): void;
  onView(view: { yaw: number; home: boolean }): void;
  onLost(): void;
  /** The frames stay too slow, also with the lowest detail. */
  onSlow(): void;
  /** The scene is a box in a page that scrolls. So there are no bars over it, and the wheel
   * zooms only after a click or with Ctrl. */
  isBox?: boolean;
  /** The mountain is the whole screen: seen from the front, with this much free at the top and
   * at the foot, in CSS pixels. No lift has a name until somebody taps it. */
  front?: { top: number; bottom: number };
}
/** What the page can do with a map, in 3D or flat. */
export interface MapScene {
  choose(choice: Choice | null): void;
  show(levels: ReadonlySet<Level>): void;
  zoom(factor: number): void;
  turn(yaw: number, pitch: number): void;
  home(): void;
  destroy(): void;
}

export const LEVEL_COLORS: Record<Level, string> = {
  easy: "#16964a",
  medium: "#2462f0",
  hard: "#141e2c",
  expert: "#141e2c",
};
const WIDTHS = [2.4, 2.4, 2, 1.7, 2, 0.9, 3, 2.6, 3.8, 3.4];
const LIFT_KIND = 4;
const TOWER_KIND = 5;
const ROUTE_KIND = 6; // the way down is one more, and a sketch two more
const LIFT_NUMBER = 1000;
const REACH = 24; // CSS pixels around a finger
const PITCH: [number, number] = [0.32, 1.35];

const rgb = (hex: string) => [1, 3, 5].map((i) => Number.parseInt(hex.slice(i, i + 2), 16) / 255);
const between = (v: number, low: number, high: number) => Math.min(high, Math.max(low, v));
const frame = () => new Promise<number>((done) => requestAnimationFrame(done));

interface Grid {
  vao: WebGLVertexArrayObject;
  parts: Part[];
  row: number;
  inner: Inner;
}

const middle = (path: Path) => path.points[path.points.length >> 1];

export class WebGLScene implements MapScene {
  private readonly gl: GL;
  private readonly canvas: HTMLCanvasElement;
  private readonly land: Mountain;
  private readonly options: Options;
  private readonly camera: Camera;
  private readonly overlay: Overlay;
  private readonly runs: Path[];
  private readonly lifts: Path[];
  private readonly routes: Path[];
  private readonly downs: Path[];
  private readonly watch = new Watch();
  private readonly steps = new Steps();
  private readonly spread: number;
  /** There is no graphics chip behind this scene. */
  readonly software: boolean;
  private readonly stop = new AbortController();
  private readonly size: ResizeObserver;
  private readonly sight: IntersectionObserver;

  private detail: number;
  private start!: View;
  private view!: View;
  private goal!: View;
  private widest = 10;
  private shown = new Set<Level>(LEVELS);
  private choice: Choice | null = null;
  private pointers = new Map<number, { x: number; y: number }>();
  private moved = 0;
  private asked = 0;
  private before = 0;
  private drawn = 0;
  private dirty = true;
  private ready = false;
  private visible = true;
  private touched = false;

  private programs!: Record<"terrain" | "mist" | "tree" | "line", Program>;
  private textures!: Record<"heights" | "light" | "ground" | "areas" | "trees" | "tracks" | "veil", WebGLTexture>;
  private grids = new Map<number, Grid>();
  /** The mist has no points in memory. */
  private nothing!: WebGLVertexArrayObject;
  private forest!: { parts: { vao: WebGLVertexArrayObject; count: number }[]; gap: number };
  private lines!: { vao: WebGLVertexArrayObject; count: number };

  constructor(
    canvas: HTMLCanvasElement,
    over: HTMLCanvasElement,
    land: Mountain,
    options: Options,
  ) {
    const gl = canvas.getContext("webgl2", { antialias: true, alpha: true, powerPreference: "high-performance" });
    if (!gl) throw new Error("no WebGL 2");
    this.gl = gl;
    this.canvas = canvas;
    this.land = land;
    this.options = options;
    this.spread = spread(land);
    const names = gl.getExtension("WEBGL_debug_renderer_info");
    const renderer = String(names ? gl.getParameter(names.UNMASKED_RENDERER_WEBGL) : "");
    const memory = (navigator as { deviceMemory?: number }).deviceMemory;
    this.detail = options.detail
      ? DETAILS.findIndex((d) => d.name === options.detail)
      : firstDetail(renderer, navigator.hardwareConcurrency, memory);
    this.software = isSoftware(renderer);
    canvas.dataset.renderer = renderer;

    let high = 0;
    for (const h of land.heights) if (h > high) high = h;
    this.camera = new Camera(land, high * 0.45);
    this.runs = land.about.runs.map((run) => runPath(land, run));
    this.lifts = land.about.lifts.map((lift) => liftPath(land, lift));
    this.routes = (land.about.routes ?? []).map((route) => routePath(land, route));
    this.downs = (land.about.routes ?? []).map((route) => downPath(land, route));
    this.overlay = new Overlay(over, land, this.lifts);
    if (options.isBox) {
      Object.assign(this.overlay, { top: 8, bottom: 8, hint: 8, corner: { wide: 62, high: 150 } });
      this.camera.shift = 0;
    }
    if (options.front) {
      Object.assign(this.overlay, { ...options.front, corner: { wide: 0, high: 0 } });
      this.overlay.isQuiet = true;
    }
    this.mark();

    this.size = new ResizeObserver(() => this.resize());
    this.sight = new IntersectionObserver(([one]) => {
      this.visible = one.isIntersecting;
      this.ask();
    });
    canvas.addEventListener(
      "webglcontextlost",
      (e) => {
        e.preventDefault();
        if (!this.stop.signal.aborted) options.onLost();
      },
      { signal: this.stop.signal },
    );
  }

  private get settings(): Detail {
    return DETAILS[this.detail];
  }

  /** Bake the land, step by step, so that the page stays quick. */
  async build(): Promise<void> {
    const { gl, land } = this;
    const { nx, ny } = land.about.heights;
    const { FULL_VS } = shaders;
    this.programs = {
      terrain: new Program(gl, shaders.TERRAIN_VS, shaders.TERRAIN_FS),
      mist: new Program(gl, shaders.MIST_VS, shaders.MIST_FS),
      tree: new Program(gl, shaders.TREE_VS, shaders.TREE_FS),
      line: new Program(gl, shaders.LINE_VS, shaders.LINE_FS),
    };
    const bakeLight = new Program(gl, FULL_VS, shaders.LIGHT_FS);
    const bakeGround = new Program(gl, FULL_VS, shaders.GROUND_FS);
    const bakeShade = new Program(gl, shaders.SHADE_VS, shaders.SHADE_FS);
    await this.pause();

    const cover = land.about.trees ?? { cell: 10, nx, ny };
    const tracks = corridors(land, cover.cell, cover.nx, cover.ny);
    const mask = new Uint8Array(cover.nx * cover.ny);
    if (land.trees) for (let i = 0; i < mask.length; i++) mask[i] = [0, 77, 173, 255][land.trees[i]];
    const byte: [number, number, number] = [gl.R8, gl.RED, gl.UNSIGNED_BYTE];
    const color: [number, number, number] = [gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE];
    const { half_x, half_y } = land.about;
    const long = Math.max(half_x, half_y);
    const lightSize = [Math.round((768 * half_x) / long), Math.round((768 * half_y) / long)];
    const most = Math.min(this.settings.ground, gl.getParameter(gl.MAX_TEXTURE_SIZE) as number);
    const groundSize = [Math.round((most * half_x) / long), Math.round((most * half_y) / long)];
    const mist = veil(land.about, [...this.runs, ...this.lifts, ...this.routes, ...this.downs].flatMap((path) => path.points));
    this.textures = {
      veil: texture(gl, byte, mist.nx, mist.ny, mist.data),
      heights: texture(gl, [gl.R32F, gl.RED, gl.FLOAT], nx, ny, land.heights, gl.NEAREST),
      light: texture(gl, color, lightSize[0], lightSize[1], null),
      ground: texture(gl, color, groundSize[0], groundSize[1], null),
      trees: texture(gl, byte, cover.nx, cover.ny, mask),
      tracks: texture(gl, byte, cover.nx, cover.ny, tracks),
      areas: texture(gl, color, cover.nx, cover.ny, areas(land, cover.cell, cover.nx, cover.ny)),
    };
    await this.pause();
    this.plant(tracks);
    await this.pause();

    const target = gl.createFramebuffer();
    const empty = gl.createVertexArray();
    this.nothing = empty;
    const into = (made: WebGLTexture, [w, h]: number[]) => {
      gl.bindFramebuffer(gl.FRAMEBUFFER, target);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, made, 0);
      gl.viewport(0, 0, w, h);
      gl.bindVertexArray(empty);
    };
    const bake = async (program: Program, made: WebGLTexture, size: number[], parts: number) => {
      const rows = Math.ceil(size[1] / parts);
      for (let k = 0; k < parts; k++) {
        into(made, size);
        this.common(program);
        gl.disable(gl.DEPTH_TEST);
        gl.enable(gl.SCISSOR_TEST);
        gl.scissor(0, k * rows, size[0], rows);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
        gl.disable(gl.SCISSOR_TEST);
        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
        gl.flush();
        await this.pause();
      }
    };
    await bake(bakeLight, this.textures.light, lightSize, 2);
    await bake(bakeGround, this.textures.ground, groundSize, 6);

    into(this.textures.ground, groundSize);
    this.common(bakeShade);
    gl.uniform1f(bakeShade.at("uTall"), this.tall);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ZERO, gl.SRC_COLOR);
    for (const part of this.forest.parts) {
      gl.bindVertexArray(part.vao);
      gl.drawArraysInstanced(gl.TRIANGLES, 0, 3, part.count);
    }
    gl.disable(gl.BLEND);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.deleteFramebuffer(target);
    gl.activeTexture(gl.TEXTURE7);
    gl.bindTexture(gl.TEXTURE_2D, this.textures.ground);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    const sharp = gl.getExtension("EXT_texture_filter_anisotropic");
    if (sharp) gl.texParameterf(gl.TEXTURE_2D, sharp.TEXTURE_MAX_ANISOTROPY_EXT, 8);
    for (const p of [bakeLight, bakeGround, bakeShade]) gl.deleteProgram(p.id);

    this.draft();
    this.place();
    this.listen();
    this.ready = true;
    this.size.observe(this.canvas);
    this.sight.observe(this.canvas);
    this.step(performance.now());
  }

  private async pause(): Promise<void> {
    await frame();
    if (this.stop.signal.aborted) throw new DOMException("stopped", "AbortError");
  }

  /** The height of a big tree in meters. A thinner forest has bigger trees. */
  private get tall(): number {
    return 17 + this.forest.gap * 0.75;
  }

  private common(program: Program): void {
    const { gl, land, textures } = this;
    program.use();
    const { half_x, half_y, heights } = land.about;
    gl.uniform4f(program.at("uLand"), half_x, half_y, heights.cell, this.camera.middle);
    const units = { uHeights: "heights", uLight: "light", uGround: "ground", uAreas: "areas", uTrees: "trees", uTracks: "tracks", uVeil: "veil" } as const;
    Object.entries(units).forEach(([name, key], unit) => {
      if (program.at(name)) program.texture(name, unit, textures[key]);
    });
  }

  /** Meters between two trees. */
  private get gap(): number {
    return this.settings.gap * this.spread;
  }

  private plant(tracks: Uint8Array): void {
    const { gl } = this;
    const gap = this.gap;
    const trees = plant(this.land, tracks, gap);
    // Two cones, one on the other. From far away only the first is drawn.
    const cone: number[] = [];
    const ring = (sides: number, wide: number, low: number, top: number) => {
      for (let k = 0; k < sides; k++) {
        const a = (k / sides) * Math.PI * 2;
        const b = ((k + 1) / sides) * Math.PI * 2;
        cone.push(a, wide, low, b, wide, low, (a + b) / 2, 0, top);
      }
    };
    ring(5, 1, 0, 1);
    ring(7, 1, 0.04, 0.72);
    ring(7, 0.66, 0.4, 1);
    const cones = new Float32Array(cone);
    const parts = sortTrees(trees, this.grid(1).inner).map((list) => {
      const vao = gl.createVertexArray();
      gl.bindVertexArray(vao);
      buffer(gl, list);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 4, gl.FLOAT, false, 0, 0);
      gl.vertexAttribDivisor(0, 1);
      buffer(gl, cones);
      gl.enableVertexAttribArray(1);
      gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 0, 0);
      return { vao, count: list.length / 4 };
    });
    gl.bindVertexArray(null);
    this.forest = { parts, gap };
    this.canvas.dataset.trees = String(trees.length / 4);
  }

  private grid(step: number): Grid {
    let found = this.grids.get(step);
    if (found) return found;
    const { gl } = this;
    const { index, parts, row, inner } = cells(this.land.about, step);
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    buffer(gl, index, gl.ELEMENT_ARRAY_BUFFER);
    gl.bindVertexArray(null);
    found = { vao, parts, row, inner };
    this.grids.set(step, found);
    return found;
  }

  private draft(): void {
    const { gl } = this;
    const out: number[] = [];
    const add = (points: [number, number, number][], kind: number, number: number) => {
      let along = 0;
      for (let i = 1; i < points.length; i++) {
        const [a, b] = [points[i - 1], points[i]];
        const next = along + Math.hypot(b[0] - a[0], b[1] - a[1]);
        out.push(...a, ...b, kind, number, along, next);
        along = next;
      }
    };
    this.runs.forEach((path, i) => {
      add(path.points, LEVELS.indexOf(this.land.about.runs[i].level), i);
    });
    this.lifts.forEach((path, i) => {
      const n = path.points.length - 1;
      path.points.forEach(([x, y, h], k) => {
        if (k % 3 === 0 || k === n) add([[x, y, h], [x, y, heightAt(this.land, x, y)]], TOWER_KIND, LIFT_NUMBER + i);
      });
      add(path.points, LIFT_KIND, LIFT_NUMBER + i);
    });
    this.land.about.routes?.forEach((route, i) => {
      const kind = ROUTE_KIND + (isSketch(route) ? 2 : 0);
      add(this.downs[i].points, kind + 1, ROUTE_NUMBER + i);
      add(this.routes[i].points, kind, ROUTE_NUMBER + i);
    });
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    buffer(gl, new Float32Array(out));
    [3, 3, 4].forEach((size, i) => {
      gl.enableVertexAttribArray(i);
      gl.vertexAttribPointer(i, size, gl.FLOAT, false, 40, i * 12);
      gl.vertexAttribDivisor(i, 1);
    });
    gl.bindVertexArray(null);
    this.lines = { vao, count: out.length / 10 };
  }

  // --- the camera ------------------------------------------------------------

  /** Find the first view: from the base, with all lifts or routes in the picture. */
  private place(): void {
    const paths = [this.lifts, this.runs, this.routes].find((list) => list.length) ?? [];
    const all = paths.flatMap((p) => p.points);
    const xs = all.map((p) => p[0]);
    const ys = all.map((p) => p[1]);
    const middle = (v: number[]) => (Math.min(...v) + Math.max(...v)) / 2;
    const { lifts, routes = [] } = this.land.about;
    const yaw = startYaw(lifts.length ? lifts : routes, (x, y) => heightAt(this.land, x, y));
    const base: View = { yaw, pitch: 0.7, far: 8, x: middle(xs), y: middle(ys) };
    const [w, h] = [this.canvas.clientWidth || 1, this.canvas.clientHeight || 1];
    // A low picture has no height to give away, so there the hint may cover a base.
    const bottom = h > 440 ? this.overlay.hint : this.overlay.bottom + 12;
    const room = { side: 30, top: this.overlay.top + 22, bottom };
    let far: number;
    if (this.options.front) {
      // On a low screen the numbers may cover a top, or the mountain would be too small.
      // On a wide screen the land beside the lifts is in the picture too, and it can be higher.
      const top = Math.min(this.options.front.top + (w > 700 ? 90 : 0), h * 0.45);
      const free = { side: w > 700 ? 60 : 6, top, bottom: this.options.front.bottom };
      const found = front(this.camera, base, all, w, h, free);
      base.pitch = found.pitch;
      far = found.far;
      const report = (v: View) => {
        const seen = this.inSight(v, w, h);
        return { yaw: +v.yaw.toFixed(2), pitch: v.pitch, far: +v.far.toFixed(2), ...seen };
      };
      this.canvas.dataset.front = JSON.stringify({ w, h, ...report({ ...base, far }) });
      const sides = [];
      for (let k = -6; k <= 6; k++) {
        const v = { ...base, yaw: yaw + (k * Math.PI) / 12 };
        sides.push({ turn: k * 15, ...report({ ...v, ...front(this.camera, v, all, w, h, free) }) });
      }
      this.canvas.dataset.sides = JSON.stringify(sides);
      front(this.camera, base, all, w, h, free);
    } else far = fit(this.camera, base, all, w, h, room);
    this.widest = far * 1.7;
    const turned = this.touched;
    this.start = { ...base, far };
    if (!turned) {
      this.goal = { ...this.start };
      const swing = this.view || this.options.still ? 0 : 0.45;
      this.view = { ...this.start, yaw: yaw + swing, far: far * (1 + swing * 0.25) };
    }
  }

  /** What a view shows: the part of the runs in sight, the box of runs and lifts, and the
   * highest land on the left and on the right half. */
  private inSight(view: View, w: number, h: number) {
    this.camera.look(view, w, h);
    const box = [w, h, 0, 0];
    let [all, seen] = [0, 0];
    for (const path of [...this.runs, ...this.lifts])
      for (const p of path.points) {
        const [x, y] = this.camera.project(...p);
        all++;
        if (x >= 0 && x <= w && y >= 0 && y <= h && this.camera.sees(...p)) seen++;
        box[0] = Math.min(box[0], x);
        box[1] = Math.min(box[1], y);
        box[2] = Math.max(box[2], x);
        box[3] = Math.max(box[3], y);
      }
    const sky = [h, h];
    const { half_x, half_y } = this.land.about;
    for (let i = -30; i <= 30; i++)
      for (let j = -30; j <= 30; j++) {
        const [x, y] = [(i / 31) * half_x, (j / 31) * half_y];
        const [px, py, far] = this.camera.project(x, y, heightAt(this.land, x, y));
        if (far > 0.1 && px >= 0 && px <= w) sky[+(px > w / 2)] = Math.min(sky[+(px > w / 2)], py);
      }
    return { seen: +(seen / all).toFixed(3), box: box.map(Math.round), sky: sky.map(Math.round) };
  }

  private resize(): void {
    if (!this.canvas.clientWidth) return;
    this.place();
    this.dirty = true;
    this.ask();
  }

  private ask(): void {
    if (!this.asked && this.ready && !this.stop.signal.aborted)
      this.asked = requestAnimationFrame((now) => this.step(now));
  }

  private step(now: number): void {
    this.asked = 0;
    const moving = this.ease(now);
    if (moving || this.dirty) {
      this.dirty = false;
      this.draw();
      this.overlay.aim(this.camera, this.label());
      this.drawn = 0;
      const middle = moving ? this.watch.frame(now) : null;
      if (middle !== null) this.adapt(middle);
      if (this.watch.middle) this.canvas.dataset.frameMs = this.watch.middle.toFixed(1);
    } else this.watch.rest();
    // The chairs are slow, so 30 pictures in a second are enough for them.
    if (now - this.drawn > 30 || moving) {
      this.drawn = now;
      const chosen = this.choice?.kind === "lift" ? this.choice.index : -1;
      this.overlay.draw(this.options.still ? 0 : now, chosen, this.pixels, this.choice !== null);
    }
    if (!this.canvas.dataset.ready) this.canvas.dataset.ready = String(Math.round(performance.now()));
    // Only chairs move by themselves.
    const isAlive = this.lifts.length > 0 && !this.options.still;
    if (moving || (isAlive && this.visible && !document.hidden)) this.ask();
  }

  /** Move the view a part of the way to its goal. */
  private ease(now: number): boolean {
    const time = this.before ? Math.min(0.1, (now - this.before) / 1000) : 0.016;
    this.before = now;
    const { view, goal } = this;
    const part = this.options.still ? 1 : 1 - Math.exp(-time * (this.touched ? 14 : 3.2));
    let left = 0;
    for (const key of ["yaw", "pitch", "far", "x", "y"] as const) {
      const rest = goal[key] - view[key];
      const small = key === "x" || key === "y" ? 1 : 0.0008;
      if (Math.abs(rest) <= small) view[key] = goal[key];
      else {
        view[key] += rest * part;
        left++;
      }
    }
    if (left) this.options.onView({ yaw: view.yaw, home: this.atHome() });
    return left > 0;
  }

  private atHome(): boolean {
    const { goal: g, start: s } = this;
    return Math.abs(g.yaw - s.yaw) + Math.abs(g.pitch - s.pitch) + Math.abs(g.far - s.far) < 0.02;
  }

  private aim(change: Partial<View>): void {
    const { inner } = this.grid(this.settings.step);
    const goal = { ...this.goal, ...change };
    this.goal = {
      yaw: goal.yaw,
      pitch: between(goal.pitch, ...PITCH),
      far: between(goal.far, 1.1, this.widest),
      // Over the clear land, so that nobody ends in an empty sky.
      x: between(goal.x, inner.west, inner.east),
      y: between(goal.y, inner.south, inner.north),
    };
    this.touched = true;
    this.options.onView({ yaw: this.goal.yaw, home: this.atHome() });
    this.dirty = true;
    this.ask();
  }

  zoom(factor: number): void {
    this.aim({ far: this.goal.far * factor });
  }

  turn(yaw: number, pitch: number): void {
    this.aim({ yaw: this.goal.yaw + yaw, pitch: this.goal.pitch + pitch });
  }

  home(): void {
    // The short way round, not each turn back again.
    const whole = Math.PI * 2;
    const yaw = this.start.yaw + Math.round((this.goal.yaw - this.start.yaw) / whole) * whole;
    this.aim({ ...this.start, yaw });
    this.touched = false;
  }

  show(levels: ReadonlySet<Level>): void {
    this.shown = new Set(levels);
    this.dirty = true;
    this.ask();
  }

  choose(choice: Choice | null): void {
    this.choice = choice;
    this.mark();
    if (choice && this.ready) {
      const path = this.pathOf(choice).points;
      const seen = path.some(([x, y, h]) => {
        const [px, py] = this.camera.project(x, y, h);
        return px > 20 && px < this.camera.width - 20 && py > 70 && py < this.camera.height - 60;
      });
      if (!seen) {
        const [x, y] = path[path.length >> 1];
        this.aim({ x, y });
      }
    }
    this.dirty = true;
    this.ask();
  }

  private pathOf(choice: Choice): Path {
    return { run: this.runs, lift: this.lifts, route: this.routes }[choice.kind][choice.index];
  }

  /** The start, the high point of the chosen route, and the names on the other lines. */
  private mark(): void {
    const chosen = this.choice?.kind === "route" ? this.routes[this.choice.index] : undefined;
    const points = (chosen ?? this.routes[0])?.points;
    if (!points) return;
    this.overlay.marks = [{ at: points[0], text: "Start" }];
    const high = points.reduce((a, b) => (b[2] > a[2] ? b : a));
    if (chosen) this.overlay.marks.push({ at: high, text: "High point" });
    this.overlay.names = this.routes.flatMap((path, i) =>
      path === chosen ? [] : [{ at: middle(path), text: routeLabel(this.land.about.routes![i]) }],
    );
  }

  private label() {
    const { choice } = this;
    if (!choice) return null;
    const [x, y] = middle(this.pathOf(choice));
    const { runs, routes = [] } = this.land.about;
    const name = {
      run: () => runs[choice.index].name ?? "",
      lift: () => "",
      route: () => routeLabel(routes[choice.index]),
    }[choice.kind]();
    return { lift: choice.kind === "lift" ? choice.index : -1, name, at: [x, y] as [number, number] };
  }

  // --- drawing ---------------------------------------------------------------

  private get pixels(): number {
    return Math.min(this.settings.pixels, window.devicePixelRatio || 1);
  }

  private adapt(middle: number): void {
    if (this.options.detail) return;
    const next = this.steps.next(this.detail, middle);
    if (next === "flat") this.options.onSlow();
    if (next !== "lower") return;
    this.detail++;
    this.dirty = true;
  }

  private draw(): void {
    const { gl, canvas, camera, programs } = this;
    const [w, h] = [canvas.clientWidth, canvas.clientHeight];
    const [a, b] = [Math.round(w * this.pixels), Math.round(h * this.pixels)];
    if (canvas.width !== a || canvas.height !== b) {
      canvas.width = a;
      canvas.height = b;
    }
    canvas.dataset.detail = this.settings.name;
    camera.look(this.view, w, h);
    const matrix = camera.matrix();
    const start = (program: Program) => {
      this.common(program);
      gl.uniformMatrix4fv(program.at("uView"), false, matrix);
      return program;
    };
    gl.viewport(0, 0, a, b);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);
    gl.depthFunc(gl.LEQUAL);

    const grid = this.grid(this.settings.step);
    const { behind, before } = order(camera.over, grid.inner);
    // A strip is mixed with what is on the screen, and the middle covers it.
    const mixed = (part: number) => {
      if (part === MIDDLE) gl.disable(gl.BLEND);
      else gl.enable(gl.BLEND);
      return part === MIDDLE ? 0 : grid.inner.fade;
    };
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    const ground = (parts: number[]) => {
      if (!parts.length) return;
      const terrain = start(programs.terrain);
      gl.uniform2i(terrain.at("uGrid"), grid.row, this.settings.step);
      gl.uniform4fv(terrain.at("uShow"), LEVELS.map((l) => (this.shown.has(l) ? 1 : 0)));
      gl.uniform3fv(terrain.at("uLevels"), LEVELS.flatMap((l) => rgb(LEVEL_COLORS[l])));
      gl.bindVertexArray(grid.vao);
      for (const part of parts) {
        const { from, count } = grid.parts[part];
        gl.uniform1f(terrain.at("uFade"), mixed(part));
        gl.drawElements(gl.TRIANGLES, count, gl.UNSIGNED_INT, from * 4);
      }
    };
    const trees = (parts: number[]) => {
      if (!parts.length) return;
      const tree = start(programs.tree);
      const thin = Math.min(1, (this.forest.gap / this.gap) ** 2);
      const near = this.view.far < 4.5 && this.detail < 2;
      gl.uniform1f(tree.at("uTall"), this.tall);
      gl.uniform1f(tree.at("uGrow"), Math.min(1.5, thin ** -0.35 * this.spread ** 0.7));
      for (const part of parts) {
        const count = Math.round(this.forest.parts[part].count * thin);
        if (!count) continue;
        gl.uniform1f(tree.at("uFade"), mixed(part));
        gl.bindVertexArray(this.forest.parts[part].vao);
        gl.drawArraysInstanced(gl.TRIANGLES, near ? 15 : 0, near ? 42 : 15, count);
      }
    };
    // The mist also closes the view under the land, so it writes its depth.
    const mist = start(programs.mist);
    gl.enable(gl.BLEND);
    gl.uniform1f(mist.at("uFade"), grid.inner.fade);
    gl.uniform1f(mist.at("uWide"), MIST);
    gl.bindVertexArray(this.nothing);
    const across = shaders.MIST_CELLS;
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, (across + 1) * 2, across);

    ground([...behind, MIDDLE]);
    trees([...behind, MIDDLE]);

    const line = start(programs.line);
    const first = { run: 0, lift: LIFT_NUMBER, route: ROUTE_NUMBER };
    const chosen = this.choice ? this.choice.index + first[this.choice.kind] : -1;
    gl.uniform2f(line.at("uSize"), a, b);
    gl.uniform1f(line.at("uPixel"), this.pixels);
    gl.uniform1f(line.at("uNear"), camera.closest);
    gl.uniform1f(line.at("uDeep"), camera.deep);
    gl.uniform1f(line.at("uChosen"), chosen);
    gl.uniform1f(line.at("uScale"), camera.size);
    gl.uniform1fv(line.at("uWidths"), WIDTHS);
    gl.uniform3fv(line.at("uColors"), [...LEVELS.map((l) => LEVEL_COLORS[l]), LIFT_COLOR, "#8a3550", ...ROUTE_COLORS].flatMap(rgb));
    gl.uniform1fv(line.at("uShown"), [...LEVELS.map((l) => (this.shown.has(l) ? 1 : 0)), 1, 1, 1, 1, 1, 1]);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    gl.depthMask(false);
    gl.bindVertexArray(this.lines.vao);
    for (const halo of [1, 0]) {
      gl.uniform1f(line.at("uHalo"), halo);
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, this.lines.count);
    }
    gl.depthMask(true);
    ground(before);
    trees(before);
    gl.disable(gl.BLEND);
    gl.bindVertexArray(null);
  }

  // --- fingers, mouse and keys -------------------------------------------------

  private listen(): void {
    const { canvas } = this;
    const signal = this.stop.signal;
    const place = (e: PointerEvent) => {
      const r = canvas.getBoundingClientRect();
      return { x: e.clientX - r.left, y: e.clientY - r.top };
    };
    const over = this.overlay;
    const on = <K extends keyof HTMLElementEventMap>(name: K, act: (e: HTMLElementEventMap[K]) => void) =>
      over.element.addEventListener(name, act, { signal, passive: false });
    on("pointerdown", (e) => {
      if (e.button > 0) return;
      over.element.setPointerCapture(e.pointerId);
      if (!this.pointers.size) this.moved = 0;
      this.pointers.set(e.pointerId, place(e));
    });
    on("pointermove", (e) => {
      const from = this.pointers.get(e.pointerId);
      if (!from) return;
      const to = place(e);
      const [dx, dy] = [to.x - from.x, to.y - from.y];
      this.moved += Math.abs(dx) + Math.abs(dy);
      const other = [...this.pointers].find(([id]) => id !== e.pointerId)?.[1];
      if (other) {
        const was = Math.hypot(from.x - other.x, from.y - other.y);
        const is = Math.hypot(to.x - other.x, to.y - other.y);
        this.slide(dx / 2, dy / 2, was > 10 && is > 10 ? was / is : 1);
      } else if (this.moved > 5) this.turn(-dx * 0.0062, e.pointerType === "mouse" ? dy * 0.005 : 0);
      this.pointers.set(e.pointerId, to);
    });
    on("pointerup", (e) => {
      const last = this.pointers.size === 1 && this.pointers.has(e.pointerId);
      this.pointers.delete(e.pointerId);
      const p = place(e);
      if (last && this.moved <= 6) this.options.onChoose(this.hit(p.x, p.y));
    });
    on("pointercancel", (e) => this.pointers.delete(e.pointerId));
    on("wheel", (e) => {
      // On a desk the page beside the map scrolls, so the wheel is free here.
      const isFree = this.options.isBox
        ? document.activeElement === over.element
        : matchMedia("(min-width: 960px)").matches;
      if (!e.ctrlKey && !isFree) return;
      e.preventDefault();
      this.zoom(Math.exp(between(e.deltaY, -60, 60) * 0.004));
    });
    on("keydown", (e) => {
      const act: Record<string, () => void> = {
        ArrowLeft: () => this.turn(-0.16, 0),
        ArrowRight: () => this.turn(0.16, 0),
        ArrowUp: () => this.turn(0, 0.1),
        ArrowDown: () => this.turn(0, -0.1),
        "+": () => this.zoom(0.8),
        "=": () => this.zoom(0.8),
        "-": () => this.zoom(1.25),
        "0": () => this.home(),
        Escape: () => this.options.onChoose(null),
      };
      if (e.ctrlKey || e.metaKey || e.altKey || !act[e.key]) return;
      act[e.key]();
      e.preventDefault();
    });
    document.addEventListener("visibilitychange", () => this.ask(), { signal });
  }

  /** Move the target with two fingers, and come nearer or go away. */
  private slide(dx: number, dy: number, factor: number): void {
    const { yaw, pitch, far, x, y } = this.goal;
    const meters = (far * 1000 * 0.536) / this.camera.width;
    const [c, s] = [Math.cos(yaw), Math.sin(yaw)];
    const ahead = (dy * meters) / Math.sin(pitch);
    this.aim({
      far: far * factor,
      x: x + s * dx * meters - c * ahead,
      y: y - c * dx * meters - s * ahead,
    });
  }

  private hit(x: number, y: number): Choice | null {
    const lift = this.overlay.hit(x, y, REACH);
    if (lift && lift.far < 12) return { kind: "lift", index: lift.lift };
    let best: { choice: Choice; far: number } | null = null;
    const near = (paths: Path[], kind: Choice["kind"]) =>
      paths.forEach((path, index) => {
        if (kind === "run" && !this.shown.has(this.land.about.runs[index].level)) return;
        for (const [px, py, h] of path.points) {
          const [sx, sy] = this.camera.project(px, py, h);
          const far = Math.hypot(sx - x, sy - y);
          if (far < (best?.far ?? REACH) && this.camera.sees(px, py, h))
            best = { choice: { kind, index }, far };
        }
      });
    near(this.runs, "run");
    near(this.routes, "route");
    near(this.downs, "route");
    const line = best as { choice: Choice; far: number } | null;
    if (line && (!lift || line.far < lift.far)) return line.choice;
    if (lift) return { kind: "lift", index: lift.lift };
    // No line is near, so look for an open bowl under the finger.
    const spot = this.camera.ground(x, y);
    const area = spot
      ? this.land.about.runs.findIndex(
          (r) => r.area && this.shown.has(r.level) && inside(r.points, ...spot),
        )
      : -1;
    return area >= 0 ? { kind: "run", index: area } : null;
  }

  destroy(): void {
    this.stop.abort();
    cancelAnimationFrame(this.asked);
    this.size.disconnect();
    this.sight.disconnect();
    // Give the memory of the graphics chip back now, not some time later.
    this.gl.getExtension("WEBGL_lose_context")?.loseContext();
  }
}
