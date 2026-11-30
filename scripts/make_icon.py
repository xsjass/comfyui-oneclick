"""Generate assets/icon.ico and assets/icon.png with pure stdlib (no image deps)."""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

VIOLET = (124, 58, 237)
INDIGO = (79, 70, 229)
CYAN = (34, 211, 238)
WHITE = (255, 255, 255)


def mix(a, b, t):
    t = max(0.0, min(1.0, t))
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)


def grad3(t):
    if t < 0.5:
        return mix(VIOLET, INDIGO, t * 2)
    return mix(INDIGO, CYAN, (t - 0.5) * 2)


def rotate(x, y, ang):
    c = math.cos(ang)
    s = math.sin(ang)
    return (x * c - y * s, x * s + y * c)


def sparkle(x, y, cx, cy, radius, ang=-math.pi / 4):
    dx, dy = rotate(x - cx, y - cy, ang)
    t = (abs(dx) ** 0.6667 + abs(dy) ** 0.6667) ** 1.5
    if t > radius:
        return 0.0
    edge = max(radius * 0.12, 0.75)
    return max(0.0, min(1.0, (radius - t) / edge))


def render(size):
    px = []
    r_corner = size * 0.26
    cx, cy = size * 0.46, size * 0.52
    s_main = size * 0.30
    bx, by = size * 0.72, size * 0.26
    s_small = size * 0.10
    for y in range(size):
        row = []
        for x in range(size):
            dxr = min(x, size - 1 - x)
            dyr = min(y, size - 1 - y)
            alpha = 255
            if dxr < r_corner and dyr < r_corner:
                d = math.hypot(r_corner - dxr, r_corner - dyr)
                if d > r_corner:
                    row.append((0, 0, 0, 0))
                    continue
                if d > r_corner - 1.2:
                    alpha = int(255 * (r_corner - d) / 1.2)
            col = grad3((x + y) / (2 * (size - 1)))
            gd = math.hypot(x - cx, y - cy) / (size * 0.44)
            if gd < 1.0:
                col = mix(col, WHITE, 0.20 * (1.0 - gd))
            a = sparkle(x, y, cx, cy, s_main)
            if a > 0:
                col = mix(col, WHITE, a)
            a = sparkle(x, y, bx, by, s_small)
            if a > 0:
                col = mix(col, WHITE, a)
            row.append((int(col[0]), int(col[1]), int(col[2]), alpha))
        px.append(row)
    return px


def png_bytes(px):
    h = len(px)
    raw = b"".join(b"\x00" + b"".join(bytes(p) for p in row) for row in px)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", len(px[0]), h, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def bmp_entry(px):
    h = len(px)
    w = len(px[0])
    header = struct.pack("<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0, w * h * 4, 0, 0, 0, 0)
    data = b"".join(
        b"".join(bytes((p[2], p[1], p[0], p[3])) for p in row) for row in reversed(px)
    )
    mask_row = b"\x00" * (((w + 31) // 32) * 4)
    return header + data + mask_row * h


def write_ico(path, images):
    blobs = [png_bytes(px) if size == 256 else bmp_entry(px) for size, px in images]
    header = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    entries = b""
    for (size, _), blob in zip(images, blobs):
        entries += struct.pack(
            "<BBBBHHII", size if size < 256 else 0, 0, 0, 0, 1, 32, len(blob), offset
        )
        offset += len(blob)
    Path(path).write_bytes(header + entries + b"".join(blobs))


def main():
    out = Path(__file__).resolve().parent.parent / "assets"
    out.mkdir(exist_ok=True)
    images = [(s, render(s)) for s in (16, 32, 48, 256)]
    write_ico(out / "icon.ico", images)
    (out / "icon.png").write_bytes(png_bytes(images[-1][1]))
    print(f"icon.ico: {(out / 'icon.ico').stat().st_size} bytes")
    print(f"icon.png: {(out / 'icon.png').stat().st_size} bytes")


if __name__ == "__main__":
    main()
