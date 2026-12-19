"""Kleber avatar, test 3: Last Planegazer-inspired Tibia sprite.

Original 32x32 matrix (not a copy of the game sprite), borrowing the
Planegazer read: long silver hair framing a pale face, glowing green
eyes, oversized ornate gold pauldrons, dark robe, pale tattered skirt,
brown boots, and a small black cube in hand. Tibia conventions: pure
black outline at the background, light from the top-left, muted palette.

    python avatar/kleber_avatar.py            # kleber-32.png
    python avatar/kleber_avatar.py --preview  # + kleber-preview.png (512px)
"""

import struct
import sys
import zlib
from pathlib import Path

PALETTE = {
    ".": (0, 0, 0, 0),
    "K": (0, 0, 0, 255),
    "H": (205, 216, 232, 255),  # silver hair highlight
    "h": (150, 165, 190, 255),  # silver hair
    "j": (96, 110, 138, 255),   # hair shade
    "F": (232, 205, 180, 255),  # pale face
    "f": (196, 160, 132, 255),  # face shade
    "E": (40, 230, 70, 255),    # glowing green eyes
    "M": (165, 45, 45, 255),    # mouth
    "G": (228, 171, 48, 255),   # gold light
    "g": (150, 100, 28, 255),   # gold mid
    "o": (84, 55, 18, 255),     # gold dark / ornament
    "R": (58, 42, 52, 255),     # dark robe
    "r": (34, 26, 36, 255),     # robe shade
    "S": (169, 167, 149, 255),  # pale skirt
    "s": (124, 122, 109, 255),  # skirt shade
    "B": (110, 76, 50, 255),    # boots / belt
    "b": (62, 42, 30, 255),     # boot shade
    "C": (28, 28, 34, 255),     # black cube
    "c": (90, 200, 220, 255),   # cube glint
}

MATRIX = [
    "................................",
    "...........KKKKKK...............",
    ".........KKHHHHHHKK.............",
    "........KHHhhhhhhjjK............",
    ".......KHhhKKKKKKjjjK...........",
    ".......KhhKFFFFFFKjjK...........",
    "......KhhKFFFFFFFFKjjK..........",
    "......KhKFFEEFFEEFFKjK..........",
    "......KhhKFFFFFFFFKjjK..........",
    "......KhhKFFFffFFFKjjK..........",
    ".......KhKFFFMMFFKjK............",
    ".......KhhKFFffFFKjjK...........",
    "...KKKKKhKKKKKKKKjKKKKK.........",
    "..KGGGggKRRRRRRRRrKggGGGK.......",
    ".KGGooGgKRRRRRRRrrKgGooGGK......",
    ".KGooGGgKRRGGRRRrrKgGGooGK......",
    "..KggggKKRRRRRRrrKKggggK........",
    "...KKKK.KRRBBBBrrK.KKKKK........",
    "........KRRRRRRrrK..KCCK........",
    ".......KSSSSSSSSssK.KCcCK.......",
    "......KSSsSSSSSSssKKKCCK........",
    "......KSSsSSsSSSssK.KKK.........",
    ".....KSSsSSSSsSSssK.............",
    ".....KSsSSSSsSSsSsK.............",
    "......KSSsSSsSSssK..............",
    ".......KsSSsSSssK...............",
    "........KKsKsKKK................",
    ".........KBBBK.KbbK.............",
    "........KBBBBK.KbbbK............",
    ".......KbbbbbK.KbbbbK...........",
    "......KKKKKKKK.KKKKKKK..........",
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
