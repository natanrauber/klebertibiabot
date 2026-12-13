"""OBS Virtual Camera capture source (issue #27).

On official Tibia.com servers BattlEye excludes the game window from
capture, so every user-mode screenshot (BitBlt, PrintWindow, Windows
Graphics Capture, DXGI Desktop Duplication) comes out black and the bot
is blind. OBS Game Capture hooks the game's graphics API and pulls
frames from the GPU before the monitor, so it is not blocked by
BattlEye — and BattlEye explicitly does not block OBS (its FAQ says it
will not block popular programs like OBS, Discord, Fraps, XSplit). The
bot reads those frames from OBS's Virtual Camera (a plain video device)
with OpenCV instead of screenshotting the OBS preview window, so one
monitor is enough.

BattlEye safety: this module only opens a video-capture device and
reads its frames. It never injects, hooks, subclasses, or reads the
game process memory, and it never touches the game window's display
affinity. Input still goes to the real client window exactly as before;
only the *seeing* path changes.

Windows capture-backend notes (learned the hard way, 2026-12-12 test):
OpenCV's default Windows backend is Media Foundation (CAP_MSMF), which
commonly fails to open the OBS Virtual Camera or delivers no/black
frames. The DirectShow backend (CAP_DSHOW) is the one that works with
OBS's virtual camera, so it is tried first. The frame size must also
be requested explicitly: without CAP_PROP_FRAME_WIDTH/HEIGHT the
device can negotiate a small default (e.g. 640x480), and upscaling
that to the client area blurs everything past template matching.
"""

import time

import cv2
import win32gui
from PIL import Image
from pyscreeze import Box

# DirectShow first (works with OBS Virtual Camera), Media Foundation
# as fallback. getattr guards keep this importable with stubbed cv2.
_BACKENDS = (
    ("DirectShow", getattr(cv2, "CAP_DSHOW", 700)),
    ("Media Foundation", getattr(cv2, "CAP_MSMF", 1400)),
)

# Requested frame size. OBS scales its output to what the consumer
# asks for; 1920x1080 downscales cleanly to any smaller client area
# in composite(), instead of a 640x480 default being upscaled.
_REQUEST_WIDTH = 1920
_REQUEST_HEIGHT = 1080
_REQUEST_FPS = 30

# Consecutive failed reads before the device is closed and reopened
# on the next call (e.g. Virtual Camera stopped/restarted in OBS).
_MAX_READ_FAILURES = 5


