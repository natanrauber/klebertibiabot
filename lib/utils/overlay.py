"""Computer-vision overlay: draw bounding boxes + labels over the Tibia
client, in the style of object-detection overlays (coloured box + text
label per region). It highlights what the bot already detects: the GameUI
regions (game window, battle window, health bar, stats window, map, ring
slot, containers) and the current combat state (TARGET / ATTACKING marker
in the battle window).

SAFETY — BattlEye (official Tibia.com servers run BattlEye):
This overlay NEVER injects into, hooks, subclasses, or reads memory of
the Tibia process. No ReadProcessMemory, no DLL injection, no hooks, no
interaction with the game process at all. It only reads screen pixels
(the same pyautogui screenshots the bot already takes) and draws on its
own separate tkinter window that floats above the client. BattlEye scans
for process manipulation; this module does none of it.

SAFETY — screenshots (the bot's template matching must not see the
overlay): the overlay window is excluded from screen captures with the
Windows API SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)
(Windows 10 2004+). If that call is unavailable or fails, the overlay
logs a clear warning and disables itself instead of risking polluting
the bot's screenshots and breaking template matching.

THREADING: the tick loop (executeAction) never blocks on drawing and
never calls tkinter. It only pushes a cheap snapshot (a list of
(label, rect, colour) tuples) into a lock-protected slot, which
carries the combat marker (TARGET / ATTACKING). The tkinter main
thread redraws from GameUI every 250 ms — it rebuilds the region
boxes itself (cheap, no screenshots) so boxes also show while the
bot is paused, when there is no tick and no push — and re-tracks
the Tibia window position every ~500 ms.

NO CONFIDENCE NUMBERS: the bot's template matches use a 0.9 threshold
and do not return a score, so labels carry region/state names only.
"""

import threading
import time
import tkinter as tk
from ctypes import byref, c_int, c_uint, c_void_p, POINTER, sizeof, windll

import win32con
import win32gui

from lib.utils.console import Console
from lib.utils.interface import GameUI
from lib.utils.status import Status

# SetWindowDisplayAffinity display-affinity values (winuser.h).
# WDA_EXCLUDEFROMCAPTURE (0x11) keeps the window out of screen captures.
_WDA_EXCLUDEFROMCAPTURE = 0x11
# SetLayeredWindowAttributes flag: use a colour key (transparent colour).
_LWA_COLORKEY = 0x1

# Declare the affinity functions' signatures explicitly: the HWND is
# a 64-bit handle, so it must be passed as a pointer (c_void_p), not
# as the 32-bit c_int ctypes assumes without argtypes — otherwise a
# large HWND is truncated and both calls fail with
# ERROR_INVALID_WINDOW_HANDLE (1400). Best effort (old Windows
# without the export, or the stubbed windll in tests, just skips).
try:
    windll.user32.SetWindowDisplayAffinity.argtypes = [
        c_void_p, c_uint,
    ]
    windll.user32.SetWindowDisplayAffinity.restype = c_int
    windll.user32.GetWindowDisplayAffinity.argtypes = [
        c_void_p, POINTER(c_uint),
    ]
    windll.user32.GetWindowDisplayAffinity.restype = c_int
except Exception:  # noqa: BLE001 - export missing; calls use defaults
    pass


def _win32_last_error():
    """Best-effort GetLastError for the affinity calls (0 when the
    error could not be read, e.g. in the stubbed test windll)."""
    try:
        return windll.kernel32.GetLastError()
    except Exception:  # noqa: BLE001 - kernel32 unavailable in stubs
        return 0

# Redraw every 250 ms; re-track the Tibia window every 2nd redraw (500 ms).
_REDRAW_MS = 250
_TRACK_EVERY_N_REDRAWS = 2
# Re-assert the overlay on top every 20th redraw (5 s). A bare Z-order
# change only — no geometry/transparency churn, so no flashing.
_TOPMOST_EVERY_N_REDRAWS = 20

