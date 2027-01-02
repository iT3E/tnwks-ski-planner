import { TALLER } from "./camera.ts";
import { ROUTE_COLORS, ROUTE_NUMBER } from "./pack.ts";

// The sun stands in the southeast, about 34 degrees high: x east, y up, z north.
export const SUN = [0.56, 0.56, -0.61] as const;
const f = (v: number) => (Number.isInteger(v) ? v + ".0" : String(v));

const HEAD = `#version 300 es
precision highp float;
precision highp int;
precision highp sampler2D;
const float TALLER = ${f(TALLER)};
const vec3 SUN = vec3(${SUN.map(f).join(", ")});
`;

/** Heights in meters, and the change from meters to the scene. */
const LAND = `
uniform sampler2D uHeights;
uniform vec4 uLand; // half of the width, half of the depth, cell, height that is 0
float cellAt(ivec2 p) {
  return texelFetch(uHeights, clamp(p, ivec2(0), textureSize(uHeights, 0) - 1), 0).r;
}
float heightAt(vec2 m) {
  vec2 g = (m + uLand.xy) / uLand.z;
  ivec2 a = ivec2(floor(g));
  vec2 t = fract(g);
  return mix(mix(cellAt(a), cellAt(a + ivec2(1, 0)), t.x),
             mix(cellAt(a + ivec2(0, 1)), cellAt(a + ivec2(1, 1)), t.x), t.y);
}
vec3 place(vec2 m, float h) { return vec3(m.x, (h - uLand.w) * TALLER, -m.y) / 1000.0; }
vec2 share(vec2 m) { return (m + uLand.xy) / (2.0 * uLand.xy); }
`;

const NOISE = `
float hash(vec2 p) {
  vec3 q = fract(vec3(p.xyx) * 0.1031);
  q += dot(q, q.yzx + 33.33);
  return fract((q.x + q.y) * q.z);
}
float noise(vec2 p) {
  vec2 a = floor(p), t = fract(p);
  t = t * t * (3.0 - 2.0 * t);
  return mix(mix(hash(a), hash(a + vec2(1, 0)), t.x),
             mix(hash(a + vec2(0, 1)), hash(a + vec2(1, 1)), t.x), t.y);
}
`;

/** The mist, and how much of it lies on the land. */
const MIST_COLOR = `
uniform sampler2D uVeil;
vec4 mistAt(vec2 m) {
  float n = 0.65 * noise(m / 900.0) + 0.35 * noise(m / 310.0);
  return vec4(mix(vec3(0.875, 0.92, 0.955), vec3(0.965, 0.98, 0.99), n), n);
}
vec3 veiled(vec3 color, vec2 m) {
  float v = textureLod(uVeil, (m + uLand.xy) / (2.0 * uLand.xy), 0.0).r;
  if (v <= 0.0) return color;
  vec4 mist = mistAt(m);
  return mix(color, mist.rgb, smoothstep(0.0, 1.0, v * (1.4 - 0.8 * mist.a)));
}
`;

/** uFade is the width of the strip that fades, uWide that of the mist around it. */
const FADE_SIZE = `
uniform float uFade;
uniform float uWide;
`;

/** How clear the land is: 0 at its edge, with round corners and no straight border, and
 * 1 where the strip ends. uFade is the width of the strip, or 0 in the middle. */
const FADE = `
uniform float uFade;
float clear(vec2 m) {
  if (uFade <= 0.0) return 1.0;
  vec2 left = max(uFade - (uLand.xy - abs(m)), 0.0) / uFade;
  float t = clamp(1.0 - length(left), 0.0, 1.0);
  t -= 0.9 * t * (1.0 - t) * noise(m / 420.0);
  return t * t * (3.0 - 2.0 * t);
}
`;

/** One triangle over the whole target. */
export const FULL_VS = `${HEAD}
out vec2 vShare;
void main() {
  vec2 p = vec2(gl_VertexID == 1 ? 3.0 : -1.0, gl_VertexID == 2 ? 3.0 : -1.0);
  vShare = p * 0.5 + 0.5;
  gl_Position = vec4(p, 0.0, 1.0);
}`;

