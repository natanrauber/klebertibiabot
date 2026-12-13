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

Frame-size notes (2026-12-12 test): requesting a fixed 1920x1080 was
also wrong. With a 1020x736 client area OBS upscaled the source
anisotropically (x1.88 vs y1.47) to 1920x1080, and resizing that back
down with bilinear interpolation blurred the pixel-art UI past what
template matching tolerates — the map was found, components were not.
So the requested size is the Tibia client-area size itself (native
resolution, no scaling anywhere), falling back to the device-native
size, and any remaining mismatch is resized back with nearest
neighbor, which preserves exact pixel values. If OBS still delivers
a different size than requested, setting OBS Settings > Video >
Base/Output resolution to the client-area size also helps, since the
virtual camera's formats follow the OBS output size.
"""

import threading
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

# Requested frame rate. The requested frame SIZE is the Tibia
# client-area size (see module docstring): native resolution means
# OBS does no scaling and composite() needs no resize, so templates
# match pixel-for-pixel like a real screenshot. 15fps is plenty
# for the bot's ~7-20 ticks/s cadence (attack grace is 1s) and
# halves the DirectShow decode load vs 30fps -- sustained CPU
# over 100% of one core was the 2026-12-13 auto-pause trigger.
_REQUEST_FPS = 15

# Consecutive failed reads before the device is closed and reopened
# on the next call (e.g. Virtual Camera stopped/restarted in OBS).
_MAX_READ_FAILURES = 5

# Frame cache TTL: several modules capture within one tick (battle
# strip, map locate, heal/stats threads). Each uncached read is a
# full 1020x736 DirectShow grab + BGR->RGB conversion; reusing the
# frame for 40ms cuts most of that churn while staying fresher
# than the camera's own 30fps frame interval.
_FRAME_CACHE_TTL = 0.04

# A background reader thread owns cap.read() (which can block
# indefinitely when OBS delivers late) and keeps only the newest
# frame; read_frame() never blocks the main loop on the device.
# Frames older than this are treated as no frame (OBS stopped).
_FRAME_STALE_SECONDS = 1.0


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
        self._reader_thread = None
        self._reader_stop = threading.Event()
        self._frame_lock = threading.Lock()
        self._latest_frame = None
        self._latest_at = 0.0
        self._latest_seq = 0
        self._converted_seq = -1
        self._cached_rgb = None
        self._cached_at = 0.0
        self._read_failures = 0
        self.backend_name = None
        self.frame_size = None
        self.client_size = None
        self.client_origin = None
        self.requested_size = None
        self.last_error = None

    def _start_reader(self):
        if self._reader_thread is not None and self._reader_thread.is_alive():
            return
        self._reader_stop.clear()
        if self._pending_frame is not None:
            with self._frame_lock:
                self._latest_frame = self._pending_frame
                self._latest_at = time.monotonic()
                self._latest_seq += 1
            self._pending_frame = None
        self._reader_thread = threading.Thread(
            target=self._reader_loop, daemon=True,
            name="obs-frame-reader",
        )
        self._reader_thread.start()

    def _reader_loop(self):
        # Sole owner of cap.read(): blocking here is fine, it
        # never stalls the main loop. Keeps only the newest frame.
        while not self._reader_stop.is_set():
            cap = self._cap
            if cap is None:
                return
            try:
                ok, frame = cap.read()
            except Exception as e:  # noqa: BLE001 - device died
                ok, frame = False, None
                self.last_error = (
                    f"camera index {self.camera_index} "
                    f"({self.backend_name}) read raised {e!r}"
                )
            if self._reader_stop.is_set():
                return
            if ok and frame is not None:
                self._read_failures = 0
                with self._frame_lock:
                    self._latest_frame = frame
                    self._latest_at = time.monotonic()
                    self._latest_seq += 1
            else:
                self._read_failures += 1
                if self._read_failures >= _MAX_READ_FAILURES:
                    # Device stopped/restarted in OBS: drop it so
                    # the next read_frame() reopens instead of
                    # failing forever.
                    if self.last_error is None:
                        self.last_error = (
                            f"camera index {self.camera_index} "
                            f"({self.backend_name}) opened but frame "
                            "read failed"
                        )
                    if self._cap is cap:
                        self._cap = None
                    try:
                        cap.release()
                    except Exception:  # noqa: BLE001 - best effort
                        pass
                    return
                time.sleep(0.01)

    def close(self):
        """Release the video device (called when the camera index
        changes or the capture source switches away)."""
        self._reader_stop.set()
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:  # noqa: BLE001 - best effort only
                pass
            self._cap = None
        if self._reader_thread is not None:
            self._reader_thread.join(timeout=0.5)
            self._reader_thread = None
        with self._frame_lock:
            self._latest_frame = None
            self._latest_at = 0.0
        self._converted_seq = -1
        self._pending_frame = None
        self._cached_rgb = None
        self._cached_at = 0.0
        self._read_failures = 0
        self.backend_name = None
        self.requested_size = None

    def _client_size_quiet(self):
        """Client-area size for sizing the device request, or None
        when the client is not found. Does not clobber `last_error`:
        a missing client must not mask a camera failure (probe()
        reports the client separately)."""
        saved_error = self.last_error
        rect = self.client_rect()
        self.last_error = saved_error
        if rect is None:
            return None
        return (int(rect.width), int(rect.height))

    def _try_open(self, backend_name, backend, request_size):
        """Open the device on one backend, request `request_size`
        (None = device-native size), and prove it delivers a frame.
        Returns the VideoCapture or None (reason recorded). On
        success `frame_size` holds the size actually delivered,
        which may differ from the request if OBS refuses it."""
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
        # Ask for the client-area size before the first read;
        # without an explicit size the device may negotiate a small
        # default resolution, and a fixed large size makes OBS
        # upscale the source anisotropically (see module docstring).
        # Buffer size 1: only ever keep the newest frame. The
        # default driver queue can accumulate stale frames (added
        # latency, and memory held in the capture pipeline) when
        # reads happen slower than the camera's frame rate.
        props = [
            (getattr(cv2, "CAP_PROP_BUFFERSIZE", 38), 1),
            (getattr(cv2, "CAP_PROP_FPS", 5), _REQUEST_FPS),
        ]
        if request_size is not None:
            props = [
                (getattr(cv2, "CAP_PROP_FRAME_WIDTH", 3), request_size[0]),
                (getattr(cv2, "CAP_PROP_FRAME_HEIGHT", 4), request_size[1]),
            ] + props
        for prop, value in props:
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
                self.requested_size = request_size
                try:
                    self.frame_size = (
                        int(frame.shape[1]),
                        int(frame.shape[0]),
                    )
                except Exception:  # noqa: BLE001 - diagnostics only
                    self.frame_size = None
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
        desired = self._client_size_quiet()
        # Candidate requested sizes, best first: the client-area
        # size (native, no scaling), then device-native. A delivered
        # size that differs from the client area is only accepted
        # after the other candidates had their chance; the closest
        # mismatch is remembered and reopened as the fallback.
        candidates = [desired, None] if desired else [None]
        reasons = []
        fallback = None  # (score, backend_name, backend, request_size)
        for backend_name, backend in _BACKENDS:
            for request_size in candidates:
                cap = self._try_open(backend_name, backend, request_size)
                if cap is None:
                    reasons.append(self.last_error)
                    continue
                if desired is None or self.frame_size == desired:
                    self._cap = cap
                    self._read_failures = 0
                    self.last_error = None
                    self._start_reader()
                    return True
                score = (
                    abs(self.frame_size[0] - desired[0]) / desired[0]
                    + abs(self.frame_size[1] - desired[1]) / desired[1]
                ) if self.frame_size else float("inf")
                if fallback is None or score < fallback[0]:
                    fallback = (score, backend_name, backend, request_size)
                try:
                    cap.release()
                except Exception:  # noqa: BLE001 - best effort only
                    pass
                self._pending_frame = None
            if fallback is not None:
                # This backend delivers frames, just not at the
                # client size. Do not hunt for an exact size on the
                # next backend: Media Foundation frames can be black
                # (rejected later, blinding the bot), which is worse
                # than a nearest-neighbor resize of good frames.
                break
        if fallback is not None:
            _score, backend_name, backend, request_size = fallback
            cap = self._try_open(backend_name, backend, request_size)
            if cap is not None:
                self._cap = cap
                self._read_failures = 0
                self.last_error = None
                self._start_reader()
                return True
            reasons.append(self.last_error)
        self.last_error = (
            "; ".join(r for r in reasons if r)
            + " — is OBS Virtual Camera started, and is the Camera "
            "index the OBS device (not a webcam)?"
        )
        return False

    def _latest_raw_frame(self):
        """Newest BGR frame from the reader thread as (frame, seq),
        or (None, -1) with `last_error` set. No color conversion:
        region callers slice first and convert only their region
        (battle strip 40x189, map 106x109) instead of converting
        the full 1020x736 frame every tick -- that full-frame
        BGR->RGB was a steady CPU tax at tick rate."""
        if not self._open():
            return None, -1
        # Non-blocking: take the reader thread's newest frame.
        # cap.read() can block indefinitely on a late OBS frame;
        # that stall used to land directly on the main loop.
        with self._frame_lock:
            frame = self._latest_frame
            frame_at = self._latest_at
            seq = self._latest_seq
        if frame is None or time.monotonic() - frame_at > _FRAME_STALE_SECONDS:
            if self.last_error is None:
                self.last_error = (
                    f"camera index {self.camera_index} "
                    f"({self.backend_name}) delivered no fresh frame "
                    f"in {_FRAME_STALE_SECONDS:.0f}s — is OBS Virtual "
                    "Camera still started?"
                )
            return None, -1
        self._read_failures = 0
        try:
            height, width = frame.shape[0], frame.shape[1]
            self.frame_size = (int(width), int(height))
            # Subsampled black check: full-frame mean() over
            # 1020x736 every read is pure CPU burn for a yes/no.
            if float(frame[::16, ::16].mean()) == 0.0:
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
                return None, -1
        except Exception:  # noqa: BLE001 - diagnostics are best effort
            pass
        return frame, seq

    def read_frame(self):
        """Latest virtual-camera frame as an RGB NumPy array (H, W, 3),
        or None when the camera cannot be opened or no frame arrives
        (reason in `last_error`). cv2 returns BGR; callers of this
        module expect RGB (the same values pyautogui.pixel/screenshot
        return). A background reader thread owns the blocking device
        read and keeps the newest frame; this never blocks."""
        if (
            self._cached_rgb is not None
            and time.monotonic() - self._cached_at < _FRAME_CACHE_TTL
        ):
            return self._cached_rgb
        frame, seq = self._latest_raw_frame()
        if frame is None:
            return None
        if seq == self._converted_seq and self._cached_rgb is not None:
            self._cached_at = time.monotonic()
            return self._cached_rgb
        try:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        except Exception as e:  # noqa: BLE001 - frame conversion failed
            self.last_error = f"frame conversion failed: {e!r}"
            return None
        self.last_error = None
        self._cached_rgb = rgb
        self._converted_seq = seq
        self._cached_at = time.monotonic()
        return rgb

    def region_rgb(self, region: Box):
        """RGB NumPy array of `region` (virtual-screen coordinates),
        black where the client area does not cover it, or None on
        failure. Slices the raw BGR frame first and converts only
        the region -- the per-tick battle strip/map checks never
        pay a full-frame conversion. Native-size frames only; a
        size mismatch falls back to composite_region's resize path
        via the caller."""
        frame, _seq = self._latest_raw_frame()
        if frame is None:
            return None
        client = self.client_rect()
        if client is None:
            return None
        if frame.shape[1] != int(client.width) or frame.shape[0] != int(
            client.height
        ):
            return None
        self.last_error = None
        import numpy as np

        canvas = np.zeros(
            (int(region.height), int(region.width), 3), dtype=np.uint8
        )
        ox0 = max(int(client.left), int(region.left))
        oy0 = max(int(client.top), int(region.top))
        ox1 = min(
            int(client.left) + int(client.width),
            int(region.left) + int(region.width),
        )
        oy1 = min(
            int(client.top) + int(client.height),
            int(region.top) + int(region.height),
        )
        if ox1 <= ox0 or oy1 <= oy0:
            return canvas
        fx0, fy0 = ox0 - int(client.left), oy0 - int(client.top)
        fx1, fy1 = fx0 + (ox1 - ox0), fy0 + (oy1 - oy0)
        crop_bgr = frame[fy0:fy1, fx0:fx1]
        canvas[
            oy0 - int(region.top):oy1 - int(region.top),
            ox0 - int(region.left):ox1 - int(region.left),
        ] = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2RGB)
        return canvas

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
        self.client_origin = (int(origin_x), int(origin_y))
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
        origin = ""
        if self.client_origin:
            # Paste offset of the frame on the monitor canvas; with
            # the located map box + click log this pins any remaining
            # coordinate shift to one link in the chain.
            origin = (
                f" at ({self.client_origin[0]},{self.client_origin[1]})"
            )
        note = ""
        if self.frame_size and self.client_size:
            if self.frame_size == self.client_size:
                note = ", native resolution"
            else:
                note = (
                    f", resized {frame} -> {client} (nearest) — "
                    "templates may not match; set OBS output "
                    "resolution to the client-area size"
                )
        return (
            f"OBS Virtual Camera active: index {self.camera_index}, "
            f"{self.backend_name}, frame {frame}, "
            f"client area {client}{origin}"
            f"{note}"
        )

    def probe(self):
        """Try one frame + client lookup now. Returns (ok, message)
        so the GUI can give immediate feedback when the user selects
        the OBS source or changes the camera index, instead of the
        failure only surfacing (silently) during a run."""
        desired = self._client_size_quiet()
        if (
            self._cap is not None
            and desired is not None
            and self.requested_size != desired
        ):
            # Client was resized since the device was opened;
            # renegotiate so the frame is native size again.
            self.close()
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
            # Nearest neighbor preserves exact pixel values, which
            # template matching prefers over bilinear/area blur.
            # status_message() reports this resize in the log line.
            img = img.resize(
                (int(client.width), int(client.height)), Image.NEAREST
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
            img.close()
            return canvas
        fx0, fy0 = ox0 - int(client.left), oy0 - int(client.top)
        fx1, fy1 = fx0 + (ox1 - ox0), fy0 + (oy1 - oy0)
        crop = img.crop((fx0, fy0, fx1, fy1))
        canvas.paste(
            crop,
            (ox0 - int(monitor_box.left), oy0 - int(monitor_box.top)),
        )
        # Release intermediates explicitly: at tick rate, relying on
        # refcounting alone leaves PIL buffers to the allocator and
        # fragments memory over a long run.
        crop.close()
        img.close()
        return canvas

    def composite_region(self, monitor_box: Box, region: Box):
        """Like composite(), but only builds the requested region
        (region in virtual-screen coordinates) instead of a full
        monitor canvas. The per-tick battle strip is 40px wide;
        compositing 1366x768 and cropping it every tick churns
        megabytes of PIL buffers per second for nothing. Returns a
        PIL Image of region size (black where the client area does
        not cover the region), or None on failure."""
        frame = self.read_frame()
        if frame is None:
            return None
        client = self.client_rect()
        if client is None:
            return None
        self.last_error = None
        canvas = Image.new(
            "RGB",
            (int(region.width), int(region.height)),
            (0, 0, 0),
        )
        # Intersection of client area and requested region.
        ox0 = max(int(client.left), int(region.left))
        oy0 = max(int(client.top), int(region.top))
        ox1 = min(
            int(client.left) + int(client.width),
            int(region.left) + int(region.width),
        )
        oy1 = min(
            int(client.top) + int(client.height),
            int(region.top) + int(region.height),
        )
        if ox1 <= ox0 or oy1 <= oy0:
            return canvas
        fx0, fy0 = ox0 - int(client.left), oy0 - int(client.top)
        fx1, fy1 = fx0 + (ox1 - ox0), fy0 + (oy1 - oy0)
        if frame.shape[1] == int(client.width) and frame.shape[0] == int(
            client.height
        ):
            # Native size (the normal case): slice the NumPy frame
            # first so PIL only ever sees the small region, not the
            # full 1020x736 frame, every tick.
            crop = Image.fromarray(frame[fy0:fy1, fx0:fx1].copy())
            canvas.paste(
                crop,
                (ox0 - int(region.left), oy0 - int(region.top)),
            )
            crop.close()
            return canvas
        img = Image.fromarray(frame)
        try:
            resized = img.resize(
                (int(client.width), int(client.height)),
                Image.NEAREST,
            )
            img.close()
            img = resized
            crop = img.crop((fx0, fy0, fx1, fy1))
            canvas.paste(
                crop,
                (ox0 - int(region.left), oy0 - int(region.top)),
            )
            crop.close()
        finally:
            img.close()
        return canvas