# Startup visibility marker: for the first seconds after creation, draw
# a solid lime square + "OVERLAY" text in the client corner. It proves
# the window itself composites on screen, even before any region is
# located. Temporary by design — it disappears on its own.
_STARTUP_MARKER_SECS = 15

# Target marker: a small square centred on the target pixel.
_TARGET_MARKER_HALF = 10
# Target pixel offsets inside the battle window (see lib/modules/attack.py:
# hasTarget reads battle.left + 26, battle.top + 32).
_TARGET_PIXEL_DX = 26
_TARGET_PIXEL_DY = 32

# Distinct colours per region (high contrast on the game).
REGION_COLOURS = {
    "Game": "#00e676",       # green
    "Battle": "#ff00ff",     # magenta
    "Health": "#ff5252",     # red
    "Stats": "#00e5ff",      # cyan
    "Map": "#448aff",        # blue
    "Ring": "#ff9100",       # orange
    "Container": "#ffea00",  # yellow
}
TARGET_COLOUR = "#76ff03"     # lime
ATTACKING_COLOUR = "#ff1744"  # bright red


def box_to_rect(box):
    """(x1, y1, x2, y2) screen rect for a GameUI Box.

    NOTE — Box quirk, verified against the GameUI locate methods: it is
    true that ImageLocator.get_pos returns Box(left, top, right, bottom),
    i.e. its width/height fields hold right/bottom coordinates. But the
    GameUI globals are NOT raw get_pos results — every locate method
    rebuilds a proper Box(left, top, width, height):
      * locate_window / locate_all_windows build
        Box(header.left, header.top,
            footer.left + footer.width - header.left,
            footer.top + footer.height - header.top)
        where footer is a real pyautogui Box, so the 3rd/4th args are
        true width/height;
      * locateStatsWindow builds Box(..., 108, 13),
        locateRingSlot Box(..., 34, 34),
        locateHealthBar Box(..., 269, 16),
        locateMap Box(..., 106, 109);
      * locateGameWindow builds Box(_box1.left, _box2.top, width, height)
        from computed dimensions.
    The GameUI boxes are also passed as screenshot regions (where
    width/height are dimensions), so here width/height ARE real
    dimensions and the rect is (left, top, left+width, top+height).
    Treating them as right/bottom would draw the boxes far too large.
    Do not "fix" the get_pos quirk here; just draw correctly given it.
    """
    return (
        int(box.left),
        int(box.top),
        int(box.left + box.width),
        int(box.top + box.height),
    )


def build_highlights(has_target, is_attacking):
    """Highlight list for the current tick: one (label, rect, colour)
    tuple per located GameUI region, plus the combat marker.

    Only regions that are actually located (non-zero size) are included.
    The marker is drawn at the target pixel in the battle window and is
    labelled TARGET, or ATTACKING (different colour) while attacking.
    No confidence numbers: the bot's matches use a 0.9 threshold and
    return no score.
    """
    highlights = []

    def _add(label, box, colour):
        if box is None:
            return
        if box.width <= 0 or box.height <= 0:
            return
        highlights.append((label, box_to_rect(box), colour))

    _add("Game", GameUI.getGameWindow(), REGION_COLOURS["Game"])
    _add("Battle", GameUI.getBattleWindow(), REGION_COLOURS["Battle"])
    _add("Health", GameUI.getHealthBar(), REGION_COLOURS["Health"])
    _add("Stats", GameUI.getStatsWindow(), REGION_COLOURS["Stats"])
    _add("Map", GameUI.getMap(), REGION_COLOURS["Map"])
    _add("Ring", GameUI.getRingSlot(), REGION_COLOURS["Ring"])
    containers = GameUI.getContainerWindows()
    for i, box in enumerate(containers or []):
        label = f"Container {i + 1}" if len(containers) > 1 else "Container"
        _add(label, box, REGION_COLOURS["Container"])

    battle = GameUI.getBattleWindow()
    if battle is not None and battle.width > 0 and battle.height > 0:
        if is_attacking:
            label, colour = "ATTACKING", ATTACKING_COLOUR
        elif has_target:
            label, colour = "TARGET", TARGET_COLOUR
        else:
            label = None
        if label is not None:
            tx = int(battle.left) + _TARGET_PIXEL_DX
            ty = int(battle.top) + _TARGET_PIXEL_DY
            h = _TARGET_MARKER_HALF
            highlights.append(
                (label, (tx - h, ty - h, tx + h, ty + h), colour)
            )
    return highlights