/** Baked one time: shadow of the land in red, light of the open sky in green. */
export const LIGHT_FS = `${HEAD}${LAND}
in vec2 vShare;
out vec4 oColor;
void main() {
  vec2 m = (vShare * 2.0 - 1.0) * uLand.xy;
  float h = heightAt(m), sun = 1.0;
  for (int k = 1; k < 44; k++) {
    float r = float(k) * 14.0 + float(k * k) * 1.6;
    vec2 q = m + SUN.xz * r;
    if (any(greaterThan(abs(q), uLand.xy))) break;
    sun = min(sun, (h + 4.0 + r * SUN.y - heightAt(q)) / (9.0 + r * 0.05) + 0.5);
  }
  float open = 0.0;
  for (int d = 0; d < 10; d++) {
    float a = float(d) * 0.62832;
    vec2 way = vec2(cos(a), sin(a));
    float steep = 0.0;
    for (int k = 1; k < 7; k++) {
      float r = 11.0 * float(k * k);
      steep = max(steep, (heightAt(m + way * r) - h) / r);
    }
    open += 1.0 - steep / sqrt(1.0 + steep * steep);
  }
  oColor = vec4(clamp(sun, 0.0, 1.0), open / 10.0, 0.0, 1.0);
}`;

/** Baked one time: the color of the snow, the rock and the forest floor. */
export const GROUND_FS = `${HEAD}${LAND}${NOISE}
in vec2 vShare;
out vec4 oColor;
uniform sampler2D uLight;
uniform sampler2D uTrees;
uniform sampler2D uTracks;
// Height and slope from 16 cells, so that no edge of a cell is seen.
vec3 surface(vec2 m) {
  vec2 g = (m + uLand.xy) / uLand.z, t = fract(g);
  ivec2 a = ivec2(floor(g));
  vec2 t2 = t * t, t3 = t2 * t, i = 1.0 - t;
  vec2 w[4], d[4];
  w[0] = i * i * i / 6.0;
  w[1] = (3.0 * t3 - 6.0 * t2 + 4.0) / 6.0;
  w[2] = (-3.0 * t3 + 3.0 * t2 + 3.0 * t + 1.0) / 6.0;
  w[3] = t3 / 6.0;
  d[0] = -i * i / 2.0;
  d[1] = (3.0 * t2 - 4.0 * t) / 2.0;
  d[2] = (-3.0 * t2 + 2.0 * t + 1.0) / 2.0;
  d[3] = t2 / 2.0;
  vec3 s = vec3(0.0);
  for (int y = 0; y < 4; y++)
    for (int x = 0; x < 4; x++) {
      float h = cellAt(a + ivec2(x - 1, y - 1));
      s += h * vec3(w[x].x * w[y].y, d[x].x * w[y].y, w[x].x * d[y].y);
    }
  return vec3(s.x, s.yz / uLand.z);
}
void main() {
  vec2 m = (vShare * 2.0 - 1.0) * uLand.xy;
  vec3 s = surface(m);
  float cover = texture(uTrees, vShare).r;
  float track = texture(uTracks, vShare).r;
  vec2 light = texture(uLight, vShare).rg;
  float n1 = noise(m / 34.0), n2 = noise(m / 9.0), n3 = noise(m / 2.6);
  float rough = mix(1.0, 0.2, track);
  vec2 slope = s.yz + rough * (vec2(n1, noise(m / 34.0 + 40.0)) - 0.5) * 0.16
                    + rough * (vec2(n2, noise(m / 9.0 + 17.0)) - 0.5) * 0.11
                    + rough * (vec2(n3, noise(m / 2.6 + 71.0)) - 0.5) * 0.06;
  float up = 1.0 / sqrt(1.0 + dot(slope, slope));
  float sun = max(0.0, (-slope.x * SUN.x - slope.y * SUN.z + SUN.y) * up) * light.r;
  // A ridge is a bit brighter and a gully a bit darker.
  float w = 24.0;
  float bend = (heightAt(m + vec2(w, 0)) + heightAt(m - vec2(w, 0)) + heightAt(m + vec2(0, w))
              + heightAt(m - vec2(0, w)) - 4.0 * s.x) / w;
  float g = 0.06 + sun * 1.1 + (light.g - 0.8) * 0.45 - clamp(bend * 0.3, -0.06, 0.12);
  g = clamp(g, 0.0, 1.0);
  vec3 color = mix(vec3(0.50, 0.625, 0.795), vec3(1.0, 0.992, 0.975), g);
  float steep = length(s.yz);
  float rock = smoothstep(0.92, 1.2, steep + (n1 - 0.5) * 0.45 + (n2 - 0.5) * 0.3 + (n3 - 0.5) * 0.2);
  rock *= 1.0 - 0.85 * track;
  color = mix(color, mix(vec3(0.27, 0.29, 0.33), vec3(0.63, 0.61, 0.60), g), rock * 0.8);
  vec3 wood = mix(vec3(0.17, 0.27, 0.33), vec3(0.42, 0.53, 0.57), g);
  color = mix(color, wood, cover * 0.72 * (0.8 + 0.4 * n2));
  // Lines of the grooming machine, one each 5 m, where the slope is not steep.
  float comb = track * (1.0 - smoothstep(0.45, 0.6, steep)) * (1.0 - cover);
  color -= comb * 0.014 * sin(dot(m, normalize(vec2(-s.z, s.y) + 1e-5)) * 1.2566);
  oColor = vec4(color, 1.0);
}`;

