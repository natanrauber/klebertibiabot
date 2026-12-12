from functools import partial
from typing import List, Optional

import cv2
import numpy as np
import pyautogui
from PIL import ImageGrab
from pyscreeze import Box

from lib.config import Config
from lib.utils.dir import Dir

ImageGrab.grab = partial(ImageGrab.grab, all_screens=True)

# Templates are fixed files; loading each one once instead of re-reading
# (cv2.imread + PNG decode) on every match is a free win. Keyed by
# (path, grayscale).
_template_cache: dict = {}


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
    def screenshot_bgr():
        """The selected monitor as a BGR numpy array (the format
        get_pos/get_all_pos match against). One screenshot; callers that
        match several templates share the result instead of screenshotting
        once per template."""
        screenshot = ImageLocator.screenshot()
        return cv2.cvtColor(np.array(screenshot), cv2.COLOR_RGB2BGR)

    @staticmethod
    def screenshot_rgb():
        """The selected monitor as an RGB numpy array, for reading pixel
        values in memory (see pixel_at). RGB matches pyautogui.pixel."""
        return np.array(ImageLocator.screenshot())

    @staticmethod
    def screenshot_region_rgb(region: Box) -> Optional[np.ndarray]:
        """Capture a small region as an RGB NumPy array.

        region is a Box(left, top, width, height) in virtual-screen
        coordinates. Returns an RGB array (same values as pyautogui.pixel).
        A small region grab is far cheaper than a full-screen one, which is
        what the per-tick state checks use. Returns None on any failure.
        """
        try:
            left = int(region.left)
            top = int(region.top)
            width = int(region.width)
            height = int(region.height)
            if width <= 0 or height <= 0:
                return None
            image = pyautogui.screenshot(region=(left, top, width, height))
            if image is None:
                return None
            return np.array(image)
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
        res = cv2.matchTemplate(bgr_array, template, cv2.TM_CCOEFF_NORMED)
        loc = np.where(res >= confidence)
        return list(zip(loc[1], loc[0]))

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
        template = _load_template(image, grayscale)
        if template is None:
            return None
        points = ImageLocator._match(screenshot, template, confidence)
        if points:
            # Match coordinates are relative to the captured monitor
            # region; convert them to virtual screen coordinates.
            left = points[0][0] + Config.getMonitorX()
            top = points[0][1] + Config.getMonitorY()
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
    ) -> Optional[Box]:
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
            # header.top is a virtual-screen coordinate, so the space
            # below it runs to the monitor's bottom edge
            # (getMonitorY() + getMonitorHeight()), not to
            # getMonitorHeight() alone.
            remaining_height = (
                Config.getMonitorY() + Config.getMonitorHeight() - header.top
            )
            for i in range(int(remaining_height) // 100):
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
                    remaining_height,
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
                # See locate_window: header.top is virtual-screen, so
                # measure to the monitor's bottom edge.
                remaining_height = (
                    Config.getMonitorY()
                    + Config.getMonitorHeight()
                    - header.top
                )
                for i in range(int(remaining_height) // 100):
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
                        remaining_height,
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
