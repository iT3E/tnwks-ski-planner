// The 3D view, and the flat map of the starts. MapLibre, the tiles and the
// fonts come from our own server.
import { protocol } from "./dem.js";
import { side, tileHeight, whiteness } from "./model.js";

export const EXAGGERATION = 1.2;

let library;
export function maplibre() {
  library ??= (async () => {
    const probe = document.createElement("canvas").getContext("webgl2");
    if (!probe) throw new Error("no webgl");
    probe.getExtension("WEBGL_lose_context")?.loseContext();
    const m = await import("/vendor/maplibre-gl.mjs");
    m.addProtocol("dem", protocol);
    return m;
  })();
  return library;
}

const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

const LOOK = {
  light: { low: [104, 122, 140], high: [150, 163, 176], snow: [255, 255, 255], sky: "#c4d5e3", haze: "#e6edf2", shade: "#15293d" },
  dark: { low: [30, 45, 62], high: [62, 82, 104], snow: [226, 238, 248], sky: "#0a1420", haze: "#1b2e42", shade: "#02070d" },
};
const mix = (a, b, t) => a.map((v, i) => Math.round(v + (b[i] - v) * t));
const rgb = (c) => "rgb(" + c.join(",") + ")";

// The color of the land for each height: bare rock, then whiter with more new
// snow. It has no color of a danger scale.
export function groundColors(look, table, low, high) {
  const stops = [];
  const add = (height, amount) => {
    const t = Math.min(1, Math.max(0, (height - low) / (high - low)));
    stops.push(height, rgb(mix(mix(look.low, look.high, t), look.snow, whiteness(amount))));
  };
  if (table) for (const [height, amount] of table) add(tileHeight(height), amount);
  else for (let h = low; h <= high; h += 200) add(h, 0);
  return ["interpolate", ["linear"], ["elevation"], ...stops];
}

const demSource = () => ({
  type: "raster-dem",
  tiles: ["dem://{z}/{x}/{y}"],
  tileSize: 256,
  encoding: "terrarium",
  maxzoom: 13,
});

const hillshade = (look, strength) => ({
  id: "shade",
  type: "hillshade",
  source: "shade",
  paint: {
    "hillshade-exaggeration": strength,
    "hillshade-shadow-color": look.shade,
    "hillshade-highlight-color": "rgba(255,255,255,0.55)",
    "hillshade-accent-color": look.shade,
    "hillshade-illumination-direction": 315,
    "hillshade-illumination-anchor": "map",
  },
});

const WORDS = { "Map.Title": "Map of the land" };

export async function openMountain(box, { resort, table, dark, onTurn, onReady }) {
  const m = await maplibre();
  const look = LOOK[dark ? "dark" : "light"];
  const colors = (t) => groundColors(look, t, tileHeight(resort.base_ft) - 600, tileHeight(resort.top_ft) + 600);
  const start = { bearing: 20, pitch: 64 };
  const map = new m.Map({
    container: box,
    center: [resort.lon, resort.lat],
    zoom: box.clientWidth < 600 ? 11.9 : 12.6,
    minZoom: 10.5,
    maxZoom: 15,
    maxPitch: 78,
    ...start,
    bearing: still() ? start.bearing : start.bearing - 50,
    maxBounds: [
      [resort.lon - 0.16, resort.lat - 0.11],
      [resort.lon + 0.16, resort.lat + 0.11],
    ],
    attributionControl: false,
    dragPan: false,
    locale: WORDS,
    style: {
      version: 8,
      sources: { land: demSource(), shade: demSource() },
      terrain: { source: "land", exaggeration: EXAGGERATION },
      sky: {
        "sky-color": look.sky,
        "horizon-color": look.haze,
        "fog-color": look.haze,
        "sky-horizon-blend": 0.6,
        "horizon-fog-blend": 0.7,
        "fog-ground-blend": 0.55,
      },
      layers: [
        { id: "paper", type: "background", paint: { "background-color": look.haze } },
        {
          id: "snow",
          type: "color-relief",
          source: "shade",
          paint: { "color-relief-color": colors(table) },
        },
        hillshade(look, 0.55),
      ],
    },
  });
  const pin = document.createElement("div");
  pin.className = "pin";
  pin.textContent = resort.name;
  new m.Marker({ element: pin, anchor: "bottom" }).setLngLat([resort.lon, resort.lat]).addTo(map);

  const turned = () => onTurn(side(map.getBearing()), map.getBearing());
  map.on("rotate", turned);
  map.once("load", () => {
    if (!still()) map.easeTo({ ...start, duration: 2600 });
    turned();
  });
  map.once("idle", onReady);
  const off = new AbortController();
  oneFingerTurns(map, off.signal);
  return {
    map,
    setTable: (t) => map.setPaintProperty("snow", "color-relief-color", colors(t)),
    turn: (by) => map.easeTo({ bearing: map.getBearing() + by, duration: still() ? 0 : 500 }),
    tilt: (by) =>
      map.easeTo({ pitch: Math.max(0, Math.min(78, map.getPitch() + by)), duration: still() ? 0 : 400 }),
    close: () => {
      off.abort();
      map.remove();
    },
  };
}

