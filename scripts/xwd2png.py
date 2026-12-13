# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

#!/usr/bin/env python3
"""Convert an XWD dump (``xwd -root``) into a PNG.

The screenshot path in this project deliberately does not ask the GTK process to
read its own pixels: on this cairo build that aborts the process. Instead the X
server dumps the root window with ``xwd`` and this script converts the dump, so
the UI keeps running while it is being photographed.
"""

from __future__ import annotations

import struct
import sys

from PIL import Image

HEADER_FIELDS = 25


def read_xwd(path: str) -> tuple[int, int, int, int, bytes, int]:
    with open(path, "rb") as handle:
        raw = handle.read()
    header = struct.unpack(">25I", raw[: HEADER_FIELDS * 4])
    header_size = header[0]
    width, height = header[4], header[5]
    bits_per_pixel = header[11]
    bytes_per_line = header[12]
    ncolors = header[19]
    pixel_start = header_size + ncolors * 12
    return width, height, bits_per_pixel, bytes_per_line, raw[pixel_start:], ncolors


def convert(path: str, target: str) -> None:
    width, height, bits, stride, pixels, _ = read_xwd(path)
    if bits not in (24, 32):
        raise SystemExit(f"unsupported bits_per_pixel {bits}")
    step = bits // 8
    image = Image.new("RGB", (width, height))
    rows = []
    for y in range(height):
        row = pixels[y * stride : y * stride + width * step]
        rows.append(row)
    # XWD stores BGRX on little-endian TrueColor visuals.
    data = b"".join(bytes((row[x + 2], row[x + 1], row[x])) for row in rows for x in range(0, width * step, step))
    image.frombytes(data)
    image.save(target, "PNG")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: xwd2png.py INPUT.xwd OUTPUT.png")
    convert(sys.argv[1], sys.argv[2])
