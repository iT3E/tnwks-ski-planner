// Elevation tiles of our own server, decoded in the browser. The pictures use
// the "terrarium" form: height = red * 256 + green + blue / 256 - 32768.

const SIZE = 256;
const PLAIN = { colorSpaceConversion: "none", premultiplyAlpha: "none" };
const cache = new Map();
let index;

export function tileIndex() {
  index ??= fetch("/tiles/index.json")
    .then((r) => (r.ok ? r.json() : Promise.reject(new Error("no tiles"))))
    .then((d) => ({ names: new Set(d.tiles), bytes: d.bytes }))
    .catch((e) => {
      index = undefined;
      throw e;
    });
  return index;
}

function context2d() {
  const c = document.createElement("canvas");
  c.width = c.height = SIZE;
  return c.getContext("2d", { willReadFrequently: true });
}

async function load(name) {
  const answer = await fetch("/tiles/" + name + ".png");
  if (!answer.ok) throw new Error("no tile");
  return answer.arrayBuffer();
}

async function decode(name) {
  const image = await createImageBitmap(new Blob([await load(name)]), PLAIN);
  const context = context2d();
  context.drawImage(image, 0, 0);
  const { data } = context.getImageData(0, 0, SIZE, SIZE);
  const out = new Float32Array(SIZE * SIZE);
  for (let i = 0; i < out.length; i++)
    out[i] = data[i * 4] * 256 + data[i * 4 + 1] + data[i * 4 + 2] / 256 - 32768;
  return out;
}

function heights(name) {
  if (!cache.has(name)) {
    if (cache.size > 80) cache.delete(cache.keys().next().value);
    const wait = decode(name);
    wait.catch(() => cache.delete(name));
    cache.set(name, wait);
  }
  return cache.get(name);
}

const clamp = (v) => Math.min(SIZE - 1, Math.max(0, v));

function between(grid, x, y) {
  const cx = clamp(x - 0.5);
  const cy = clamp(y - 0.5);
  const x0 = Math.floor(cx);
  const y0 = Math.floor(cy);
  const x1 = clamp(x0 + 1);
  const y1 = clamp(y0 + 1);
  const fx = cx - x0;
  const fy = cy - y0;
  const top = grid[y0 * SIZE + x0] * (1 - fx) + grid[y0 * SIZE + x1] * fx;
  const low = grid[y1 * SIZE + x0] * (1 - fx) + grid[y1 * SIZE + x1] * fx;
  return top * (1 - fy) + low * fy;
}

// For MapLibre: our tile, or a part of a wider one where we hold no detail.
export async function protocol(request) {
  const [z, x, y] = request.url.split("://")[1].split("/").map(Number);
  const { names } = await tileIndex();
  const at = (up) => z - up + "/" + (x >> up) + "/" + (y >> up);
  if (names.has(at(0))) return { data: await load(at(0)) };
  let up = 1;
  while (up <= z && !names.has(at(up))) up++;
  const wide = up <= z ? await heights(at(up)) : null;
  const context = context2d();
  const image = context.createImageData(SIZE, SIZE);
  const parts = 2 ** up;
  const left = (x % parts) * (SIZE / parts);
  const top = (y % parts) * (SIZE / parts);
  for (let row = 0; row < SIZE; row++)
    for (let col = 0; col < SIZE; col++) {
      const h = wide ? between(wide, left + (col + 0.5) / parts, top + (row + 0.5) / parts) : 0;
      const v = h + 32768;
      const i = (row * SIZE + col) * 4;
      image.data[i] = v >> 8;
      image.data[i + 1] = v & 255;
      image.data[i + 2] = (v - Math.floor(v)) * 256;
      image.data[i + 3] = 255;
    }
  return { data: await createImageBitmap(image, PLAIN) };
}

const worldX = (lon) => (lon + 180) / 360;
const worldY = (lat) => (1 - Math.asinh(Math.tan((lat * Math.PI) / 180)) / Math.PI) / 2;

// The land around a point, as rows from north to south.
export async function field({ lat, lon }, { kmX, kmY, rows, columns, zoom = 12 }) {
  const { names } = await tileIndex();
  const n = 2 ** zoom;
  const km = 40075 * Math.cos((lat * Math.PI) / 180);
  const need = new Map();
  const points = [];
  for (let r = 0; r < rows; r++)
    for (let c = 0; c < columns; c++) {
      const px = (worldX(lon) + ((c / (columns - 1) - 0.5) * kmX) / km) * n;
      const py = (worldY(lat) + ((r / (rows - 1) - 0.5) * kmY) / km) * n;
      const name = zoom + "/" + Math.floor(px) + "/" + Math.floor(py);
      points.push([name, (px % 1) * SIZE, (py % 1) * SIZE]);
      need.set(name, null);
    }
  await Promise.all(
    [...need.keys()].map(async (name) => {
      if (names.has(name)) need.set(name, await heights(name));
    }),
  );
  return Array.from({ length: rows }, (_, r) =>
    Float32Array.from({ length: columns }, (_, c) => {
      const [name, x, y] = points[r * columns + c];
      const grid = need.get(name);
      return grid ? between(grid, x, y) : NaN;
    }),
  );
}