/** Baked one time: the shadow of each tree on the ground. */
export const SHADE_VS = `${HEAD}${LAND}
layout(location = 0) in vec4 iTree;
uniform float uTall;
out float vAlong;
void main() {
  vec2 way = -normalize(SUN.xz), side = vec2(-way.y, way.x);
  float len = uTall * iTree.z * 1.3;
  float along = gl_VertexID == 2 ? 1.0 : 0.0;
  float across = gl_VertexID == 2 ? 0.0 : (gl_VertexID == 0 ? -1.0 : 1.0);
  vAlong = along;
  vec2 m = iTree.xy + way * len * along + side * across * uTall * 0.22 * iTree.z;
  gl_Position = vec4(share(m) * 2.0 - 1.0, 0.0, 1.0);
}`;
export const SHADE_FS = `${HEAD}
in float vAlong;
out vec4 oColor;
void main() { oColor = vec4(mix(vec3(0.74, 0.81, 0.90), vec3(0.97), vAlong), 1.0); }`;

export const TERRAIN_VS = `${HEAD}${LAND}
uniform mat4 uView;
uniform ivec2 uGrid; // points in a row, and cells between two points
out vec2 vM;
void main() {
  ivec2 at = ivec2(gl_VertexID % uGrid.x, gl_VertexID / uGrid.x) * uGrid.y;
  at = min(at, textureSize(uHeights, 0) - 1);
  vM = vec2(at) * uLand.z - uLand.xy;
  gl_Position = uView * vec4(place(vM, cellAt(at)), 1.0);
}`;
export const TERRAIN_FS = `${HEAD}uniform vec4 uLand;${NOISE}${MIST_COLOR}${FADE}
in vec2 vM;
out vec4 oColor;
uniform sampler2D uGround;
uniform sampler2D uAreas;
uniform vec4 uShow;
uniform vec3 uLevels[4];
void main() {
  vec2 at = (vM + uLand.xy) / (2.0 * uLand.xy);
  vec3 color = texture(uGround, at).rgb;
  vec4 area = smoothstep(0.35, 0.65, texture(uAreas, at)) * uShow;
  float wave = dot(vM, vec2(0.7071)) / 34.0, soft = fwidth(wave);
  float line = abs(fract(wave) - 0.5);
  float hatch = 1.0 - smoothstep(0.05, 0.05 + soft * 1.4, line);
  for (int k = 0; k < 4; k++) {
    float a = k == 0 ? area.r : k == 1 ? area.g : k == 2 ? area.b : area.a;
    color = mix(color, uLevels[k], a * (0.09 + 0.34 * hatch));
  }
  oColor = vec4(veiled(color, vM), 1.0) * clear(vM);
}`;

/** A bank of mist around the foot of the land, because we do not know the land there.
 * It begins under the land that fades, sinks to the lowest height, and ends in the sky.
 * It has no vertices in memory: each instance is one row of cells. */