def _find_tibia_window():
    """HWND of the Tibia client: the first visible window whose title
    starts with "Tibia". This only locates the window rectangle for
    positioning the overlay; it does not touch the game process.

    NOTE — pywin32 gotcha, hit on Windows 2026-12-09: returning False
    from the EnumWindows callback to stop early makes EnumWindows
    return 0, and pywin32 raises pywintypes.error (0, 'EnumWindows',
    'No error message is available') even though the window WAS found.
    So the callback always returns True (full enumeration is cheap)
    and the EnumWindows call itself is guarded: any failure degrades
    to "client not found" instead of raising into the tkinter main
    loop. WindowManager._find_window has the same early-stop shape,
    but its callers already catch the exception; the overlay cannot
    rely on that, because an exception here kills the redraw loop.
    """
    found = []

    def _enum(hwnd, _):
        try:
            if win32gui.IsWindowVisible(hwnd):
                if win32gui.GetWindowText(hwnd).startswith("Tibia"):
                    # Skip minimized windows: GetWindowRect on one
                    # returns the parked rect (160x28 at -32000,
                    # -32000), the client is not on screen to track,
                    # and screenshots of it cannot match templates —
                    # tracking it hid the overlay off-screen and the
                    # startup locate found 0/6 (2026-12-09).
                    if win32gui.IsIconic(hwnd):
                        return True
                    found.append(hwnd)
        except Exception:  # noqa: BLE001 - window may vanish mid-enumeration
            pass
        return True

    try:
        win32gui.EnumWindows(_enum, None)
    except Exception:  # noqa: BLE001 - transient failure = client not found
        pass
    return found[0] if found else None


