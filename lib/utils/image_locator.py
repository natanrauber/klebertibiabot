import threading
import time
from functools import partial
from typing import List, Optional

import cv2
import numpy as np
import pyautogui
from PIL import ImageGrab
from pyscreeze import Box

from lib.config import Config
from lib.utils.console import Console
from lib.utils.dir import Dir

ImageGrab.grab = partial(ImageGrab.grab, all_screens=True)

# Cap OpenCV's internal thread pool: matchTemplate/cvtColor fan
# out over every core by default, which is how a ~100MB bot
# sustains >100% CPU (of one core) and trips the resource
# auto-pause. Two threads keep matches fast without saturating
# the machine the game also runs on.
try:
    cv2.setNumThreads(2)
except Exception:  # noqa: BLE001 - best effort only
    pass

# Templates are fixed files; loading each one once instead of re-reading
# (cv2.imread + PNG decode) on every match is a free win. Keyed by
# (path, grayscale).
_template_cache: dict = {}

# Phase 4 (architecture plan): shared frame cache. The same region
# was recaptured several times per tick / per support-thread pass
# (heal matched 4 templates = 4 captures of the health bar).
# Captures are reused for _FRAME_TTL_SECONDS, keyed by source +
# region, so main loop and support threads see the same world
# instead of each grabbing their own. 50ms is ~1 tick (30ms floor):
# long enough to dedupe a tick's checks, short enough that no
# decision reads a meaningfully old frame. Callers that must have
# a frame from THIS tick (battle strip, walk map) pass fresh=True;
# their capture still seeds the cache for everyone else. Cached
# arrays are shared -- treat them as read-only. None (capture
# failure / OBS outage) is never cached.
_FRAME_TTL_SECONDS = 0.05
_frame_cache: dict = {}
_frame_cache_lock = threading.Lock()


def _frame_key(region):
    return (
        Config.getCaptureSource(),
        Config.getObsCameraIndex()
        if Config.getCaptureSource() == "obs" else None,
        int(region.left), int(region.top),
        int(region.width), int(region.height),
    )


def _cached_frame(key, capture, fresh=False):
    now = time.monotonic()
    if not fresh:
        with _frame_cache_lock:
            hit = _frame_cache.get(key)
        if hit is not None and now - hit[0] < _FRAME_TTL_SECONDS:
            return hit[1]
    frame = capture()
    if frame is not None:
        with _frame_cache_lock:
            _frame_cache[key] = (now, frame)
    return frame


def _clear_frame_cache():
    with _frame_cache_lock:
        _frame_cache.clear()

# OBS Virtual Camera capture (issue #27). One ObsCapture per camera
# index, recreated when the index changes; None until first use. State
# transitions are logged once each (active / fell back with reason /
# recovered), not on every screenshot — but they ARE logged, so the
# active capture source is never a guess.
_obs = None
_obs_camera_index = None
_obs_outage_logged = False
_obs_active_logged = False
# OBS outage gate (2026-12-14 CPU saturation): when the OBS source
# is selected but unavailable (client window closed, Virtual Camera
# stopped), there is NO screen fallback -- on Tibia.com/BattlEye the
# screen capture is a black frame, so walk/attack template-match it
# every tick, never find anything, and saturate the CPU until the
# resource auto-pause fires (walk ticks 300-860ms, CPU 94-98%).
# Instead actions pause and OBS is retried at most once per
# _OBS_RETRY_SECONDS; between retries every capture call returns
# None immediately (a monotonic-clock compare, no device/window
# probing, no screenshot, no template matching).
_OBS_RETRY_SECONDS = 5.0
_obs_unavailable_until = 0.0
_obs_healthy = False


def _note_obs_failure(obs) -> None:
    _clear_frame_cache()
    global _obs_outage_logged, _obs_active_logged
    global _obs_unavailable_until, _obs_healthy
    _obs_healthy = False
    _obs_active_logged = False
    _obs_unavailable_until = time.monotonic() + _OBS_RETRY_SECONDS
    if not _obs_outage_logged:
        reason = obs.last_error if obs is not None else "unknown error"
        Console.log(
            f"Capture: OBS Virtual Camera unavailable ({reason}). "
            "Pausing actions -- no SCREEN fallback "
            "(Tibia.com/BattlEye screen capture is black); "
            f"retrying OBS every {_OBS_RETRY_SECONDS:.0f}s."
        )
        _obs_outage_logged = True


