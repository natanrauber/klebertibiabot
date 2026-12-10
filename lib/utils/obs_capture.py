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
"""

import cv2
import win32gui
from PIL import Image
from pyscreeze import Box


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
    coordinates so every existing caller works unchanged."""

    def __init__(self, camera_index: int = 0):
        self.camera_index = camera_index
        self._cap = None

    def close(self):
        """Release the video device (called when the camera index
        changes or the capture source switches away)."""
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:  # noqa: BLE001 - best effort only
                pass
            self._cap = None

    def _open(self) -> bool:
        if self._cap is not None:
            return True
        try:
            cap = cv2.VideoCapture(self.camera_index)
        except Exception:  # noqa: BLE001 - device unavailable
            return False
        try:
            if not cap.isOpened():
                return False
        except Exception:  # noqa: BLE001 - device unavailable
            return False
        self._cap = cap
        return True

    def read_frame(self):
        """Latest virtual-camera frame as an RGB NumPy array (H, W, 3),
        or None when the camera cannot be opened or no frame arrives.
        cv2 returns BGR; callers of this module expect RGB (the same
        values pyautogui.pixel/screenshot return). Reads the device
        directly on each call (no background thread): simple and fresh
        enough for a test version."""
        if not self._open():
            return None
        try:
            ok, frame = self._cap.read()
        except Exception:  # noqa: BLE001 - device read failed
            return None
        if not ok or frame is None:
            return None
        try:
            return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        except Exception:  # noqa: BLE001 - frame conversion failed
            return None

    def client_rect(self):
        """The game window's CLIENT area in virtual-screen coordinates
        (a Box of left, top, width, height), or None when the client is
        not found. OBS Game Capture shows the rendered content, which
        is the client area — not the window frame — so the frame maps
        onto the client rect, not the window rect."""
        hwnd = _find_tibia_window()
        if hwnd is None:
            return None
        try:
            origin_x, origin_y = win32gui.ClientToScreen(hwnd, (0, 0))
            _left, _top, width, height = win32gui.GetClientRect(hwnd)
        except Exception:  # noqa: BLE001 - client closed mid-call
            return None
        if width <= 0 or height <= 0:
            return None
        return Box(int(origin_x), int(origin_y), int(width), int(height))

    def composite(self, monitor_box: Box):
        """A PIL Image the size of the selected monitor rectangle:
        black everywhere except the game client area, where the
        virtual-camera frame is pasted scaled to the client-area size.
        The image is in screen coordinates, so it is a drop-in
        replacement for ImageLocator.screenshot(). Returns None when
        the camera or the client window is unavailable."""
        frame = self.read_frame()
        if frame is None:
            return None
        client = self.client_rect()
        if client is None:
            return None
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