def _find_tibia_window():
    """HWND of the first visible window whose title starts with
    "Tibia -", the same way WindowManager._find_window does. NOTE:
    the callback must NOT return False to stop early — pywin32 turns
    that into pywintypes.error (0, 'EnumWindows', 'No error message
    is available') even though the window WAS found (the same bug the
    overlay fixed). Always return True and guard the call (failure =
    client not found)."""
    found = []

    def _enum(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            if win32gui.GetWindowText(hwnd).startswith("Tibia -"):
                found.append(hwnd)
        return True

    try:
        win32gui.EnumWindows(_enum, None)
    except Exception:  # noqa: BLE001 - client not found
        return None
    return found[0] if found else None


class ObsCapture:
    """Frames from the OBS Virtual Camera, composited into screen
    coordinates so every existing caller works unchanged.

    Diagnostics: `backend_name`, `frame_size`, `client_size` and
    `last_error` always describe the most recent attempt, so callers
    can log exactly which source is active and why it fell back.
    """

    def __init__(self, camera_index: int = 0):
        self.camera_index = camera_index
        self._cap = None
        self._pending_frame = None
        self._read_failures = 0
        self.backend_name = None
        self.frame_size = None
        self.client_size = None
        self.last_error = None

    def close(self):
        """Release the video device (called when the camera index
        changes or the capture source switches away)."""
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:  # noqa: BLE001 - best effort only
                pass
            self._cap = None
        self._pending_frame = None
        self._read_failures = 0
        self.backend_name = None

    def _try_open(self, backend_name, backend):
        """Open the device on one backend and prove it delivers a
        frame. Returns the VideoCapture or None (reason recorded)."""
        try:
            cap = cv2.VideoCapture(self.camera_index, backend)
        except Exception as e:  # noqa: BLE001 - device unavailable
            self.last_error = (
                f"camera index {self.camera_index} via {backend_name} "
                f"raised {e!r}"
            )
            return None
        try:
            opened = cap.isOpened()
        except Exception:  # noqa: BLE001 - device unavailable
            opened = False
        if not opened:
            try:
                cap.release()
            except Exception:  # noqa: BLE001 - best effort only
                pass
            self.last_error = (
                f"camera index {self.camera_index} could not be opened "
                f"via {backend_name}"
            )
            return None
        # Ask for a full-size frame before the first read; without
        # this the device may negotiate a small default resolution.
        for prop, value in (
            (getattr(cv2, "CAP_PROP_FRAME_WIDTH", 3), _REQUEST_WIDTH),
            (getattr(cv2, "CAP_PROP_FRAME_HEIGHT", 4), _REQUEST_HEIGHT),
            (getattr(cv2, "CAP_PROP_FPS", 5), _REQUEST_FPS),
        ):
            try:
                cap.set(prop, value)
            except Exception:  # noqa: BLE001 - best effort only
                pass
        # Warmup: virtual cameras often need a few reads before the
        # first real frame arrives. Keep that frame for read_frame().
        for _ in range(10):
            try:
                ok, frame = cap.read()
            except Exception:  # noqa: BLE001 - device read failed
                ok, frame = False, None
            if ok and frame is not None:
                self._pending_frame = frame
                self.backend_name = backend_name
                return cap
            time.sleep(0.05)
        try:
            cap.release()
        except Exception:  # noqa: BLE001 - best effort only
            pass
        self.last_error = (
            f"camera index {self.camera_index} opened via "
            f"{backend_name} but delivered no frames"
        )
        return None

    def _open(self) -> bool:
        if self._cap is not None:
            return True
        reasons = []
        for backend_name, backend in _BACKENDS:
            cap = self._try_open(backend_name, backend)
            if cap is not None:
                self._cap = cap
                self._read_failures = 0
                return True
            reasons.append(self.last_error)
        self.last_error = (
            "; ".join(r for r in reasons if r)
            + " — is OBS Virtual Camera started, and is the Camera "
            "index the OBS device (not a webcam)?"
        )
        return False

    def read_frame(self):
        """Latest virtual-camera frame as an RGB NumPy array (H, W, 3),
        or None when the camera cannot be opened or no frame arrives
        (reason in `last_error`). cv2 returns BGR; callers of this
        module expect RGB (the same values pyautogui.pixel/screenshot
        return). Reads the device directly on each call (no
        background thread)."""
        if not self._open():
            return None
        if self._pending_frame is not None:
            frame = self._pending_frame
            self._pending_frame = None
            ok = True
        else:
            try:
                ok, frame = self._cap.read()
            except Exception as e:  # noqa: BLE001 - device read failed
                ok, frame = False, None
                self.last_error = (
                    f"camera index {self.camera_index} "
                    f"({self.backend_name}) read raised {e!r}"
                )
        if not ok or frame is None:
            self._read_failures += 1
            if self.last_error is None or "read" not in self.last_error:
                self.last_error = (
                    f"camera index {self.camera_index} "
                    f"({self.backend_name}) opened but frame read failed"
                )
            if self._read_failures >= _MAX_READ_FAILURES:
                # Device probably stopped/restarted in OBS; close so
                # the next call reopens it instead of failing forever.
                self.close()
            return None
        self._read_failures = 0
        try:
            height, width = frame.shape[0], frame.shape[1]
            self.frame_size = (int(width), int(height))
            if float(frame.mean()) == 0.0:
                # A fully black frame means the device is delivering
                # nothing useful (wrong device, OBS source hidden, or
                # a backend that cannot see the virtual camera). Say
                # so instead of silently blinding the bot.
                self.last_error = (
                    f"camera index {self.camera_index} "
                    f"({self.backend_name}) delivers only black frames "
                    f"({width}x{height}) — wrong camera index, or the "
                    "OBS source is not showing the game"
                )
                return None
        except Exception:  # noqa: BLE001 - diagnostics are best effort
            pass
        try:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        except Exception as e:  # noqa: BLE001 - frame conversion failed
            self.last_error = f"frame conversion failed: {e!r}"
            return None
        self.last_error = None
        return rgb

    def client_rect(self):
        """The game window's CLIENT area in virtual-screen coordinates
        (a Box of left, top, width, height), or None when the client is
        not found. OBS Game Capture shows the rendered content, which
        is the client area — not the window frame — so the frame maps
        onto the client rect, not the window rect."""
        hwnd = _find_tibia_window()
        if hwnd is None:
            self.last_error = (
                "Tibia client window not found "
                "(no visible window titled 'Tibia - ...')"
            )
            return None
        try:
            origin_x, origin_y = win32gui.ClientToScreen(hwnd, (0, 0))
            _left, _top, width, height = win32gui.GetClientRect(hwnd)
        except Exception as e:  # noqa: BLE001 - client closed mid-call
            self.last_error = f"Tibia client rect failed: {e!r}"
            return None
        if width <= 0 or height <= 0:
            self.last_error = (
                f"Tibia client area is empty ({width}x{height})"
            )
            return None
        self.client_size = (int(width), int(height))
        return Box(int(origin_x), int(origin_y), int(width), int(height))

    def status_message(self) -> str:
        """One-line human summary of the current capture state."""
        if self.last_error:
            return f"OBS Virtual Camera unavailable: {self.last_error}"
        frame = (
            f"{self.frame_size[0]}x{self.frame_size[1]}"
            if self.frame_size
            else "unknown size"
        )
        client = (
            f"{self.client_size[0]}x{self.client_size[1]}"
            if self.client_size
            else "unknown size"
        )
        return (
            f"OBS Virtual Camera active: index {self.camera_index}, "
            f"{self.backend_name}, frame {frame}, client area {client}"
        )

    def probe(self):
        """Try one frame + client lookup now. Returns (ok, message)
        so the GUI can give immediate feedback when the user selects
        the OBS source or changes the camera index, instead of the
        failure only surfacing (silently) during a run."""
        frame = self.read_frame()
        if frame is None:
            return False, self.status_message()
        if self.client_rect() is None:
            return False, self.status_message()
        self.last_error = None
        return True, self.status_message()

    def composite(self, monitor_box: Box):
        """A PIL Image the size of the selected monitor rectangle:
        black everywhere except the game client area, where the
        virtual-camera frame is pasted scaled to the client-area size.
        The image is in screen coordinates, so it is a drop-in
        replacement for ImageLocator.screenshot(). Returns None when
        the camera or the client window is unavailable (reason in
        `last_error`)."""
        frame = self.read_frame()
        if frame is None:
            return None
        client = self.client_rect()
        if client is None:
            return None
        self.last_error = None
        canvas = Image.new(
            "RGB",
            (int(monitor_box.width), int(monitor_box.height)),
            (0, 0, 0),
        )
        img = Image.fromarray(frame)
        if img.size != (int(client.width), int(client.height)):
            img = img.resize(
                (int(client.width), int(client.height)), Image.BILINEAR
            )
        # Paste only the part of the client area that is on this
        # monitor (the client may straddle monitors).
        ox0 = max(int(client.left), int(monitor_box.left))
        oy0 = max(int(client.top), int(monitor_box.top))
        ox1 = min(
            int(client.left) + int(client.width),
            int(monitor_box.left) + int(monitor_box.width),
        )
        oy1 = min(
            int(client.top) + int(client.height),
            int(monitor_box.top) + int(monitor_box.height),
        )
        if ox1 <= ox0 or oy1 <= oy0:
            return canvas
        fx0, fy0 = ox0 - int(client.left), oy0 - int(client.top)
        fx1, fy1 = fx0 + (ox1 - ox0), fy0 + (oy1 - oy0)
        canvas.paste(
            img.crop((fx0, fy0, fx1, fy1)),
            (ox0 - int(monitor_box.left), oy0 - int(monitor_box.top)),
        )
        return canvas
