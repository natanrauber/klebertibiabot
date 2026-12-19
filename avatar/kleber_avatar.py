"""Kleber avatar, test 5: soft plush style (like Muse's avatar, not a copy).

Same visual language as Muse's default avatar -- rounded plush body,
smooth inset face, dot eyes, tiny smile, blush -- but Kleber's own
identity: dusty blue-grey fur instead of cream, an amber antenna orb
and a small amber chest emblem (the bot's status light). Drawn as a
32x32 matrix of palette values, rendered by replacing each value
with its color. No image model, stdlib only.

    python avatar/kleber_avatar.py            # kleber-32.png
    python avatar/kleber_avatar.py --preview  # + kleber-preview.png (512px)
"""

import struct
import sys
import zlib
from pathlib import Path

PALETTE = {
    ".": (0, 0, 0, 0),
    "L": (174, 196, 210, 255),   # fur highlight
    "M": (122, 150, 171, 255),   # fur
    "S": (90, 114, 136, 255),    # fur shade
    "F": (255, 240, 218, 255),   # face
    "P": (246, 174, 160, 255),   # blush
    "E": (28, 32, 42, 255),      # eyes / smile
    "W": (255, 255, 255, 255),   # glint
    "A": (255, 183, 77, 255),    # amber orb / emblem
}

MATRIX = [
    "...............AA...............",
    "..............AAAA..............",
    "...............SS...............",
    "...........MLLLLLLLLS...........",
    ".........LMMMMMMMMMMMMS.........",
    "........LMMMMMMMMMMMMMMS........",
    "........LMMMMFFFFFFMMMMS........",
    "........LMMFFFFFFFFFFMMS........",
    ".......LMMFFEEFFFFEEFFMMS.......",
    ".......LMMFFEEFFFFEEFFMMS.......",
    ".......LMMPPFFFFFFFFPPMMS.......",
    ".......LMMPFFFEFFEFFFPMMS.......",
    ".......LMMMFFFFEEFFFFMMMS.......",
    ".......LMMMMMFFFFFFMMMMMS.......",
    "......LMMMMMMMMMMMMMMMMMMS......",
    ".....MMMMMMMMMMMMMMMMMMMMMS.....",
    "....MMMMSMMMMMMMMMMMMMMSMMMS....",
    "....MMMMSMMMMMMMMMMMMMMSMMMS....",
    "....MMMMSMMMMMMAAMMMMMMSMMMS....",
    "....MMMMSMMMMMAAAAMMMMMSMMMS....",
    "....MMMMSMMMMMMAAMMMMMMSMMMS....",
    ".....MMMMMMMMMMMMMMMMMMMMMS.....",
    ".....MMMMMMMMMMMMMMMMMMMMMS.....",
    "........MMMMMMMMMMMMMMMS........",
    "........MMMMMMMMMMMMMMMS........",
    ".........MMMMMMMMMMMMMS.........",
    ".........MMMMMMMMMMMMMS.........",
    ".........MMMMMMMMMMMMMS.........",
    "........MMMMMMM..MMMMMMS........",
    "........MMMMMMM..MMMMMMS........",
    "........SSSSSSS..SSSSSSS........",
    "................................",
]


def _chunk(kind, data):
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))


def render(scale=1):
    """Return PNG bytes of the matrix, each pixel scaled by ``scale``."""
    assert len(MATRIX) == 32 and all(len(row) == 32 for row in MATRIX)
    raw = b""
    for row in MATRIX:
        line = b"".join(bytes(PALETTE[ch]) * scale for ch in row)
        raw += (b"\x00" + line) * scale
    ihdr = struct.pack(">IIBBBBB", 32 * scale, 32 * scale, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(raw)) + _chunk(b"IEND", b""))


if __name__ == "__main__":
    here = Path(__file__).parent
    (here / "kleber-32.png").write_bytes(render())
    if "--preview" in sys.argv:
        (here / "kleber-preview.png").write_bytes(render(scale=16))
    print("wrote kleber-32.png" + (" + kleber-preview.png" if "--preview" in sys.argv else ""))
