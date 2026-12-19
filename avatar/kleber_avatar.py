"""Kleber avatar, test 4: Last Planegazer perspective/proportions.

Redrawn after analyzing the reference sprite (64x64, figure ~38x37 in
the bottom-right): diagonal NW->SE composition, oversized head in the
upper-left, huge gold pauldrons flanking the head (right one lower,
in perspective), foreshortened dark robe, pale tattered skirt, right
arm trailing down-right holding the black cube, one boot planted at
bottom-center and the other trailing to the right. Original 32x32
matrix, not a copy of the game sprite. Tibia conventions: black
outline at the background, light from the top-left, muted palette.

    python avatar/kleber_avatar.py            # kleber-32.png
    python avatar/kleber_avatar.py --preview  # + kleber-preview.png (512px)
"""

import struct
import sys
import zlib
from pathlib import Path

PALETTE = {
    ".": (0, 0, 0, 0),
    "K": (5, 5, 12, 255),        # outline
    "H": (211, 220, 235, 255),   # silver hair highlight
    "h": (165, 180, 205, 255),   # silver hair
    "j": (105, 122, 155, 255),   # hair shade
    "F": (238, 220, 201, 255),   # pale face / hands
    "f": (205, 170, 140, 255),   # face shade
    "E": (0, 200, 40, 255),      # glowing green eyes
    "M": (165, 10, 20, 255),     # mouth
    "G": (228, 171, 48, 255),    # gold light
    "g": (182, 127, 28, 255),    # gold mid
    "o": (90, 55, 10, 255),      # gold dark
    "O": (45, 28, 18, 255),      # pauldron spiral
    "R": (62, 46, 58, 255),      # dark robe
    "r": (38, 28, 40, 255),      # robe shade
    "S": (169, 167, 149, 255),   # pale skirt
    "s": (124, 122, 109, 255),   # skirt shade
    "d": (84, 82, 72, 255),      # skirt fold / hem shade
    "B": (110, 76, 50, 255),     # boots
    "b": (62, 42, 30, 255),      # boot shade
    "W": (235, 235, 230, 255),   # cuffs
    "C": (25, 25, 32, 255),      # black cube
    "c": (90, 200, 220, 255),    # cube glint
}

MATRIX = [
    "................................",
    "...........KKKKKK...............",
    ".........KKHHHHHHjK.............",
    "........KHHhhhhhhjjK............",
    ".......KHhhHHHHHjjjK............",
    ".......KhhKKFFFFKjjK............",
    "...KKK.KhhKFFFFFFKjjK...........",
    "..KGGGgKhKEEFFEEKjK.............",
    ".KGoOOgKhKFFFFFFKjjK.KKKKK......",
    ".KGoGogKhhFfFFfFKjjKKGGGGGgK....",
    "..KgggKKKhFFMMFFKjKKgOOOogGK....",
    "..KKKK.KhhKFFFFKjjKKgGgogogK....",
    ".......KFFKhKKKjKK.KgggggK......",
    ".......KFFKRRRRRrK..KKKKK.......",
    ".......KWWKRRRRRRrK.............",
    "........KKKRRRRRRrrK.KFFK.......",
    "...........KRRRRRRrrKKFFK.......",
    "..........KSSSSSSSssKKWWK.KKK...",
    ".........KSSsSSSSSSssK.KK.KCCK..",
    ".........KSSsSSsSSssdK...KCcCK..",
    "........KSSSSSSSSsssdK..KCCCK...",
    "........KSSsSSSSsSssdK...KKK....",
    "........KSSsSSsSSssdK...........",
    ".........KSSSSSSsssdKK..........",
    "..........KSsSSSssdK.KBBBK......",
    "..........KSSsSssdKKKBBBBBK.....",
    "...........KKsKKK...KbbbbK......",
    "............KBBBBK...KKKKK......",
    "...........KBBBBBBK.............",
    "...........KbbbbbbK.............",
    "...........KKKKKKKK.............",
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