def _note_obs_success(obs) -> None:
    global _obs_outage_logged, _obs_active_logged
    global _obs_unavailable_until, _obs_healthy
    _obs_healthy = True
    _obs_unavailable_until = 0.0
    _obs_outage_logged = False
    if not _obs_active_logged:
        Console.log(f"Capture: {obs.status_message()}")
        _obs_active_logged = True


def _obs_outage_active() -> bool:
    return time.monotonic() < _obs_unavailable_until


def _obs_capture():
    """The ObsCapture for the currently configured camera index,
    recreated when the index changes. Lazily imported so the screen
    path never touches the OBS module (or win32gui) at import time."""
    global _obs, _obs_camera_index
    index = Config.getObsCameraIndex()
    if _obs is None or _obs_camera_index != index:
        if _obs is not None:
            _obs.close()
        from lib.utils.obs_capture import ObsCapture

        _obs = ObsCapture(index)
        _obs_camera_index = index
    return _obs


def _obs_screenshot(region):
    """The OBS composite for the selected monitor (cropped to region
    when one is given), or None when the camera or the client window
    is unavailable. Logs the active source once when it starts
    working and the outage WITH ITS REASON once per outage.
    Returns None while unavailable (retry-gated, see
    _OBS_RETRY_SECONDS); the caller must NOT fall back to screen
    capture."""
    if _obs_outage_active():
        return None
    obs = None
    try:
        monitor = Box(
            Config.getMonitorX(),
            Config.getMonitorY(),
            Config.getMonitorWidth(),
            Config.getMonitorHeight(),
        )
        obs = _obs_capture()
        # Region requests (the per-tick battle strip) composite only
        # that region; building a full-monitor canvas and cropping
        # it every tick churns PIL buffers for nothing.
        if region is not None and hasattr(obs, "composite_region"):
            img = obs.composite_region(monitor, region)
        else:
            img = obs.composite(monitor)
    except Exception as e:  # noqa: BLE001 - any OBS failure falls back
        img = None
        if obs is not None and not obs.last_error:
            obs.last_error = f"unexpected error: {e!r}"
    if img is None:
        _note_obs_failure(obs)
        return None
    _note_obs_success(obs)
    if region is None:
        return img
    if img.size == (int(region.width), int(region.height)):
        # composite_region already built exactly this region.
        return img
    # Crop to the requested region (monitor-relative). PIL crop pads
    # out-of-bounds areas with black, like a screenshot of an empty
    # area would.
    rel_left = int(region.left) - Config.getMonitorX()
    rel_top = int(region.top) - Config.getMonitorY()
    cropped = img.crop(
        (
            rel_left,
            rel_top,
            rel_left + int(region.width),
            rel_top + int(region.height),
        )
    )
    img.close()
    return cropped


def _load_template(image: str, grayscale: bool):
    key = (image, grayscale)
    template = _template_cache.get(key)
    if template is None:
        template = cv2.imread(
            image, cv2.IMREAD_GRAYSCALE if grayscale else cv2.IMREAD_COLOR
        )
        _template_cache[key] = template
    return template


