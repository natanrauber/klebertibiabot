"""Kleber avatar, option 1 (test): robot knight.

The artwork is a 32x32 matrix. Each character is a palette key;
``render`` replaces every value with its color and writes a PNG.
Stdlib only, so it runs anywhere the bot does:

    python avatar/kleber_avatar.py            # kleber-32.png
    python avatar/kleber_avatar.py --preview  # + kleber-preview.png (512px)
"""

import struct
import sys
import zlib
from pathlib import Path

PALETTE = {
    ".": (0, 0, 0, 0),        # transparent
    "K": (26, 28, 44, 255),   # outline
    "S": (192, 203, 220, 255),  # steel light
    "s": (139, 155, 180, 255),  # steel mid
    "D": (90, 105, 136, 255),   # steel dark
    "W": (244, 244, 244, 255),  # highlight
    "F": (38, 43, 68, 255),     # face / visor
    "E": (115, 239, 247, 255),  # eye glow
    "Y": (255, 205, 117, 255),  # gold
    "y": (239, 125, 87, 255),   # gold shade
    "R": (177, 62, 83, 255),    # plume red
    "r": (125, 44, 63, 255),    # plume shade
    "B": (59, 93, 201, 255),    # tunic blue
}

MATRIX = [
    "...............KK...............",
    "..............KrrK..............",
    ".............KYrrRK.............",
    "............KYRrrRRK............",
    ".............KRrrRK.............",
    "..........KKKSSSSSsKKK..........",
    "........KKSSSSSSSSSSssKK........",
    ".......KSSSSSSSSSSSSSsssK.......",
    "......KSSSSSSSSYYSSSSSsssK......",
    "......KYKYYYKYYRRYYKYYYKYK......",
    "......KyyyyyyyyRRyyyyyyyyK......",
    "......KSSSDDDDDDDDDDDDsssK......",
    "......KSDsFFFFFFFFFFFFsDsK......",
    "......KSDsFFWEFFFFWEFFsDsK......",
    "......KSDsFFEEFFFFEEFFsDsK......",
    "......KSDsFFFFFFFFFFFFsDsK......",
    ".......KDsFFFEFFFFEFFFsDK.......",
    ".......KDsFFFFEEEEFFFFsDK.......",
    "........KSDDDDDDDDDDDDsK........",
    ".........KKSSSSYYSSssKK.........",
    "...........KKSSYYssKK...........",
    ".............KDDDDK.............",
    ".....KKKKKKKKBBBBBBKKKKKKKK.....",
    "....KSSSSRrBBBBBBBBBBrRSSSSK....",
    "...KSSSSsRrBBBBYYBBBBrRsSSSSK...",
    "...KSSSSsRrBBBYYYYBBBrRsSSSSK...",
    "...KSSSSsRrBBYYRRYYBBrRsSSSSK...",
    "....KSSSSRrBBBYYYYBBBrRSSSSK....",
    "....KSSSSRrBBBBYYBBBBrRSSSSK....",
    ".....KSSSRrBBBBBBBBBBrRSSSK.....",
    ".....KSSSRrBBBBBBBBBBrRSSSK.....",
    ".....KKKKKKKKKKKKKKKKKKKKKK.....",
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
