import type { Point, Projection } from "@/lib/flow";

// What the sample map is drawn on. Nobody will find this land anywhere: it has water in the
// west, one stream, and height lines around the middle of each area. Never use it for real places.

const CORNER: Point = { lat: 45, lon: -150 };
const at = (east: number, north: number, from = CORNER): Point => ({
  lat: from.lat + north / 69,
  lon: from.lon + east / (69.17 * Math.cos((from.lat * Math.PI) / 180)),
});
const steps = (from: number, to: number, count: number) =>
  Array.from({ length: count + 1 }, (_, i) => from + ((to - from) * i) / count);

const COAST = steps(-260, 260, 260).map((n) =>
  at(-16 + 6 * Math.sin(n / 17) + 2.5 * Math.sin(n / 6 + 1) + Math.sin(n / 2.3), n),
);
const STREAM = steps(-15, 78, 120).map((e) =>
  at(e, 14 - 0.1 * e + 3 * Math.sin(e / 9) + 1.2 * Math.sin(e / 3.1)),
);
const RINGS = [15, 12, 9.2, 6.6, 4.2, 2];

function ring(center: Point, miles: number, seed: number): Point[] {
  return steps(0, 2 * Math.PI, 72).map((a) => {
    const wide =
      miles *
      (1 + 0.16 * Math.sin(2 * a + seed) + 0.09 * Math.sin(3 * a + 2 * seed) + 0.04 * Math.sin(5 * a + seed));
    return at(wide * Math.cos(a), wide * Math.sin(a), center);
  });
}

export function MadeUpLand({ map, hills }: { map: Projection; hills: Point[] }) {
  const path = (points: Point[]) =>
    points
      .map((p, i) => {
        const { x, y } = map.at(p);
        return (i ? "L" : "M") + x.toFixed(1) + " " + y.toFixed(1);
      })
      .join("");
  return (
    <>
      <path d={path([...COAST, at(700, 260), at(700, -260)]) + "Z"} fill="#f2f5f0" stroke="#9db4c2" strokeWidth={1.5} />
      <path d={path(STREAM)} fill="none" stroke="#a9c6da" strokeWidth={2.5} strokeLinecap="round" strokeLinejoin="round" />
      {hills.map((hill, n) =>
        RINGS.map((miles) => (
          <path
            key={n + "-" + miles}
            d={path(ring(hill, miles, n * 1.7 + miles * 0.05)) + "Z"}
            fill="#ffffff"
            fillOpacity={0.45}
            stroke="#b9c7c4"
            strokeWidth={1}
          />
        )),
      )}
    </>
  );
}
