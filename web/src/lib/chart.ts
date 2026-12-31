// The chart of new snow against the drive: scales, labels and the tap. It draws what
// the server says and gives no order of its own.

export interface Dot {
  id: string;
  name: string;
  x: number;
  y: number;
}
export interface Label {
  id: string;
  x: number;
  y: number;
  anchor: "start" | "end" | "middle";
}
interface Box {
  left: number;
  right: number;
  top: number;
  bottom: number;
}

const LETTER = 6.7; // the mean width at 12 px, a bit wide to be safe
const LINE = 14;
const REACH = 26;

/** Round steps from 0 to a top that holds the highest value. */
export function ticks(highest: number, steps: number[], most = 5): number[] {
  const step = steps.find((s) => highest / s <= most) ?? steps[steps.length - 1] ?? 1;
  const count = Math.max(1, Math.ceil(highest / step));
  return Array.from({ length: count + 1 }, (_, i) => i * step);
}

const hits = (a: Box, b: Box) =>
  a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;

/** A label for each dot that has room, the first dots first. No label covers another
 * one or a dot. */
export function placeLabels(dots: Dot[], width: number, height: number): Label[] {
  const points = dots.map((d) => ({
    id: d.id,
    box: { left: d.x - 6, right: d.x + 6, top: d.y - 6, bottom: d.y + 6 },
  }));
  const taken: Box[] = [];
  const out: Label[] = [];
  for (const dot of dots) {
    const long = dot.name.length * LETTER;
    const places: Label[] = [
      { id: dot.id, x: dot.x + 10, y: dot.y + 4, anchor: "start" },
      { id: dot.id, x: dot.x - 10, y: dot.y + 4, anchor: "end" },
      { id: dot.id, x: dot.x, y: dot.y - 11, anchor: "middle" },
      { id: dot.id, x: dot.x, y: dot.y + 20, anchor: "middle" },
    ];
    for (const place of places) {
      const left = place.x - (place.anchor === "end" ? long : place.anchor === "middle" ? long / 2 : 0);
      const box = { left, right: left + long, top: place.y - LINE + 3, bottom: place.y + 3 };
      if (box.left < 0 || box.right > width || box.top < 0 || box.bottom > height) continue;
      if (taken.some((t) => hits(t, box))) continue;
      if (points.some((p) => p.id !== dot.id && hits(p.box, box))) continue;
      taken.push(box);
      out.push(place);
      break;
    }
  }
  return out;
}

/** The dot of a tap. Dots can lie on each other, so a second tap takes the next one. */
export function tapped(dots: Dot[], x: number, y: number, chosen: string | null): string | null {
  const near = dots
    .map((d) => ({ id: d.id, far: Math.hypot(d.x - x, d.y - y) }))
    .filter((d) => d.far <= REACH)
    .sort((a, b) => a.far - b.far);
  const now = near.findIndex((d) => d.id === chosen);
  return near[(now + 1) % Math.max(1, near.length)]?.id ?? null;
}
