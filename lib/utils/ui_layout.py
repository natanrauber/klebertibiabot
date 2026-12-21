"""Free-space computation for sizing the bot window beside Tibia.

Pure geometry, no Win32/Tk imports, so it is unit-testable anywhere.
Rects are (x, y, width, height) in virtual-screen coordinates.

Natan's setup (2026-12-12): monitor 1366x768 at (0, 0), taskbar
hidden, Tibia client area 1020x736 at (1, 31) -- the smallest
allowed Tibia window width. The free space is the right strip,
roughly x=1021..1366, full height. The bot window should fill
that strip exactly so the screen is perfectly split between the
Tibia window and the bot.
"""

from typing import NamedTuple, Optional


class Rect(NamedTuple):
    x: int
    y: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.x + self.width

    @property
    def bottom(self) -> int:
        return self.y + self.height

    @property
    def area(self) -> int:
        return max(0, self.width) * max(0, self.height)


# A strip narrower/shorter than this cannot host the bot controls
# (dropdowns + checkboxes) without clipping, so it is not usable.
MIN_STRIP_WIDTH = 260
MIN_STRIP_HEIGHT = 320


def free_strip(monitor: Rect, tibia: Optional[Rect]) -> Optional[Rect]:
    """Largest usable strip of `monitor` not covered by `tibia`.

    Candidates are the full-height strips left/right of the Tibia
    window and the full-width strips above/below it. Returns None
    when the Tibia window is unknown or covers (nearly) the whole
    monitor -- the caller then keeps the default geometry.
    """
    if tibia is None or monitor.width <= 0 or monitor.height <= 0:
        return None

    candidates = [
        # Right of Tibia, full monitor height (Natan's layout).
        Rect(
            tibia.right,
            monitor.y,
            monitor.right - tibia.right,
            monitor.height,
        ),
        # Left of Tibia, full monitor height.
        Rect(monitor.x, monitor.y, tibia.x - monitor.x, monitor.height),
        # Below Tibia, full monitor width.
        Rect(
            monitor.x,
            tibia.bottom,
            monitor.width,
            monitor.bottom - tibia.bottom,
        ),
        # Above Tibia, full monitor width.
        Rect(monitor.x, monitor.y, monitor.width, tibia.y - monitor.y),
    ]
    usable = [
        r
        for r in candidates
        if r.width >= MIN_STRIP_WIDTH and r.height >= MIN_STRIP_HEIGHT
    ]
    if not usable:
        return None
    return max(usable, key=lambda r: r.area)


def expand_client_to_window(client: Rect) -> Rect:
    """Estimate the window rect from the client rect.

    Fallback for when only the client area is known: standard
    Windows frame is ~1px on the sides/bottom and the title bar
    accounts for the rest of the top offset. With the client at
    (1, 31) sized 1020x736 this estimates the window as
    (0, 0, 1022, 768) -- flush with the monitor edges, which is
    exactly how the smallest Tibia window sits on a 1366x768
    screen. Only used when GetWindowRect is unavailable.
    """
    return Rect(
        client.x - 1,
        0 if client.y <= 40 else client.y - 31,
        client.width + 2,
        client.height + client.y + 1
        if client.y <= 40
        else client.height + 32,
    )