class Overlay:
    """The overlay window. Always on: created on the tkinter main thread
    by the GUI at startup (no checkbox or toggle); the tick thread only
    calls set_highlights() / push via the module-level helpers, which
    never touch tkinter."""

    # The live instance, if any (set by __init__, cleared by destroy).
    instance = None

    def __init__(self, root):
        self.root = root
        self.enabled = False
        self.available = False
        self._lock = threading.Lock()
        self._highlights = []
        self._after_id = None
        self._redraw_count = 0
        # Whether the Tibia client is currently found/tracked; drives
        # the "no regions located yet" label and the tracking logs.
        self._tracking = False
        # Creation time (startup marker) and last logged live state
        # (highlight count / viewable / geometry), for diagnostics.
        self._created_at = time.monotonic()
        self._last_state = None
        # Last drawn content, and last tracked client rect: the redraw
        # only touches the canvas when the content actually changed,
        # and tracking only touches the window when the client moved.
        # Redrawing identical boxes 4x/s and re-applying geometry /
        # topmost / transparency 2x/s made the overlay visibly flash.
        self._last_drawn = None
        self._rect = None
        # Overlay top-left in virtual-screen coordinates; highlight
        # rects are screen coords, canvas coords subtract this origin.
        self._origin = (0, 0)

        self.top = tk.Toplevel(root)
        self.top.overrideredirect(True)  # borderless
        self.top.attributes("-topmost", True)  # always on top
        # Transparent background: only the drawn boxes/labels show.
        self.top.configure(bg="black")
        try:
            self.top.attributes("-transparentcolor", "black")
        except Exception:  # noqa: BLE001 - transparency is cosmetic
            pass
        self.canvas = tk.Canvas(
            self.top, bg="black", highlightthickness=0
        )
        self.canvas.pack(fill=tk.BOTH, expand=True)

        if not self._setup_window():
            # SetWindowDisplayAffinity unavailable/failed: never risk
            # polluting the bot's screenshots. Disable, don't draw.
            Console.log(
                "Overlay: SetWindowDisplayAffinity unavailable, "
                "overlay disabled (screenshots must stay clean)"
            )
            try:
                self.top.destroy()
            except Exception:  # noqa: BLE001 - window is being torn down
                pass
            return

        self.available = True
        self.enabled = True
        Overlay.instance = self
        # Hidden until the Tibia client is found and tracked.
        self.top.withdraw()
        self._schedule_redraw()

    def _setup_window(self):
        """Click-through + excluded from captures. Returns False when the
        capture exclusion cannot be applied, so the caller disables the
        overlay instead of drawing over the bot's screenshots."""
        try:
            hwnd = self.top.winfo_id()
            # Click-through (WS_EX_TRANSPARENT) + layered, so mouse
            # clicks pass through the overlay to the game below it.
            exstyle = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
            win32gui.SetWindowLong(
                hwnd,
                win32con.GWL_EXSTYLE,
                exstyle | win32con.WS_EX_TRANSPARENT | win32con.WS_EX_LAYERED,
            )
            # Style changes via SetWindowLong only take effect after
            # SetWindowPos with SWP_FRAMECHANGED; without it the
            # layered/click-through style may never apply. Best effort:
            # a failure here must not disable the overlay.
            try:
                win32gui.SetWindowPos(
                    hwnd,
                    win32con.HWND_TOPMOST,
                    0, 0, 0, 0,
                    win32con.SWP_NOMOVE | win32con.SWP_NOSIZE
                    | win32con.SWP_FRAMECHANGED,
                )
            except Exception:  # noqa: BLE001 - style already applied, or not needed
                pass
            # Exclude from screen captures (Windows 10 2004+).
            # _ensure_capture_exclusion returns False when the
            # exclusion cannot be applied, so the overlay is
            # disabled instead of polluting the screenshots.
            if not self._ensure_capture_exclusion(hwnd, initial=True):
                return False
            # Set the transparent colour key ourselves as well. Tk's
            # -transparentcolor is supposed to do this, but if its
            # SetLayeredWindowAttributes call ran before the window
            # actually had WS_EX_LAYERED, it silently failed — leaving
            # a layered window with no attributes, i.e. fully
            # invisible even though Tk reports it viewable. Doing it
            # here, after the style is applied, guarantees black is
            # the key. Best effort: log on failure, do not disable.
            try:
                if not windll.user32.SetLayeredWindowAttributes(
                    hwnd, 0, 0, _LWA_COLORKEY
                ):
                    Console.log(
                        "Overlay: SetLayeredWindowAttributes failed"
                    )
            except Exception:  # noqa: BLE001 - Tk may have set the key
                pass
            return True
        except Exception:  # noqa: BLE001 - any failure disables overlay
            return False

    def set_highlights(self, highlights):
        """Thread-safe snapshot update from the tick thread. Only copies
        the list; no tkinter calls here."""
        with self._lock:
            self._highlights = list(highlights)

    def destroy(self):
        self.enabled = False
        if self._after_id is not None:
            try:
                self.root.after_cancel(self._after_id)
            except Exception:  # noqa: BLE001 - root may be going away
                pass
            self._after_id = None
        try:
            self.top.destroy()
        except Exception:  # noqa: BLE001 - window may already be gone
            pass
        if Overlay.instance is self:
            Overlay.instance = None

    def _schedule_redraw(self):
        if self.enabled:
            self._after_id = self.root.after(_REDRAW_MS, self._redraw)

    def _draw(self, highlights, waiting, marker_on):
        """(Re)draw the canvas content. Called only when the content
        actually changed (see _redraw), so a stable overlay is never
        repainted and never flashes."""
        ox, oy = self._origin
        self.canvas.delete("all")
        for label, (x1, y1, x2, y2), colour in highlights:
            self.canvas.create_rectangle(
                x1 - ox, y1 - oy, x2 - ox, y2 - oy,
                outline=colour, width=3,
            )
            # Label inside the box (top-left): the old above-the-box
            # placement clipped off the canvas for boxes at the top
            # edge, and thin 2px outlines were easy to miss.
            self.canvas.create_text(
                x1 - ox + 3, y1 - oy + 3,
                text=label, fill=colour, anchor="nw",
                font=("TkDefaultFont", 10, "bold"),
            )
        if waiting:
            # The overlay is alive and tracking the client, but
            # nothing is located yet — say so on the client instead
            # of staying invisible.
            self.canvas.create_text(
                6, 4,
                text="Overlay on — no regions located yet",
                fill="#76ff03", anchor="nw",
                font=("TkDefaultFont", 10, "bold"),
            )
        if marker_on:
            # Startup visibility marker (temporary): a solid square
            # + label in the client corner. If this shows, the
            # window composites fine and any missing boxes are a
            # content/coordinates problem; if it does not show, the
            # window itself is not reaching the screen.
            self.canvas.create_rectangle(
                4, 4, 44, 44, fill="#76ff03", outline="",
            )
            self.canvas.create_text(
                50, 4,
                text="OVERLAY", fill="#76ff03", anchor="nw",
                font=("TkDefaultFont", 10, "bold"),
            )
        # Force the canvas to paint now: with a layered window the
        # items can otherwise sit unpainted while the log already
        # claims they are drawn. Only runs when the content changed.
        try:
            self.canvas.update_idletasks()
        except Exception:  # noqa: BLE001 - painting is best effort
            pass

    def _redraw(self):
        # Runs on the tkinter main thread only. The next redraw is
        # scheduled in a finally: a transient failure (e.g. the Tibia
        # window vanishing mid-tracking) must never kill the loop or
        # raise into tkinter. Failures are logged once (Console.log
        # dedupes repeats) and the loop carries on.
        try:
            self._redraw_count += 1
            if Status.is_paused():
                # Hidden while the bot is paused: the overlay only
                # shows while the bot is running. Withdraw (once) and
                # skip tracking/drawing; the redraw loop keeps running
                # so the overlay reappears promptly on resume. The
                # bot starts paused, so it stays hidden until the
                # first Resume with no extra log noise.
                if self._tracking:
                    self._tracking = False
                    Console.log("Overlay: hidden (paused)")
                try:
                    self.top.withdraw()
                except Exception:  # noqa: BLE001 - window may be going away
                    pass
                return
            if (
                self._redraw_count % _TRACK_EVERY_N_REDRAWS == 0
                or not self._tracking
            ):
                # Re-acquire promptly when not tracking (startup,
                # after a pause, after the client was lost) instead
                # of waiting for the next even redraw; _track_window
                # itself is a no-op when the rect is unchanged.
                self._track_window()
            if (
                self._tracking
                and self._redraw_count % _TOPMOST_EVERY_N_REDRAWS == 0
            ):
                # Heal the topmost flag our old buggy build left on
                # the game window, then re-assert the OVERLAY on top
                # (bare Z-order change only, no geometry/transparency
                # churn, so no flashing). This is what heals a client
                # that is already tracked (stable rect, so
                # _track_window early-returns) but still topmost:
                # clicking it covers the overlay and it never comes
                # back until the flag is cleared. NOTE the HWNDs: the
                # clear targets the Tibia window, the re-assertion
                # targets the overlay's own window id.
                try:
                    self._clear_tibia_topmost(_find_tibia_window())
                except Exception:  # noqa: BLE001 - best effort only
                    pass
                # Re-apply the capture exclusion too: it can be lost
                # when the window is hidden/shown, and a visible
                # overlay in the bot's screenshots breaks the
                # actions. If it cannot be restored, disable the
                # overlay instead of polluting the screenshots.
                # Logs only when it was lost.
                if not self._ensure_capture_exclusion(
                    self.top.winfo_id()
                ):
                    self._disable(
                        "Overlay: disabled — capture exclusion cannot "
                        "be maintained, screenshots must stay clean"
                    )
                    return
                try:
                    win32gui.SetWindowPos(
                        self.top.winfo_id(),
                        win32con.HWND_TOPMOST,
                        0, 0, 0, 0,
                        win32con.SWP_NOMOVE | win32con.SWP_NOSIZE
                        | win32con.SWP_NOACTIVATE,
                    )
                except Exception:  # noqa: BLE001 - topmost already held
                    pass
            with self._lock:
                pushed = list(self._highlights)
            # Region boxes are rebuilt from GameUI every redraw: the
            # tick loop only pushes while the bot is running, so relying
            # on the pushed snapshot alone would leave the overlay
            # blank while paused (and right after the startup locate).
            # The pushed snapshot still supplies the combat marker
            # (TARGET / ATTACKING), which only the tick loop knows.
            highlights = build_highlights(False, False)
            highlights += [
                h for h in pushed if h[0] in ("TARGET", "ATTACKING")
            ]
            waiting = not highlights and self._tracking
            marker_on = (
                self._tracking
                and time.monotonic() - self._created_at < _STARTUP_MARKER_SECS
            )
            # Only touch the canvas when the content actually changed
            # (boxes, waiting label, marker, or the origin they are
            # drawn against). Repainting identical content 4x/s is
            # what made the overlay flash.
            drawn = (tuple(highlights), waiting, marker_on, self._origin)
            if drawn != self._last_drawn:
                # NOTE: _last_drawn is set only AFTER _draw succeeds.
                # Setting it first would poison the next redraw: a
                # failed draw would leave the canvas empty while the
                # state claims it is drawn, and every later redraw
                # would skip drawing forever.
                self._draw(highlights, waiting, marker_on)
                self._last_drawn = drawn
                if highlights:
                    # Screen rects, so the next console log shows
                    # exactly where the boxes are (and whether any
                    # are off-canvas once the origin is subtracted).
                    Console.log(
                        "Overlay: boxes: "
                        + ", ".join(
                            f"{label} {rect}"
                            for label, rect, _ in highlights
                        )
                    )
            # Live-state diagnostic, logged only when it changes: how
            # many boxes are drawn, whether Tk thinks the window is
            # viewable, and its real geometry. This is what tells a
            # "window not compositing" failure apart from an "empty
            # content" one.
            state = (
                len(highlights),
                self.top.winfo_viewable(),
                self.top.winfo_geometry(),
            )
            if state != self._last_state:
                self._last_state = state
                Console.log(
                    "Overlay: drawing "
                    f"{state[0]} boxes, viewable={state[1]}, "
                    f"geometry={state[2]}"
                )
        except Exception as exc:  # noqa: BLE001 - overlay must never break the GUI
            Console.log(f"Overlay: redraw failed ({exc})")
        finally:
            try:
                self._schedule_redraw()
            except Exception:  # noqa: BLE001 - root may be going away
                pass

    def _hide(self, message):
        """Hide the overlay (client gone or minimized). Logs only on
        the found -> hidden transition."""
        if self._tracking:
            self._tracking = False
            Console.log(message)
        try:
            self.top.withdraw()
        except Exception:  # noqa: BLE001 - window may be going away
            pass

    def _ensure_capture_exclusion(self, hwnd, initial=False):
        """Make sure the overlay is excluded from screen captures
        (WDA_EXCLUDEFROMCAPTURE). The affinity is set once in
        _setup_window, but it can be lost when the window is
        hidden/shown (pause/resume withdraws it) or its style
        changes — and a visible overlay in the bot's screenshots
        breaks template matching and the pixel reads the actions
        depend on. So check the current affinity and re-apply it
        whenever it is wrong. Logs only when it was lost or the
        re-apply fails. Returns True when the exclusion is in
        effect. At setup (initial=True) a failure is silent and the
        caller disables the overlay; afterwards it is best effort."""
        try:
            affinity = c_uint(0)
            if windll.user32.GetWindowDisplayAffinity(
                hwnd, byref(affinity)
            ):
                if affinity.value == _WDA_EXCLUDEFROMCAPTURE:
                    return True
                if not initial:
                    Console.log(
                        "Overlay: capture exclusion was lost, re-applying"
                    )
        except Exception:  # noqa: BLE001 - query unavailable; apply anyway
            pass
        try:
            if windll.user32.SetWindowDisplayAffinity(
                hwnd, _WDA_EXCLUDEFROMCAPTURE
            ):
                return True
        except Exception:  # noqa: BLE001 - best effort only
            pass
        if not initial:
            err = _win32_last_error()
            suffix = f" (error {err})" if err else ""
            Console.log(
                f"Overlay: capture exclusion re-apply failed{suffix}"
            )
        return False

    def _disable(self, message):
        """Disable the overlay (hide it and stop the redraw loop)
        when the capture exclusion cannot be maintained: a visible
        overlay in the bot's screenshots breaks the actions, and
        working actions matter more than the overlay. Logs why."""
        Console.log(message)
        self.enabled = False
        if Overlay.instance is self:
            Overlay.instance = None
        try:
            self.top.withdraw()
        except Exception:  # noqa: BLE001 - window may be going away
            pass

    def _clear_tibia_topmost(self, hwnd):
        """Remove the topmost flag from the Tibia window if our old
        buggy build set it (it called SetWindowPos with the Tibia
        HWND instead of the overlay's, in 841bf2e/55f2ed8). A topmost
        game window comes to the front whenever it is activated —
        user click, or the bot's own WindowManager.activate on every
        key/mouse op while running — and covers the overlay; the
        overlay's own re-assertion could not win reliably. Clearing
        the flag restores the client's normal (non-topmost) state.
        This only clears a window-manager Z-order flag; it does not
        touch the game process (no injection/hooks/memory reads),
        the same class of operation as activating the window.
        Best effort; logs when it actually clears the flag."""
        if hwnd is None:
            return
        try:
            exstyle = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        except Exception:  # noqa: BLE001 - window may be going away
            return
        if not (exstyle & win32con.WS_EX_TOPMOST):
            return
        try:
            win32gui.SetWindowPos(
                hwnd, win32con.HWND_NOTOPMOST, 0, 0, 0, 0,
                win32con.SWP_NOMOVE | win32con.SWP_NOSIZE
                | win32con.SWP_NOACTIVATE,
            )
            Console.log("Overlay: cleared Tibia topmost flag")
        except Exception:  # noqa: BLE001 - best effort only
            pass

    def _track_window(self):
        """Position/resize the overlay to the Tibia client rect so it
        follows the client if it moves. Hidden while the client is not
        found. Logs only on found/lost transitions."""
        hwnd = _find_tibia_window()
        if hwnd is None:
            self._hide("Overlay: Tibia window not found")
            return
        try:
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        except Exception:  # noqa: BLE001 - client may have just closed
            return
        if left == -32000 and top == -32000:
            # Minimized (parked off-screen): hide, do not track. The
            # finder already skips iconic windows, so this is a
            # safety net for a window that minimized after it was
            # found.
            self._hide("Overlay: Tibia window minimized")
            return
        rect = (int(left), int(top), int(right), int(bottom))
        if self._tracking and rect == self._rect:
            # Client has not moved or resized: do not touch geometry,
            # Z-order or transparency. Re-applying them every 500 ms
            # forced the window to recompose and made it flash.
            return
        # First make sure the capture exclusion is in effect: if it
        # cannot be applied, the overlay would pollute the bot's
        # screenshots and break the actions, so disable it instead
        # of showing it. NOTE the HWND: the OVERLAY's own id, not
        # the Tibia window's.
        if not self._ensure_capture_exclusion(self.top.winfo_id()):
            self._disable(
                "Overlay: disabled — capture exclusion cannot be "
                "maintained, screenshots must stay clean"
            )
            return
        self._rect = rect
        self._origin = (rect[0], rect[1])
        if not self._tracking:
            self._tracking = True
            Console.log(
                "Overlay: tracking Tibia "
                f"({rect[2] - rect[0]}x{rect[3] - rect[1]} "
                f"at {rect[0]},{rect[1]})"
            )
        self.top.geometry(
            f"{int(right - left)}x{int(bottom - top)}+{int(left)}+{int(top)}"
        )
        try:
            self.top.deiconify()
        except Exception:  # noqa: BLE001 - window may be going away
            pass
        # Re-assert topmost on (re)acquisition (no focus steal): if
        # the game window is itself topmost, or the user clicked it,
        # it can otherwise end up above the overlay for good. Also
        # re-apply the transparent colour on (re)acquisition, in case
        # a withdraw/deiconify cycle dropped it. NOTE the HWND: the
        # SetWindowPos must target the OVERLAY (self.top.winfo_id()),
        # not the Tibia window found above. First clear the topmost
        # flag our old buggy build left on the game window itself.
        self._clear_tibia_topmost(hwnd)
        try:
            self.top.attributes("-transparentcolor", "black")
        except Exception:  # noqa: BLE001 - transparency is cosmetic
            pass
        try:
            win32gui.SetWindowPos(
                self.top.winfo_id(),
                win32con.HWND_TOPMOST,
                0, 0, 0, 0,
                win32con.SWP_NOMOVE | win32con.SWP_NOSIZE
                | win32con.SWP_NOACTIVATE,
            )
        except Exception:  # noqa: BLE001 - topmost already held, or not needed
            pass