export const MIST_CELLS = 48;
export const MIST_VS = `${HEAD}${LAND}${FADE_SIZE}
uniform mat4 uView;
out vec2 vM;
// Small cells where the land fades, large ones along the middle.
float axis(int k, float side) {
  int n = min(k, ${MIST_CELLS} - k);
  float m = n < 8 ? -side - uWide * (1.0 - float(n) / 8.0)
          : n < 12 ? -side + uFade * float(n - 8) / 4.0
          : mix(-side + uFade, 0.0, float(n - 12) / ${(MIST_CELLS / 2 - 12).toFixed(1)});
  return k * 2 > ${MIST_CELLS} ? -m : m;
}
void main() {
  vM = vec2(axis(gl_VertexID / 2, uLand.x), axis(gl_InstanceID + gl_VertexID % 2, uLand.y));
  vec2 q = clamp(vM, -uLand.xy, uLand.xy);
  float h = heightAt(q);
  for (int k = 0; k < 4; k++)
    h = min(h, heightAt(clamp(q + 90.0 * vec2(k < 2 ? -1 : 1, k % 2 == 0 ? -1 : 1), -uLand.xy, uLand.xy)));
  vec2 left = uLand.xy - abs(q);
  float inside = min(left.x, left.y);
  float away = length(vM - q) / uWide;
  h = mix(h, 0.0, smoothstep(0.0, 0.5, away)) - 15.0 - 0.6 * inside;
  gl_Position = uView * vec4(place(vM, h), 1.0);
}`;
export const MIST_FS = `${HEAD}uniform vec4 uLand;${NOISE}${MIST_COLOR}${FADE_SIZE}
in vec2 vM;
out vec4 oColor;
void main() {
  vec2 out_ = abs(vM) - uLand.xy;
  if (max(out_.x, out_.y) < -uFade) discard;
  vec4 mist = mistAt(vM);
  float a = 1.0 - smoothstep(0.35, 1.0, length(max(out_, 0.0)) / uWide + 0.35 * (mist.a - 0.5));
  if (a < 0.01) discard;
  oColor = vec4(mist.rgb, 1.0) * a;
}`;
export const TREE_VS = `${HEAD}${LAND}${NOISE}${MIST_COLOR}${FADE}
layout(location = 0) in vec4 iTree; // x, y, size, a random number
layout(location = 1) in vec3 aCone; // angle, radius, height
uniform mat4 uView;
uniform float uTall;
uniform float uGrow;
uniform sampler2D uLight;
out vec4 vColor;
void main() {
  float turn = aCone.x + iTree.w * 6.2832;
  vec2 way = vec2(cos(turn), sin(turn));
  float size = uTall * iTree.z * uGrow;
  vec2 m = iTree.xy + way * aCone.y * size * 0.21;
  float sun = textureLod(uLight, share(iTree.xy), 0.0).r;
  float lit = 0.62 + 0.38 * max(0.0, dot(way, normalize(SUN.xz)) * 0.75 + 0.3) * (0.3 + 0.7 * sun);
  lit *= 0.88 + 0.2 * fract(iTree.w * 7.3);
  vec3 low = vec3(0.10, 0.215, 0.24), top = vec3(0.40, 0.53, 0.56);
  vec3 color = mix(low, top, aCone.z * (0.65 + 0.35 * sun)) * lit + 0.03;
  // Some snow lies on the branches.
  color = mix(color, vec3(0.90, 0.94, 0.98) * (0.72 + 0.28 * sun), 0.24 * aCone.z * fract(iTree.w * 3.7));
  // Many trees over each other hide more than one, so they go before the ground does.
  float a = clear(iTree.xy);
  vColor = vec4(veiled(color, iTree.xy), 1.0) * a * a;
  gl_Position = uView * vec4(place(m, heightAt(iTree.xy) - 2.0 + size * aCone.z), 1.0);
}`;
export const TREE_FS = `${HEAD}
in vec4 vColor;
out vec4 oColor;
void main() { oColor = vColor; }`;

