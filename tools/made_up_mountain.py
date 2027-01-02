"""Draws web/src/assets/made-up-mountain.png. An invented mountain: no file, map or photo goes in.

The same call gives the same bytes, because the seed is fixed (about a minute on 8 cores):
    python3 tools/made_up_mountain.py web/src/assets/made-up-mountain.png 1000 900 0.33 3 1280 11
The numbers are WIDTH HEIGHT HORIZON SCALE GRID SEED. It is drawn SCALE times as large and brought
down with a cubic filter, and each color comes from soft fields, so no single pixel stands out.
"""

import math
import os
import pickle
import random
import struct
import sys
import tempfile
import zlib

OUT, W, H, HZ = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4])
S = int(sys.argv[5]) if len(sys.argv) > 5 else 3
N = int(sys.argv[6]) if len(sys.argv) > 6 else 1280
SEED = int(sys.argv[7]) if len(sys.argv) > 7 else 11
rnd = random.Random(SEED)
order = list(range(256))
rnd.shuffle(order)
order += order
turns = [(math.cos(k * math.pi / 32), math.sin(k * math.pi / 32)) for k in range(64)]


def noise(x, y):
    """Gradient noise, about -0.7 to 0.7. It is smooth and has no squares in it."""
    i, j = math.floor(x), math.floor(y)
    u, v = x - i, y - j
    i &= 255
    j &= 255
    p, q = order[i], order[i + 1]
    a, b = turns[order[p + j] & 63]
    c, d = turns[order[q + j] & 63]
    e, f = turns[order[p + j + 1] & 63]
    g, h = turns[order[q + j + 1] & 63]
    s, t = u * u * u * (u * (u * 6 - 15) + 10), v * v * v * (v * (v * 6 - 15) + 10)
    low = (a * u + b * v) * (1 - s) + (c * (u - 1) + d * v) * s
    high = (e * u + f * (v - 1)) * (1 - s) + (g * (u - 1) + h * (v - 1)) * s
    return low + (high - low) * t


def turned(k):  # each field lies at its own angle, so that no direction shows
    a = 0.6 + 1.13 * k
    return math.cos(a), math.sin(a), 17.3 * k + 3.1, 9.7 * k + 5.9


TURNED = [turned(k) for k in range(24)]


def field(k, cells, u, v):
    c, s, a, b = TURNED[k]
    return noise((u * c - v * s) * cells + a, (u * s + v * c) * cells + b)


