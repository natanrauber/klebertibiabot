"""Kleber avatar, test 2: Tibia-style golem knight.

Style notes (from Tibia creature/item sprites): 32x32 tile, 1-bit
transparency, pure-black outline wherever the sprite touches the
background, light source fixed at the top-left (highlights upper-left,
shadows lower-right, no pillow shading), muted earthy palette with
3-4 shades per material, and an asymmetric oblique pose (height
leaning up-left, shield low-left, sword raised right). Kleber reads
as a mago-mechanical golem -- riveted steel, brass, leather, wooden
shield -- rather than a modern robot.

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
    ".": (0, 0, 0, 0),          # transparent
    "K": (0, 0, 0, 255),        # outline (black at background)
    "W": (216, 221, 226, 255),  # steel highlight
    "S": (174, 184, 192, 255),  # steel light
    "s": (125, 136, 148, 255),  # steel mid
    "D": (76, 86, 95, 255),     # steel dark
    "d": (50, 58, 66, 255),     # steel shadow / ground shadow
    "F": (46, 42, 38, 255),     # dark iron face
    "E": (255, 181, 46, 255),   # amber glow (eyes, antenna orb)
    "e": (255, 224, 138, 255),  # amber hot spot
    "G": (217, 164, 65, 255),   # brass light
    "g": (138, 90, 30, 255),    # brass dark
    "R": (142, 47, 43, 255),    # tabard red
    "r": (92, 29, 32, 255),     # tabard shade
    "L": (122, 74, 43, 255),    # leather
    "l": (78, 46, 26, 255),     # leather dark
    "B": (154, 106, 63, 255),   # shield wood light
    "b": (101, 67, 33, 255),    # shield wood dark
}

MATRIX = [
    "..KK............................",
    ".KEEK...........................",
    ".KEeKK..........................",
    "..KKKK....KKK.........K.........",
    ".....KKKKWWSSSK......KWK........",
    ".....KKKKWWSSSSSSsK.KWSsK.......",
    ".......KWSSSSSSSSSsKKWSsK.......",
    "......KSSSSSSSSSSSSsKWSsK.......",
    "......KSsGGGGGGGGGGsKWSsK.......",
    ".....KSsKFFFFFFFFFFKdKWSsK......",
    ".....KSSKFFEEEFEEEFFKdWSsK......",
    ".....KSsKFFFFFFFFFFFKdWSsK......",
    "......KsKFFFFFFFFFFKdKWSsK......",
    "......KSsKFFKFKFKFFKdKWSsK......",
    ".......KSSsKKKKKKKdKKWSsK.......",
    "....KKKKKSSSSSSSSSSddKWSsK......",
    "..KKSSSSKSSSSSSSSSSddKKGGGKK....",
    ".KSBBBBsKSSsRRRRsDDdKLLKlK......",
    ".KSBBGGbsKSsRRGRRsDdKLLKlK......",
    "KSBBBGGbKSsRGGGRsDdKKKKgK.......",
    "KSBBBBbKSsSRRGRRsDDdK...........",
    ".KSBBBbKSSSSsRRsDDDdK...........",
    ".KsbBBbKSsSSSSSSDDdKK...........",
    "..KsbbbKSSsSSSSDDDdKLlK.........",
    "...KKKKKSsLLLLLLlDDKKK..........",
    "........KSSsKKKKKKdK............",
    ".......KDDDK....KddK............",
    "......KDDDDK....KddK............",
    ".....KLLLLLK...KlllK............",
    "....KLLLLLLK..KllllK............",
    "...KKKKKKKKK..KKKKKKK...........",
    "....dddddddddddddddd............",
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