class ImageLocator:

    @staticmethod
    def screenshot(
        imageFilename: str | None = None,
        region: Optional[Box] = None,
    ):
        # OBS source (issue #27): the composite is already in screen
        # coordinates, so it is a drop-in replacement for the BitBlt
        # screenshot. When the camera or the client is unavailable
        # this returns None -- never a screen screenshot. Screen
        # capture of Tibia.com is black under BattlEye, and matching
        # templates against it every tick saturated the CPU
        # (2026-12-14). Callers treat None as "paused, retry later".
        if Config.getCaptureSource() == "obs":
            img = _obs_screenshot(region)
            if img is not None and imageFilename is not None:
                img.save(imageFilename)
            return img
        if region is None:
            # The selected monitor is not necessarily at (0, 0) of the
            # virtual desktop: capture its actual rectangle, or the
            # screenshots show a different monitor and nothing matches.
            region = Box(
                Config.getMonitorX(),
                Config.getMonitorY(),
                Config.getMonitorWidth(),
                Config.getMonitorHeight(),
            )
        return pyautogui.screenshot(
            imageFilename,
            region=(
                int(region.left),
                int(region.top),
                int(region.width),
                int(region.height),
            ),
        )

    @staticmethod
    def probe_obs():
        """Immediate OBS check for the GUI: try to open the configured
        camera and grab one frame + the client rect right now.
        Returns (ok, message) describing index, backend, frame size
        and client area — or the exact failure reason. Resets the
        transition logging so the next screenshot logs the state
        again in context."""
        global _obs_outage_logged, _obs_active_logged
        global _obs_unavailable_until
        _obs_outage_logged = False
        _obs_active_logged = False
        # GUI probe is an explicit user retry: bypass the outage
        # gate so fixing OBS/index takes effect immediately.
        _obs_unavailable_until = 0.0
        _clear_frame_cache()
        obs = None
        try:
            obs = _obs_capture()
            ok, message = obs.probe()
        except Exception as e:  # noqa: BLE001 - report, never raise
            ok, message = False, f"OBS Virtual Camera unavailable: {e!r}"
            if obs is not None and not obs.last_error:
                obs.last_error = f"unexpected error: {e!r}"
        if ok:
            _note_obs_success(obs)
        else:
            _note_obs_failure(obs)
        return ok, message

    @staticmethod
    def capture_ready() -> bool:
        """True when actions may run against the selected capture
        source. Screen source is always ready. OBS source: True
        while healthy; during an outage False until the retry
        deadline, then one probe decides (success resumes actions,
        failure re-arms the gate). Cheap between retries -- this
        is the per-tick gate that keeps a dead OBS from turning
        into per-tick screen captures/template matches."""
        if Config.getCaptureSource() != "obs":
            return True
        if _obs_healthy:
            return True
        if _obs_outage_active():
            return False
        ok, _message = ImageLocator.probe_obs()
        return ok

    @staticmethod
    def _monitor_box() -> Box:
        return Box(
            Config.getMonitorX(), Config.getMonitorY(),
            Config.getMonitorWidth(), Config.getMonitorHeight(),
        )

    @staticmethod
    def screenshot_rgb():
        """The selected monitor as an RGB numpy array, for reading pixel
        values in memory (see pixel_at). RGB matches pyautogui.pixel.
        Shared frame cache (see _FRAME_TTL_SECONDS): repeated calls
        within a tick reuse one capture. Treat as read-only."""
        def capture():
            screenshot = ImageLocator.screenshot()
            if screenshot is None:
                return None
            try:
                return np.array(screenshot)
            finally:
                screenshot.close()
        return _cached_frame(
            _frame_key(ImageLocator._monitor_box()), capture)

    @staticmethod
    def screenshot_bgr():
        """The selected monitor as a BGR numpy array (the format
        get_pos/get_all_pos match against). Converts the shared
        cached RGB frame instead of screenshotting per call."""
        rgb = ImageLocator.screenshot_rgb()
        if rgb is None:
            return None
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

    @staticmethod
    def screenshot_region_rgb(region: Box, fresh: bool = False) -> Optional[np.ndarray]:
        """Cached region capture (shared frame cache, 50ms TTL).
        fresh=True forces a new capture -- for per-tick state that
        must not come from a previous tick (battle strip, walk
        map); the fresh frame still seeds the cache."""
        if region is None or int(region.width) <= 0 or int(region.height) <= 0:
            return None
        return _cached_frame(
            _frame_key(region),
            lambda: ImageLocator._capture_region_rgb(region),
            fresh=fresh,
        )

    @staticmethod
    def _capture_region_rgb(region: Box) -> Optional[np.ndarray]:
        """Capture a small region as an RGB NumPy array.

        region is a Box(left, top, width, height) in virtual-screen
        coordinates. Returns an RGB array (same values as pyautogui.pixel).
        A small region grab is far cheaper than a full-screen one, which is
        what the per-tick state checks use. Returns None on any failure.
        Goes through screenshot(), so the OBS source is honoured and the
        screen path is byte-for-byte the old pyautogui call.
        """
        try:
            width = int(region.width)
            height = int(region.height)
            if width <= 0 or height <= 0:
                return None
            if Config.getCaptureSource() == "obs":
                # Fast path: slice the raw BGR frame and convert
                # only this region. The PIL composite path converted
                # the full 1020x736 frame every tick for a 40px
                # battle strip / 106px map -- steady CPU tax.
                # region_rgb returns None on size mismatch/failure.
                # A recorded last_error is a real outage: arm the
                # retry gate and return None (no composite retry,
                # no screen capture). No error means size mismatch,
                # which the composite path below still handles.
                if _obs_outage_active():
                    return None
                obs = _obs_capture()
                arr = obs.region_rgb(region)
                if arr is not None:
                    _note_obs_success(obs)
                    return arr
                if obs.last_error:
                    _note_obs_failure(obs)
                    return None
            image = ImageLocator.screenshot(region=region)
            if image is None:
                return None
            try:
                return np.array(image)
            finally:
                image.close()
        except Exception:
            return None

    @staticmethod
    def read_pixel(x: int, y: int):
        """(R, G, B) at virtual-screen coordinates (x, y) from the
        CURRENT capture source, or None when the point is outside the
        captured monitor or the capture fails. Screen source reads the
        real screen directly (pyautogui.pixel); OBS source reads the
        composited frame, never the real (black) screen — so callers
        that read a single pixel never bypass the capture source."""
        if Config.getCaptureSource() == "obs":
            # 1x1 region grab (shared frame cache dedupes repeats
            # within a tick) instead of a full-monitor composite
            # per pixel read.
            arr = ImageLocator.screenshot_region_rgb(
                Box(int(x), int(y), 1, 1))
            if arr is None or arr.shape[0] < 1 or arr.shape[1] < 1:
                return None
            px = arr[0, 0]
            return (int(px[0]), int(px[1]), int(px[2]))
        try:
            return pyautogui.pixel(x, y)
        except Exception:
            return None

    @staticmethod
    def pixel_at(rgb_array, x: int, y: int):
        """(R, G, B) at virtual-screen coordinates (x, y) in an RGB array
        from screenshot_rgb(), or None if the point is outside the
        captured monitor. Same values pyautogui.pixel(x, y) would return,
        without taking a new screenshot per pixel."""
        rel_x = int(x) - Config.getMonitorX()
        rel_y = int(y) - Config.getMonitorY()
        if (
            rel_y < 0
            or rel_y >= rgb_array.shape[0]
            or rel_x < 0
            or rel_x >= rgb_array.shape[1]
        ):
            return None
        px = rgb_array[rel_y, rel_x]
        return (int(px[0]), int(px[1]), int(px[2]))

    @staticmethod
    def _match(bgr_array, template, confidence: float):
        """All match top-left points (x, y) in monitor-relative coordinates
        for one template against one already-captured screenshot array."""
        if (
            template.shape[0] > bgr_array.shape[0]
            or template.shape[1] > bgr_array.shape[1]
        ):
            return []
        res = cv2.matchTemplate(bgr_array, template, cv2.TM_CCOEFF_NORMED)
        loc = np.where(res >= confidence)
        return list(zip(loc[1], loc[0]))

    @staticmethod
    def _match_best(bgr_array, template, confidence: float):
        """Best match top-left point or None. get_pos only ever uses
        the first point; minMaxLoc avoids materializing every
        above-threshold point of a full-monitor result map (the old
        np.where + zip over ~1M cells, per call)."""
        if (
            template.shape[0] > bgr_array.shape[0]
            or template.shape[1] > bgr_array.shape[1]
        ):
            return None
        res = cv2.matchTemplate(bgr_array, template, cv2.TM_CCOEFF_NORMED)
        _min_val, max_val, _min_loc, max_loc = cv2.minMaxLoc(res)
        if max_val >= confidence:
            return max_loc
        return None

    @staticmethod
    def get_pos(
        image: str,
        grayscale: bool = False,
        confidence: float = 0.9,
        screenshot=None,
    ) -> Optional[Box]:
        # screenshot is an optional BGR numpy array (from screenshot_bgr()).
        # When several templates are matched in a row, the caller takes one
        # screenshot and passes it to each call instead of screenshotting
        # once per template.
        if screenshot is None:
            screenshot = ImageLocator.screenshot_bgr()
        if screenshot is None:
            return None
        template = _load_template(image, grayscale)
        if template is None:
            return None
        point = ImageLocator._match_best(screenshot, template, confidence)
        if point:
            # Match coordinates are relative to the captured monitor
            # region; convert them to virtual screen coordinates.
            left = point[0] + Config.getMonitorX()
            top = point[1] + Config.getMonitorY()
            right = left + template.shape[1]
            bottom = top + template.shape[0]
            return Box(left, top, right, bottom)
        else:
            return None

    @staticmethod
    def get_all_pos(
        image: str,
        grayscale: bool = False,
        confidence: float = 0.9,
        screenshot=None,
    ) -> List[Box]:
        if screenshot is None:
            screenshot = ImageLocator.screenshot_bgr()
        if screenshot is None:
            return []
        template = _load_template(image, grayscale)
        if template is None:
            return []
        points = ImageLocator._match(screenshot, template, confidence)
        boxes: list[Box] = []
        for pt in points:
            left = pt[0] + Config.getMonitorX()
            top = pt[1] + Config.getMonitorY()
            right = left + template.shape[1]
            bottom = top + template.shape[0]
            boxes.append(Box(left, top, right, bottom))
        return boxes

    @staticmethod
    def get_pos_on_region(
        image: str,
        region: Box,
        grayscale: bool = False,
        confidence: float = 0.9,
        screenshot=None,
    ) -> Optional[Box]:
        # screenshot is an optional pre-captured RGB array of the
        # region (from screenshot_region_rgb()). Callers matching
        # many templates against one region (the drop cleaner scans
        # half the blacklist per pass) capture once and share it
        # instead of recapturing the region for every template.
        # OBS source: pyautogui.locateOnScreen screenshots the real
        # screen itself, so it would see the black BattlEye window.
        # Match against a crop of the composited OBS image instead,
        # with the same semantics (first match, Box in screen coords).
        if screenshot is not None or Config.getCaptureSource() == "obs":
            crop = (
                screenshot
                if screenshot is not None
                else ImageLocator.screenshot_region_rgb(region)
            )
            if crop is None:
                return None
            if grayscale:
                # One conversion straight to gray (walk's map
                # checks run this several times per tick).
                bgr = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
            else:
                bgr = cv2.cvtColor(crop, cv2.COLOR_RGB2BGR)
            template = _load_template(image, grayscale)
            if template is None:
                return None
            point = ImageLocator._match_best(bgr, template, confidence)
            if not point:
                return None
            return Box(
                int(region.left) + point[0],
                int(region.top) + point[1],
                template.shape[1],
                template.shape[0],
            )
        try:
            _box = pyautogui.locateOnScreen(
                image,
                region=(
                    int(region.left),
                    int(region.top),
                    int(region.width),
                    int(region.height),
                ),
                grayscale=grayscale,
                confidence=confidence,
            )
            return _box
        except Exception:
            return None

    @staticmethod
    def locate_window(
        header_image: str, footer_image: str, save_as: Optional[str] = None
    ) -> Optional[Box]:
        # NOTE: the footer search below intentionally keeps the original
        # per-100px region scan. A rewrite that matched the footer against
        # the full screenshot picked the wrong footer (another window's),
        # so the battle window rect was wrong. Correctness first; the
        # setup-time cost here is one-off, not per tick.
        header = ImageLocator.get_pos(header_image)
        if header is None:
            return None
        try:
            footer = None
            for i in range(int(Config.getMonitorHeight() - header.top) // 100):
                region = Box(
                    header.left,
                    header.top,
                    header.width,
                    (i + 1) * 100,
                )
                footer = ImageLocator.get_pos_on_region(footer_image, region)
                if footer is not None:
                    break
            if footer is None:
                region = Box(
                    header.left,
                    header.top,
                    header.width,
                    Config.getMonitorHeight() - header.top,
                )
                footer = ImageLocator.get_pos_on_region(footer_image, region)
            if footer is None:
                return None
            window = Box(
                header.left,
                header.top,
                footer.left + footer.width - header.left,
                footer.top + footer.height - header.top,
            )
            if save_as is not None:
                screenshot_path = f"{Dir.SESSION}/{save_as}.png"
                ImageLocator.screenshot(screenshot_path, region=window)
            return window
        except Exception as e:
            print(f"An error occurred: {e}")
            return None

    @staticmethod
    def locate_all_windows(
        header_image: str, footer_image: str, save_as: Optional[str] = None
    ) -> Optional[List[Box]]:
        windows: List[Box] = []
        try:
            for header in ImageLocator.get_all_pos(header_image):
                footer: Optional[Box] = None
                for i in range(
                    int(Config.getMonitorHeight() - header.top) // 100,
                ):
                    region = Box(
                        header.left,
                        header.top,
                        header.width,
                        (i + 1) * 100,
                    )
                    footer = ImageLocator.get_pos_on_region(
                        footer_image,
                        region,
                    )
                    if footer is not None:
                        break
                if footer is None:
                    region = Box(
                        header.left,
                        header.top,
                        header.width,
                        Config.getMonitorHeight() - header.top,
                    )
                    footer = ImageLocator.get_pos_on_region(
                        footer_image,
                        region,
                    )
                if isinstance(footer, Box):
                    window = Box(
                        header.left,
                        header.top,
                        footer.left + footer.width - header.left,
                        footer.top + footer.height - header.top,
                    )
                    if save_as is not None:
                        screenshot_path = f"{Dir.SESSION}/{save_as}{len(windows)}.png"
                        ImageLocator.screenshot(screenshot_path, region=window)
                    windows.append(window)
            return windows
        except Exception as e:
            print(f"An error occurred: {e}")
            return None