def soft(a, b, x):
    t = min(1.0, max(0.0, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


def heights(y):
    v = y / N
    row = []
    for x in range(N):
        u = x / N
        u1 = u + 0.030 * field(0, 5, u, v) + 0.008 * field(1, 16, u, v)
        v1 = v + 0.030 * field(2, 5, u, v) + 0.008 * field(3, 16, u, v)
        amp, weight, total = 1.0, 1.0, 0.0
        for k, cells in enumerate((4.2, 8.7, 17.5, 35, 70, 140)):
            r = 1.55 * field(4 + k, cells, u1, v1)
            s = max(0.0, 1 - math.sqrt(r * r + 0.0009 * (1 + k)))
            s = s * s * weight
            total += s * amp
            weight = min(1, max(0, s * 1.6))
            amp *= 0.43
        ridge = math.exp(-(((v1 - 0.60) / 0.20) ** 2))
        lift = (
            0.66
            + 0.34 * math.exp(-(((u1 - 0.37) / 0.11) ** 2))
            + 0.24 * math.exp(-(((u1 - 0.66) / 0.12) ** 2))
        )
        row.append((0.075 * total + ridge * (0.42 + 0.40 * total) * lift) * N * 0.185)
    return row


def mix(a, b, t):
    return tuple(p + (q - p) * t for p, q in zip(a, b))


LIT, SHADE, ROCK, ROCKD, TREE, TREED = (
    (251, 252, 253),
    (163, 187, 208),
    (152, 154, 158),
    (92, 102, 114),
    (80, 104, 105),
    (38, 57, 64),
)
L = (-0.62, 0.38, 0.69)


def colors(y):
    row = []
    a, b, c = hm[max(0, y - 1)], hm[y], hm[min(N - 1, y + 1)]
    v = y / N
    for x in range(N):
        u = x / N
        dx = (b[min(N - 1, x + 1)] - b[max(0, x - 1)]) / 2
        dy = (c[x] - a[x]) / 2
        n = math.sqrt(dx * dx + dy * dy + 1)
        d = (-dx * L[0] - dy * L[1] + L[2]) / n
        light = soft(0.00, 0.95, d)
        steep = math.sqrt(dx * dx + dy * dy)
        high = b[x] / top
        rough = field(10, 22, u, v) + 0.55 * field(11, 47, u, v) + 0.3 * field(12, 101, u, v)
        rock = soft(1.08, 1.52, steep + 0.75 * rough) * 0.80
        color = mix(mix(SHADE, LIT, light), mix(ROCKD, ROCK, light), rock)
        wood = (
            field(13, 9, u, v)
            + 0.55 * field(14, 21, u, v)
            + 0.35 * field(15, 46, u, v)
            + 0.22 * field(16, 98, u, v)
        )
        cover = (
            soft(-0.035, 0.055, 0.47 + 0.30 * wood - high)
            * soft(1.50, 1.00, steep + 0.4 * rough)
            * soft(-0.42, -0.26, wood)
        )
        if cover > 0:
            crowns = (
                0.5
                + 0.75 * field(17, 150, u, v)
                + 0.6 * field(18, 290, u, v)
                + 0.45 * field(19, 450, u, v)
            )
            color = mix(
                color,
                mix(TREED, TREE, min(1, max(0, 0.62 * light + 0.55 * (crowns - 0.5) + 0.12))),
                0.95 * cover,
            )
        row.append(color)
    return row


WW, HH = W * S, H * S
cam_y, cam_h, focal = -0.34 * N, 0.0, WW * (1.5 if W < 900 else 1.25)
hz = HH * HZ
HAZE = (206, 221, 233)


def cubic(x):  # Mitchell and Netravali, 1/3 and 1/3
    x = abs(x)
    if x < 1:
        return (7 * x**3 - 12 * x * x + 16 / 3) / 6
    if x < 2:
        return (-7 / 3 * x**3 + 12 * x * x - 20 * x + 32 / 3) / 6
    return 0.0


def weights(size, big):
    out = []
    for i in range(size):
        mid = (i + 0.5) * S
        lo = math.ceil(mid - 2 * S - 0.5)
        w = []
        for j in range(lo, lo + 4 * S + 1):
            w.append((min(big - 1, max(0, j)), cubic((j + 0.5 - mid) / S)))
        total = sum(q for _, q in w)
        out.append([(j, q / total) for j, q in w if q])
    return out


down = weights(H, HH)


def column(sx):
    """One thin column, already brought down in height: (r, g, b, alpha), times alpha."""
    big = [None] * HH
    ybuf = HH
    z = 0.36 * N
    ray = (sx + 0.5 - WW / 2) / focal
    last = None
    while z < 1.4 * N and ybuf > 0:
        my = cam_y + z
        mx = N / 2 + ray * z
        if 0 <= my < N - 1 and 0 <= mx < N - 1:
            xi, yi = int(mx), int(my)
            fx, fy = mx - xi, my - yi
            a, b = hm[yi], hm[yi + 1]
            h = (a[xi] * (1 - fx) + a[xi + 1] * fx) * (1 - fy) + (
                b[xi] * (1 - fx) + b[xi + 1] * fx
            ) * fy
            yf = hz + (cam_h - h) * focal / z
            sy = max(0, math.ceil(yf - 0.5))
            if sy < ybuf:
                p, q, r, s = col[yi][xi], col[yi][xi + 1], col[yi + 1][xi], col[yi + 1][xi + 1]
                k1, k2, k3, k4 = (1 - fx) * (1 - fy), fx * (1 - fy), (1 - fx) * fy, fx * fy
                haze = 0.36 * soft(0.70, 1.40, z / N)
                k = 1 - haze
                c = tuple(
                    (e * k1 + f * k2 + g * k3 + i * k4) * k + w * haze
                    for e, f, g, i, w in zip(p, q, r, s, HAZE)
                )
                if last and last[0] - yf > 1e-6 and last[0] < ybuf + 1.5:
                    y0, c0 = last
                    for py in range(sy, ybuf):
                        t = min(1.0, max(0.0, (y0 - py - 0.5) / (y0 - yf)))
                        big[py] = tuple(m + (n - m) * t for m, n in zip(c0, c))
                else:
                    for py in range(sy, ybuf):
                        big[py] = c
                ybuf = sy
                last = yf, c
            elif yf > ybuf + 1.5:
                last = None
        z += 0.5
    out = []
    for w in down:
        r = g = b = al = 0.0
        for j, q in w:
            c = big[j]
            if c:
                r += c[0] * q
                g += c[1] * q
                b += c[2] * q
                al += q
        out.append((r, g, b, al))
    return out


across = weights(W, WW)


def final(y):
    row = []
    for w in across:
        r = g = b = al = 0.0
        for j, q in w:
            c = thin[j][y]
            r += c[0] * q
            g += c[1] * q
            b += c[2] * q
            al += c[3] * q
        if al < 0.004:
            row.append((0, 0, 0, 0))
            continue
        row.append(
            (*(min(255, max(0, round(v / al))) for v in (r, g, b)), min(255, round(al * 255)))
        )
    return row


def packed(rows):
    """Each row with the PNG filter that leaves the least."""
    out, before = [], bytes(W * 4)
    for row in rows:
        raw = bytes(v for px in row for v in px)
        left = bytes(4) + raw[:-4]
        corner = bytes(4) + before[:-4]
        best = None

        def paeth(a, b, c):
            p = a + b - c
            x, y, z = abs(p - a), abs(p - b), abs(p - c)
            return a if x <= y and x <= z else b if y <= z else c

        for kind, line in (
            (1, bytes((v - a) & 255 for v, a in zip(raw, left))),
            (2, bytes((v - b) & 255 for v, b in zip(raw, before))),
            (4, bytes((v - paeth(a, b, c)) & 255 for v, a, b, c in zip(raw, left, before, corner))),
        ):
            cost = sum(v if v < 128 else 256 - v for v in line)
            if best is None or cost < best[0]:
                best = cost, kind, line
        out.append(bytes([best[1]]) + best[2])
        before = raw
    return zlib.compress(b"".join(out), 9)


def chunk(t, d):
    return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))


def save(path, rows):
    open(path, "wb").write(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", packed(rows))
        + chunk(b"IEND", b"")
    )


def spread(work, count, hands=8):
    """Plain forks: a pool needs shared memory, and a sandbox may have none."""
    with tempfile.TemporaryDirectory() as folder:
        kids = []
        for k in range(hands):
            kid = os.fork()
            if not kid:
                with open(f"{folder}/{k}", "wb") as f:
                    pickle.dump([work(i) for i in range(k, count, hands)], f)
                os._exit(0)
            kids.append(kid)
        if any(os.waitpid(kid, 0)[1] for kid in kids):
            sys.exit("a part failed")
        out = [None] * count
        for k in range(hands):
            with open(f"{folder}/{k}", "rb") as f:
                out[k::hands] = pickle.load(f)
    return out


if __name__ == "__main__":
    hm = spread(heights, N)
    top = max(map(max, hm))
    cam_h = top * 1.10
    col = spread(colors, N)
    thin = spread(column, WW)
    rows = spread(final, H)
    save(OUT, rows)
    print(OUT, W, H, S)