def push_highlights(highlights):
    """Thread-safe push from the tick loop. No-op when no overlay
    instance exists; never blocks and never touches tkinter."""
    inst = Overlay.instance
    if inst is not None and inst.enabled:
        inst.set_highlights(highlights)


def locate_regions_for_overlay():
    """Locate all GameUI regions once so the overlay has boxes to draw
    even before any bot module is enabled. Regions are otherwise only
    located when their module is switched on (or on Reload), and the
    tick loop only pushes highlights while the bot is running — so
    without this, a freshly opened bot shows an empty overlay. These
    are the same locates the bot runs on module enable, in the same
    order as the benchmark setup cycle. Safe on the main thread.
    Returns how many of the six regions were located. Containers are
    not located here (they need a selected container; they appear once
    Drop/Eat locates them)."""
    located = 0
    for locate in (
        GameUI.locateHealthBar,
        GameUI.locateGameWindow,
        GameUI.locateBattleWindow,
        GameUI.locateStatsWindow,
        GameUI.locateRingSlot,
        GameUI.locateMap,
    ):
        try:
            if locate():
                located += 1
        except Exception:  # noqa: BLE001 - one region must not block the rest
            pass
    return located


def build_and_push_highlights(has_target, is_attacking):
    """Build the highlight list from the current GameUI regions + combat
    state and push it to the overlay (no-op when no overlay instance
    exists). The overlay is always on, so there is no on/off gate here.
    Cheap: reads only the already-located GameUI globals, no screenshots.
    NOTE: the overlay's redraw rebuilds the region boxes from GameUI
    itself and takes only the combat marker (TARGET/ATTACKING) from
    this push — that is what carries the live combat state, and it is
    also why boxes show while the bot is paused (no tick, no push)."""
    push_highlights(build_highlights(has_target, is_attacking))