/** A piece of a line, with round ends and the same width at each distance. */
export const LINE_VS = `${HEAD}${LAND}
layout(location = 0) in vec3 iFrom;
layout(location = 1) in vec3 iTo;
layout(location = 2) in vec4 iKind; // kind, number of the shape, meters along at both ends
uniform mat4 uView;
uniform vec2 uSize;
uniform float uPixel;
uniform float uHalo;
uniform float uNear;
uniform float uDeep; // how the depth grows with the distance
uniform float uChosen;
uniform float uScale;
uniform float uWidths[10];
uniform vec3 uColors[10];
uniform float uShown[10];
out vec2 vP;
flat out vec2 vA;
flat out vec2 vB;
flat out vec4 vColor;
flat out float vHalf;
flat out vec3 vDash;
void main() {
  int kind = int(iKind.x);
  vec4 a = uView * vec4(place(iFrom.xy, iFrom.z), 1.0);
  vec4 b = uView * vec4(place(iTo.xy, iTo.z), 1.0);
  float chosen = abs(iKind.y - uChosen) < 0.5 ? 1.0 : 0.0;
  if (uShown[kind] < 0.5 || a.w < uNear || b.w < uNear) {
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    return;
  }
  vA = (a.xy / a.w * 0.5 + 0.5) * uSize;
  vB = (b.xy / b.w * 0.5 + 0.5) * uSize;
  float wide = uWidths[kind] * uScale + chosen * 2.2;
  vHalf = (wide + uHalo * (kind == 5 ? 0.0 : 0.4 + 1.4 * uScale + chosen * 1.4)) * uPixel * 0.5;
  // From 6 on a route: way up, way down, and both again for a sketch. A sketch is white with a
  // colored edge, and the other lines are colored with a white edge.
  bool isSketch = kind > 7;
  int tint = kind > 5 ? 6 + int(iKind.y - ${f(ROUTE_NUMBER)} + 0.5) % ${ROUTE_COLORS.length} : kind;
  if (isSketch && uHalo > 0.5) vHalf += 0.6 * uPixel;
  float fade = uChosen >= 0.0 && chosen < 0.5 ? 0.45 : 1.0;
  vColor = vec4((uHalo > 0.5) != isSketch ? vec3(1.0) : uColors[tint], uHalo > 0.5 ? 0.92 * fade : fade);
  bool isDown = kind == 7 || kind == 9;
  bool isDashed = uHalo < 0.5 && (isDown || (kind == 3 && chosen < 0.5));
  vDash = vec3(isDashed ? 1.0 : 0.0, iKind.zw * min(1.0, uScale * uScale) * (isDown ? 0.6 : 1.0));
  vec2 along = vB - vA;
  float len = max(length(along), 1e-3);
  along /= len;
  vec2 across = vec2(-along.y, along.x);
  float end = float(gl_VertexID & 1), side = float(gl_VertexID >> 1) * 2.0 - 1.0;
  float room = vHalf + 1.0;
  vP = mix(vA - along * room, vB + along * room, end) + across * side * room;
  // The depth is that of a place nearer to the eye, so that the snow and the
  // trees next to a run do not eat its line. A ridge still hides it.
  vec4 mid = mix(a, b, end);
  float pull = 0.045 + mid.w * 0.006;
  float z = (mid.z - pull * uDeep) / (mid.w - pull);
  gl_Position = vec4(vP / uSize * 2.0 - 1.0, z, 1.0);
}`;
export const LINE_FS = `${HEAD}
in vec2 vP;
flat in vec2 vA;
flat in vec2 vB;
flat in vec4 vColor;
flat in float vHalf;
flat in vec3 vDash;
out vec4 oColor;
void main() {
  vec2 d = vB - vA;
  float t = clamp(dot(vP - vA, d) / max(dot(d, d), 1e-6), 0.0, 1.0);
  float a = clamp(vHalf + 0.5 - distance(vP, vA + d * t), 0.0, 1.0) * vColor.a;
  if (vDash.x > 0.5) {
    float m = mix(vDash.y, vDash.z, t), soft = max(fwidth(m), 1e-3);
    float on = abs(fract(m / 84.0) - 0.5) * 84.0;
    a *= 1.0 - smoothstep(27.0 - soft, 27.0 + soft, on);
  }
  if (a < 0.01) discard;
  oColor = vec4(vColor.rgb * a, a);
}`;
