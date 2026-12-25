# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""A QR encoder, standard library only, for the one payload this build shows.

XZprv shows a Monero donation address, and a QR code is how a 95-character
address moves to a phone without a typo. The project ships with no dependencies,
so this module is the encoder rather than a wrapper around one.

The payload has one size, so this encodes byte mode at a single version and
error-correction level instead of carrying the whole specification's tables:

    version 5, level L: 37x37 modules, 134 codewords in one block
    (108 data, 26 error correction), 7 remainder bits, at most 106 payload bytes.

A longer payload raises ``ValueError``; nothing is ever truncated. The module
also writes the matrix out: half blocks for a terminal, and a grayscale PNG
through zlib, which is the only writer the standard library offers.
"""

from __future__ import annotations

import argparse
import struct
import zlib
from typing import Iterable, Sequence

VERSION = 5
ECC_LEVEL = "L"
SIZE = 17 + 4 * VERSION
DATA_CODEWORDS = 108
EC_CODEWORDS = 26
MAX_PAYLOAD = 106

_ECL_BITS = 0b01  # level L, per the format-information table
_MASK_COUNT = 8

# Alignment-pattern centres for version 5: the finders already occupy 6, and 30
# is the only centre left that does not collide with them.
_ALIGNMENT_CENTRES = (6, 30)


# -- GF(256) arithmetic, primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 -------


def _gf_mul(a: int, b: int) -> int:
    product = 0
    while b:
        if b & 1:
            product ^= a
        a <<= 1
        if a & 0x100:
            a ^= 0x11D
        b >>= 1
    return product


def _gf_pow2(exponent: int) -> int:
    value = 1
    for _ in range(exponent):
        value = _gf_mul(value, 2)
    return value


def _generator(degree: int) -> list[int]:
    """The Reed-Solomon generator polynomial, highest power first."""

    poly = [1]
    for i in range(degree):
        factor = _gf_pow2(i)
        nxt = [0] * (len(poly) + 1)
        for power, coefficient in enumerate(poly):
            nxt[power] ^= coefficient
            nxt[power + 1] ^= _gf_mul(coefficient, factor)
        poly = nxt
    return poly


def _remainder(data: Sequence[int], generator: Sequence[int]) -> list[int]:
    message = list(data) + [0] * (len(generator) - 1)
    for i in range(len(data)):
        factor = message[i]
        if factor:
            for j, coefficient in enumerate(generator):
                message[i + j] ^= _gf_mul(coefficient, factor)
    return message[len(data):]


# -- data codewords -----------------------------------------------------------


def _bits_of(value: int, width: int) -> list[int]:
    return [(value >> shift) & 1 for shift in range(width - 1, -1, -1)]


def codewords(payload: bytes) -> list[int]:
    """Byte mode, padded to the 108 data codewords of version 5 level L."""

    if len(payload) > MAX_PAYLOAD:
        raise ValueError(
            f"payload is {len(payload)} bytes; a version 5 level L code carries {MAX_PAYLOAD}"
        )

    bits: list[int] = _bits_of(0b0100, 4) + _bits_of(len(payload), 8)
    for byte in payload:
        bits += _bits_of(byte, 8)

    capacity = DATA_CODEWORDS * 8
    bits += [0] * min(4, capacity - len(bits))
    while len(bits) % 8:
        bits.append(0)

    words = [int("".join(str(bit) for bit in bits[i:i + 8]), 2) for i in range(0, len(bits), 8)]
    for index in range(DATA_CODEWORDS - len(words)):
        words.append(0xEC if index % 2 == 0 else 0x11)
    return words


# -- the matrix ---------------------------------------------------------------


class _Grid:
    """A module grid that remembers which modules are function patterns."""

    def __init__(self, size: int) -> None:
        self.size = size
        self.dark = [[False] * size for _ in range(size)]
        self.function = [[False] * size for _ in range(size)]

    def set(self, row: int, col: int, dark: bool, function: bool = True) -> None:
        if 0 <= row < self.size and 0 <= col < self.size:
            self.dark[row][col] = dark
            self.function[row][col] = function


def _place_finders(grid: _Grid) -> None:
    size = grid.size
    for top, left in ((0, 0), (0, size - 7), (size - 7, 0)):
        for row in range(-1, 8):
            for col in range(-1, 8):
                if not (0 <= top + row < size and 0 <= left + col < size):
                    continue
                inside = 0 <= row <= 6 and 0 <= col <= 6
                edge = row in (0, 6) or col in (0, 6)
                core = 2 <= row <= 4 and 2 <= col <= 4
                grid.set(top + row, left + col, inside and (edge or core))


def _place_alignment(grid: _Grid) -> None:
    for row_centre in _ALIGNMENT_CENTRES:
        for col_centre in _ALIGNMENT_CENTRES:
            # Skip the three centres that fall on a finder pattern.
            if (row_centre, col_centre) in ((6, 6), (6, 30), (30, 6)):
                continue
            for row in range(-2, 3):
                for col in range(-2, 3):
                    grid.set(
                        row_centre + row,
                        col_centre + col,
                        max(abs(row), abs(col)) != 1,
                    )


def _place_timing(grid: _Grid) -> None:
    for i in range(8, grid.size - 8):
        dark = i % 2 == 0
        grid.set(6, i, dark)
        grid.set(i, 6, dark)


def _place_format(grid: _Grid, mask: int) -> None:
    size = grid.size
    data = (_ECL_BITS << 3) | mask
    remainder = data
    for _ in range(10):
        remainder = (remainder << 1) ^ ((remainder >> 9) * 0x537)
    bits = ((data << 10) | remainder) ^ 0x5412

    def bit(index: int) -> bool:
        return (bits >> index) & 1 == 1

    for i in range(6):
        grid.set(i, 8, bit(i))
    grid.set(7, 8, bit(6))
    grid.set(8, 8, bit(7))
    grid.set(8, 7, bit(8))
    for i in range(9, 15):
        grid.set(8, 14 - i, bit(i))

    for i in range(8):
        grid.set(8, size - 1 - i, bit(i))
    for i in range(8, 15):
        grid.set(size - 15 + i, 8, bit(i))

    # The dark module, always set, next to the bottom-left format copy.
    grid.set(size - 8, 8, True)


def _mask_bit(mask: int, row: int, col: int) -> bool:
    if mask == 0:
        return (row + col) % 2 == 0
    if mask == 1:
        return row % 2 == 0
    if mask == 2:
        return col % 3 == 0
    if mask == 3:
        return (row + col) % 3 == 0
    if mask == 4:
        return (row // 2 + col // 3) % 2 == 0
    if mask == 5:
        return (row * col) % 2 + (row * col) % 3 == 0
    if mask == 6:
        return ((row * col) % 2 + (row * col) % 3) % 2 == 0
    return ((row + col) % 2 + (row * col) % 3) % 2 == 0


def _place_data(grid: _Grid, bits: Sequence[int], mask: int) -> None:
    size = grid.size
    index = 0
    right = size - 1
    while right >= 1:
        if right == 6:  # the vertical timing pattern is not a data column
            right = 5
        upward = ((right + 1) & 2) == 0
        for vert in range(size):
            for j in range(2):
                col = right - j
                row = (size - 1 - vert) if upward else vert
                if grid.function[row][col]:
                    continue
                dark = bits[index] == 1 if index < len(bits) else False
                index += 1
                grid.set(row, col, dark ^ _mask_bit(mask, row, col), function=False)
        right -= 2


def _penalty(matrix: Sequence[Sequence[bool]]) -> int:
    size = len(matrix)
    score = 0

    def runs(line: Sequence[bool]) -> int:
        total = 0
        run = 1
        for i in range(1, len(line)):
            if line[i] == line[i - 1]:
                run += 1
            else:
                if run >= 5:
                    total += 3 + (run - 5)
                run = 1
        if run >= 5:
            total += 3 + (run - 5)
        return total

    rows = [list(row) for row in matrix]
    cols = [[matrix[r][c] for r in range(size)] for c in range(size)]
    for line in rows + cols:
        score += runs(line)

    for r in range(size - 1):
        for c in range(size - 1):
            block = matrix[r][c]
            if (
                matrix[r][c + 1] == block
                and matrix[r + 1][c] == block
                and matrix[r + 1][c + 1] == block
            ):
                score += 3

    pattern = [True, False, True, True, True, False, True, False, False, False, False]
    for line in rows + cols:
        for start in range(size - 10):
            window = list(line[start:start + 11])
            if window == pattern or window == pattern[::-1]:
                score += 40

    dark = sum(1 for row in matrix for module in row if module)
    total = size * size
    percent = dark * 100 / total
    score += 10 * (abs(percent - 50) // 5)
    return score


def encode(payload: str | bytes) -> list[list[bool]]:
    """The module matrix for ``payload``, with the best mask already applied."""

    if isinstance(payload, str):
        payload = payload.encode("ascii")

    data = codewords(payload)
    stream = data + _remainder(data, _generator(EC_CODEWORDS))
    bits: list[int] = []
    for word in stream:
        bits += _bits_of(word, 8)

    best: tuple[int, list[list[bool]]] | None = None
    for mask in range(_MASK_COUNT):
        grid = _Grid(SIZE)
        _place_finders(grid)
        _place_alignment(grid)
        _place_timing(grid)
        _place_format(grid, mask)
        _place_data(grid, bits, mask)
        matrix = grid.dark
        score = _penalty(matrix)
        if best is None or score < best[0]:
            best = (score, matrix)
    assert best is not None
    return best[1]


# -- output -------------------------------------------------------------------

_HALF_BLOCK = {
    (True, True): "\u2588",    # full block
    (True, False): "\u2580",   # upper half
    (False, True): "\u2584",   # lower half
    (False, False): " ",
}


def _dark_at(matrix: Sequence[Sequence[bool]], row: int, col: int, quiet: int) -> bool:
    size = len(matrix)
    if row < 0 or col < 0 or row >= size or col >= size:
        return False
    return matrix[row][col]


def to_terminal(matrix: Sequence[Sequence[bool]], quiet: int = 4) -> str:
    """Half blocks, two modules per character, so the code stays roughly square."""

    size = len(matrix)
    lines = []
    for row in range(-quiet, size + quiet, 2):
        chars = []
        for col in range(-quiet, size + quiet):
            top = _dark_at(matrix, row, col, quiet)
            bottom = _dark_at(matrix, row + 1, col, quiet)
            chars.append(_HALF_BLOCK[(top, bottom)])
        lines.append("".join(chars).rstrip())
    return "\n".join(lines)


def png_bytes(matrix: Sequence[Sequence[bool]], scale: int = 8, quiet: int = 4) -> bytes:
    """A grayscale PNG, written by hand because the standard library has no encoder."""

    if scale < 1:
        raise ValueError("scale must be at least 1")
    size = len(matrix) + 2 * quiet
    width = size * scale

    raw = bytearray()
    for row in range(size):
        pixels = bytearray()
        for col in range(size):
            value = 0 if _dark_at(matrix, row - quiet, col - quiet, quiet) else 255
            pixels += bytes((value,)) * scale
        for _ in range(scale):
            raw.append(0)  # filter type 0, none
            raw += pixels

    def chunk(tag: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body))
            + tag
            + body
            + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, width, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def write_png(path: str, matrix: Sequence[Sequence[bool]], scale: int = 8, quiet: int = 4) -> int:
    data = png_bytes(matrix, scale=scale, quiet=quiet)
    with open(path, "wb") as handle:
        handle.write(data)
    return len(data)


def scale_type(value: str) -> int:
    """argparse type for --scale: whole pixels per module, at least one.

    Without this a `--scale 0` reached png_bytes, which raised ValueError out of
    a command that had already opened a wallet, so the user saw a traceback
    instead of a refusal.
    """

    try:
        number = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(
            f"{value!r} is not a whole number of pixels per module"
        ) from None
    if number < 1:
        raise argparse.ArgumentTypeError("a QR code needs at least one pixel per module")
    return number


def describe(matrix: Iterable[Sequence[bool]]) -> dict:
    matrix = list(matrix)
    return {
        "version": VERSION,
        "ecc_level": ECC_LEVEL,
        "size": len(matrix),
        "dark_modules": sum(1 for row in matrix for module in row if module),
    }
