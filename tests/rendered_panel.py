"""Check actual VICE screen pixels, not merely sprite RAM or a mockup.
Uses the indexed, unfiltered PNG emitted by vice.make_png.
"""

import struct, zlib
from pathlib import Path


def verify(path, art, release=False):
    b = Path(path).read_bytes()
    pos = 8
    chunks = []
    while pos < len(b):
        n, t = struct.unpack_from(">I4s", b, pos)
        data = b[pos + 8 : pos + 8 + n]
        pos += 12 + n
        if t == b"IHDR":
            w, h, depth, kind, *_ = struct.unpack(">IIBBBBB", data)
        if t == b"IDAT":
            chunks.append(data)
    assert depth == 8 and kind == 3, "Screenshot is not indexed VICE data"
    raw = zlib.decompress(b"".join(chunks))
    assert len(raw) == h * (w + 1)
    rows = [raw[y * (w + 1) + 1 : (y + 1) * (w + 1)] for y in range(h)]
    assert all(raw[y * (w + 1)] == 0 for y in range(h))
    # Decode actual sprite bytes to VIC palette indices and physical size.
    palette = {1: 0, 2: 1, 3: 7}
    expected = []
    for y in range(21):
        row = art[3 * y : 3 * y + 3] + art[64 + 3 * y : 64 + 3 * y + 3]
        line = bytes(
            palette[(v >> shift) & 3] for v in row for shift in (6, 4, 2, 0) for _ in range(4)
        )
        expected.extend([line, line])
    for y in range(h - 42 + 1):
        x = rows[y].find(expected[0])
        while x >= 0:
            if all(
                rows[y + j][x : x + 96] == expected[j]
                for j in range(42)
                if release or not 32 <= j < 38
            ):
                return {"x": x, "y": y, "width": 96, "height": 42, "pixels_verified": "PASS"}
            x = rows[y].find(expected[0], x + 1)
    raise AssertionError(
        "Actual VICE screenshot does not contain the complete, legible 96x42 panel"
    )
