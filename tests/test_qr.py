# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The QR encoder, held to an independent implementation's output.

The matrix hash below was produced on 2026-12-15 by this module and then
compared, module for module, against two independent encoders on the same
payload, version 5 and level L:

* ``qrcode`` 8.x: identical for all eight masks, and the penalty scores it
  assigns to each mask are the ones this module computes;
* ``segno`` 1.6.6: identical apart from one extra zero pad codeword, which segno
  emits where the standard (and Nayuki's reference encoder) start the 0xEC/0x11
  padding immediately. The payload, and every data codeword before the padding,
  matched byte for byte.

The rendered PNG was then read back by ``zxing-cpp``, which returned the address
exactly. If any of that stops being true, this test's hash is the first thing to
change, and it should only change with a new round of that comparison.
"""

import hashlib
import struct
import unittest
import zlib
from pathlib import Path

from xzprv import qr

ADDRESS = (
    "888tNkZrPN6JsEgekjMnABU4TBzc2Dt29EPAvkRxbANsAnjyPbb3iQ1YBRk1UXcdRsiKc9dhwMVgN5S9cQUiyoogDavup3H"
)
MATRIX_SHA256 = "4e08a1c9fac0e792679d7e4ca8011f5bf6d450b2f2fbfa12cb6e8a5541d2f42e"


def matrix_digest(matrix) -> str:
    rows = "".join("".join("1" if module else "0" for module in row) for row in matrix)
    return hashlib.sha256(rows.encode()).hexdigest()


def read_png_modules(data: bytes, scale: int, quiet: int) -> list[list[bool]]:
    """Undo the writer: parse the PNG with zlib and turn the pixels back into modules."""

    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    offset = 8
    width = height = None
    idat = b""
    while offset < len(data):
        length = struct.unpack(">I", data[offset:offset + 4])[0]
        tag = data[offset + 4:offset + 8]
        body = data[offset + 8:offset + 8 + length]
        crc = struct.unpack(">I", data[offset + 8 + length:offset + 12 + length])[0]
        assert crc == zlib.crc32(tag + body) & 0xFFFFFFFF, f"bad CRC on {tag!r}"
        if tag == b"IHDR":
            width, height, depth, colour, _, _, _ = struct.unpack(">IIBBBBB", body)
            assert (depth, colour) == (8, 0), "expected an 8-bit grayscale PNG"
        elif tag == b"IDAT":
            idat += body
        offset += 12 + length

    raw = zlib.decompress(idat)
    stride = width + 1
    pixels = []
    for row in range(height):
        line = raw[row * stride:(row + 1) * stride]
        assert line[0] == 0, "expected filter type 0"
        pixels.append(line[1:])

    modules = width // scale - 2 * quiet
    matrix = []
    for row in range(modules):
        values = []
        for col in range(modules):
            value = pixels[row * scale + quiet * scale][col * scale + quiet * scale]
            values.append(value == 0)
        matrix.append(values)
    return matrix


class EncoderTests(unittest.TestCase):
    def test_the_address_encodes_to_the_verified_matrix(self) -> None:
        self.assertEqual(matrix_digest(qr.encode(ADDRESS)), MATRIX_SHA256)

    def test_the_matrix_is_a_version_5_symbol(self) -> None:
        matrix = qr.encode(ADDRESS)
        self.assertEqual(len(matrix), 37)
        self.assertTrue(all(len(row) == 37 for row in matrix))

    def test_the_data_codewords_start_with_the_byte_mode_header(self) -> None:
        words = qr.codewords(ADDRESS.encode("ascii"))
        self.assertEqual(len(words), qr.DATA_CODEWORDS)
        # 0100 (byte mode), then the 8-bit length 95 = 01011111.
        self.assertEqual(words[:3], [0x45, 0xF3, 0x83])
        # 97 codewords carry the mode header, the length, the payload and the
        # terminator; the remaining eleven are the alternating pad codewords.
        self.assertEqual(words[97:99], [0xEC, 0x11])
        self.assertEqual(words[97:], [0xEC, 0x11] * 5 + [0xEC])

    def test_the_three_finders_are_where_a_scanner_looks_for_them(self) -> None:
        matrix = qr.encode(ADDRESS)
        size = len(matrix)
        for top, left in ((0, 0), (0, size - 7), (size - 7, 0)):
            with self.subTest(corner=(top, left)):
                for row in range(7):
                    for col in range(7):
                        edge = row in (0, 6) or col in (0, 6)
                        core = 2 <= row <= 4 and 2 <= col <= 4
                        self.assertEqual(matrix[top + row][left + col], edge or core)

    def test_the_timing_patterns_alternate(self) -> None:
        matrix = qr.encode(ADDRESS)
        for i in range(8, len(matrix) - 8):
            self.assertEqual(matrix[6][i], i % 2 == 0)
            self.assertEqual(matrix[i][6], i % 2 == 0)

    def test_a_payload_that_does_not_fit_is_refused_not_truncated(self) -> None:
        with self.assertRaises(ValueError):
            qr.encode(b"x" * (qr.MAX_PAYLOAD + 1))
        self.assertEqual(len(qr.codewords(b"x" * qr.MAX_PAYLOAD)), qr.DATA_CODEWORDS)


class RenderingTests(unittest.TestCase):
    def test_the_terminal_rendering_has_a_quiet_zone(self) -> None:
        lines = qr.to_terminal(qr.encode(ADDRESS), quiet=4).splitlines()
        # Two blank character lines at the top, one at the bottom: the bottom
        # quiet zone is an odd number of modules, so its last line still carries
        # the final row of the symbol.
        self.assertTrue(all(not line.strip() for line in lines[:2]), lines[:2])
        self.assertEqual(lines[-1].strip(), "")
        self.assertEqual({len(line.rstrip()) for line in lines[:1]}, {0})
        self.assertLessEqual(max(len(line) for line in lines), 37 + 2 * 4)

    def test_the_png_round_trips_back_to_the_matrix(self) -> None:
        matrix = qr.encode(ADDRESS)
        data = qr.png_bytes(matrix, scale=4, quiet=4)
        self.assertEqual(read_png_modules(data, scale=4, quiet=4), matrix)

    def test_the_png_is_square_with_the_quiet_zone_included(self) -> None:
        data = qr.png_bytes(qr.encode(ADDRESS), scale=8, quiet=4)
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual(width, height)
        self.assertEqual(width, (37 + 8) * 8)

    def test_a_scale_below_one_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            qr.png_bytes(qr.encode(ADDRESS), scale=0)

    def test_write_png_reports_the_bytes_it_wrote(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "qr.png"
            written = qr.write_png(str(path), qr.encode(ADDRESS))
            self.assertEqual(written, path.stat().st_size)
            self.assertEqual(path.read_bytes(), qr.png_bytes(qr.encode(ADDRESS)))


if __name__ == "__main__":
    unittest.main()
