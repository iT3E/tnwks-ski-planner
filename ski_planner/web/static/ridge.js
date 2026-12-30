// The picture of the call: lines over the real land around a resort, seen from
// the south. A line is bold above the snow line of the day.
import { field } from "./dem.js";

const ROWS = 46;
const COLUMNS = 240;
const KM = { kmX: 9, kmY: 8 };

const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

export class Ridge {
  constructor(canvas) {
    this.canvas = canvas;
    this.rows = null;
    this.job = 0;
    new ResizeObserver(() => this.draw(1)).observe(canvas);
  }

  async show(resort, snowLine) {
    const job = ++this.job;
    this.snowLine = snowLine;
    if (this.id !== resort.id) {
      let rows = null;
      try {
        rows = await field(resort, { ...KM, rows: ROWS, columns: COLUMNS });
      } catch {
        // No tiles: the page works with no picture.
      }
      if (job !== this.job) return;
      this.id = resort.id;
      this.rows = rows;
      this.canvas.classList.toggle("empty", !rows);
      if (rows && !still()) return this.rise(job);
    }
    this.draw(1);
  }

  rise(job) {
    const began = performance.now();
    const step = (now) => {
      if (job !== this.job) return;
      const t = Math.min(1, (now - began) / 900);
      this.draw(1 - (1 - t) ** 3);
      if (t < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  draw(rise) {
    const { canvas, rows } = this;
    const box = canvas.getBoundingClientRect();
    if (!rows || !box.width || !box.height) return;
    const scale = Math.min(2, devicePixelRatio || 1);
    canvas.width = Math.round(box.width * scale);
    canvas.height = Math.round(box.height * scale);
    const g = canvas.getContext("2d");
    g.scale(scale, scale);
    const style = getComputedStyle(canvas);
    const ink = style.getPropertyValue("--ink").trim();
    const thin = style.getPropertyValue("--ridge").trim();
    const paper = style.getPropertyValue("--paper").trim();

    let low = Infinity;
    let high = -Infinity;
    for (const row of rows)
      for (const h of row)
        if (!Number.isNaN(h)) {
          low = Math.min(low, h);
          high = Math.max(high, h);
        }
    const w = box.width;
    // The land keeps its shape: at most 1.5 times as high as it is.
    const natural = (w / (KM.kmX * 1000)) * 1.5;
    const tall = Math.min(natural, (box.height * 0.52) / (high - low)) * rise;
    const top = 14 + (high - low) * Math.min(natural, (box.height * 0.52) / (high - low));
    const depth = box.height - top - 4;

    rows.forEach((row, r) => {
      const t = r / (ROWS - 1);
      const base = top + depth * t ** 1.25;
      const wide = w * (1 + 0.22 * t);
      const x = (c) => (w - wide) / 2 + (wide * c) / (COLUMNS - 1);
      const y = (h) => base - ((Number.isNaN(h) ? low : h) - low) * tall;
      g.beginPath();
      g.moveTo(x(0), y(row[0]));
      for (let c = 1; c < COLUMNS; c++) g.lineTo(x(c), y(row[c]));
      g.lineTo(x(COLUMNS - 1), box.height + 4);
      g.lineTo(x(0), box.height + 4);
      g.closePath();
      g.fillStyle = paper;
      g.fill();

      for (const bold of [false, true]) {
        g.beginPath();
        let open = false;
        for (let c = 1; c < COLUMNS; c++) {
          const above = this.snowLine !== null && row[c] >= this.snowLine;
          if (above !== bold) {
            open = false;
            continue;
          }
          if (!open) g.moveTo(x(c - 1), y(row[c - 1]));
          g.lineTo(x(c), y(row[c]));
          open = true;
        }
        g.strokeStyle = bold ? ink : thin;
        g.lineWidth = bold ? 1.5 : 0.9;
        g.lineJoin = "round";
        g.stroke();
      }
    });
  }
}