// One finger, or the left button, turns and tilts the mountain. Two fingers
// zoom, as MapLibre does it.
function oneFingerTurns(map, signal) {
  const area = map.getCanvasContainer();
  const down = new Map();
  let last = null;
  area.addEventListener("pointerdown", (e) => {
    if (e.button) return;
    down.set(e.pointerId, true);
    last = down.size === 1 ? { x: e.clientX, y: e.clientY } : null;
  });
  const move = (e) => {
    if (!last || !down.has(e.pointerId)) return;
    const dx = e.clientX - last.x;
    const dy = e.clientY - last.y;
    last = { x: e.clientX, y: e.clientY };
    map.stop();
    map.jumpTo({
      bearing: map.getBearing() - dx * 0.45,
      pitch: Math.max(0, Math.min(78, map.getPitch() - dy * 0.35)),
    });
  };
  const up = (e) => {
    down.delete(e.pointerId);
    last = null;
  };
  addEventListener("pointermove", move, { signal });
  addEventListener("pointerup", up, { signal });
  addEventListener("pointercancel", up, { signal });
}

export async function openStartMap(box, { towns, resorts, dark, onPoint, onTown }) {
  const m = await maplibre();
  const look = LOOK[dark ? "dark" : "light"];
  const water = dark ? "#0a1420" : "#c4d5e3";
  const map = new m.Map({
    container: box,
    bounds: [
      [-124.7, 42.0],
      [-116.9, 49.0],
    ],
    maxBounds: [
      [-128, 40],
      [-113.5, 51],
    ],
    maxZoom: 10,
    dragRotate: false,
    pitchWithRotate: false,
    touchPitch: false,
    attributionControl: false,
    locale: WORDS,
    style: {
      version: 8,
      sources: { shade: demSource() },
      layers: [
        { id: "paper", type: "background", paint: { "background-color": water } },
        {
          id: "land",
          type: "color-relief",
          source: "shade",
          paint: {
            "color-relief-color": [
              "interpolate", ["linear"], ["elevation"],
              0, water,
              1, rgb(mix(look.high, look.snow, dark ? 0 : 0.62)),
              1200, rgb(mix(look.high, look.snow, dark ? 0.12 : 0.35)),
              2600, rgb(mix(look.high, look.snow, dark ? 0.5 : 1)),
            ],
          },
        },
        hillshade(look, 0.35),
      ],
    },
  });
  map.touchZoomRotate.disableRotation();
  const place = (className, text, { lon, lat }, act) => {
    const e = document.createElement(act ? "button" : "div");
    e.className = className;
    if (act) {
      e.type = "button";
      e.addEventListener("click", (event) => {
        event.stopPropagation();
        act();
      });
    }
    const name = document.createElement("span");
    name.textContent = text;
    e.append(name);
    return new m.Marker({ element: e, anchor: "center" }).setLngLat([lon, lat]).addTo(map);
  };
  for (const r of resorts) place("dot-resort", r.name, r);
  for (const t of towns) place("dot-town", t.name, t, () => onTown(t));
  let pins = [];
  const setStarts = (starts) => {
    for (const pin of pins) pin.remove();
    pins = starts.map((s, i) => place("dot-start", String(i + 1), s));
  };
  const zoomed = () => box.classList.toggle("near", map.getZoom() > 6.4);
  map.on("zoom", zoomed);
  zoomed();
  map.on("click", (e) => onPoint(e.lngLat.lat, e.lngLat.lng));
  return { setStarts, close: () => map.remove() };
}
