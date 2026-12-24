import random
import time
from ctypes import windll
from typing import Any, Optional

import win32api
import win32con

from lib.config import Config
from lib.utils.console import Console
from lib.utils.math import Math
from lib.utils.window_manager import WindowManager


class Mouse:

    _lock: bool = False

    # Operations that already logged a win32 failure, so a persistent
    # failure (e.g. GetCursorPos access denied, error 5, from UIPI /
    # integrity-level mismatch with the Tibia client) logs once instead
    # of spamming every tick. 2026-12-12 OBS test: that error escaped
    # set_pos -> click_left -> destroy_items and killed the main loop
    # thread. No win32 call in here may raise into callers.
    _errors_logged: set[str] = set()

    @staticmethod
    def _log_error_once(operation: str, error: Exception) -> None:
        if operation not in Mouse._errors_logged:
            Mouse._errors_logged.add(operation)
            Console.log(
                f"Mouse: {operation} failed ({error}); "
                "continuing without it"
            )

    @staticmethod
    def is_locked() -> bool:
        return Mouse._lock

    @staticmethod
    def wait_for_unlock(timeout: float = 15.0, interval: float = 0.1) -> bool:
        """Wait (bounded) for the mouse lock to be released.

        Polls every `interval` seconds for up to `timeout` seconds.
        Returns True if the lock is free, False if it is still held
        after the timeout. Bounded so a stuck lock degrades gracefully
        instead of recursing until RecursionError kills the thread.
        """
        attempts = max(1, int(timeout / interval))
        for _ in range(attempts):
            if not Mouse.is_locked():
                return True
            time.sleep(interval)
        return not Mouse.is_locked()

    @staticmethod
    def lock(value: bool) -> None:
        Mouse._lock = value
        try:
            windll.user32.BlockInput(value)
        except Exception as error:  # noqa: BLE001 - never kill the loop
            Mouse._log_error_once("BlockInput", error)

    @staticmethod
    def get_pos() -> Optional[tuple[Any, Any]]:
        try:
            return win32api.GetCursorPos()
        except Exception as error:  # noqa: BLE001 - pywintypes.error etc.
            Mouse._log_error_once("GetCursorPos", error)
            return None

    @staticmethod
    def _set_cursor_pos(pos: tuple[Any, Any]) -> bool:
        try:
            win32api.SetCursorPos(pos)
            return True
        except Exception as error:  # noqa: BLE001 - never kill the loop
            Mouse._log_error_once("SetCursorPos", error)
            return False

    @staticmethod
    def _mouse_event(event: int) -> bool:
        try:
            win32api.mouse_event(event, 0, 0)  # type: ignore
            return True
        except Exception as error:  # noqa: BLE001 - never kill the loop
            Mouse._log_error_once("mouse_event", error)
            return False

    @staticmethod
    def set_pos(
        end_pos: Optional[tuple[Any, Any]],
        duration: float = 0.1,
        useOffSet: Optional[bool] = None,
    ) -> None:
        if end_pos is None:
            # Caller is restoring a position get_pos() could not read;
            # there is nowhere to restore to.
            return
        if useOffSet is None:
            # The +350/+397 Y offset belongs to the old Tibia.com
            # screen-capture workflow: templates were located on the
            # OBS *projector* window and clicks had to be shifted down
            # onto the real client window. With the OBS Virtual Camera
            # source the frame is composited at the real client-area
            # position, so located coordinates are already absolute
            # screen coordinates — applying the projector offset there
            # shifts every click ~397px too low (2026-12-12 test: bot
            # could see, clicked the wrong places).
            useOffSet = (
                not Config.getOTServer()
                and Config.getCaptureSource() != "obs"
            )
        if Config.getOTServer():
            Mouse._set_cursor_pos(end_pos)
        else:
            if useOffSet:
                offSet: int = 350
                if not Config.getVisibleTaskbar():
                    offSet += 47
                end_pos = (end_pos[0], end_pos[1] + offSet)
            start_pos = Mouse.get_pos()
            if start_pos is None:
                # Cannot read the current position (e.g. GetCursorPos
                # access denied): skip the bezier interpolation and
                # move straight to the target.
                Mouse._set_cursor_pos(end_pos)
                return
            start_time = time.time()
            while time.time() - start_time < duration:
                elapsed_time = time.time() - start_time
                t = min(elapsed_time / duration, 1.0)
                # Calculate point on bezier curve
                new_x, new_y = Math.bezier_curve(start_pos, end_pos, t)
                # Add noise to the curve
                noise_x = random.randint(-10, 10)
                noise_y = random.randint(-10, 10)
                new_x += noise_x
                new_y += noise_y
                if not Mouse._set_cursor_pos((new_x, new_y)):
                    return
            Mouse._set_cursor_pos(end_pos)

    @staticmethod
    def click_left(pos: tuple[Any, Any], duration: float = 0.1) -> None:
        WindowManager.activate("Tibia -")
        Mouse.set_pos(pos, duration=duration)
        Mouse._mouse_event(win32con.MOUSEEVENTF_LEFTDOWN)
        Mouse._mouse_event(win32con.MOUSEEVENTF_LEFTUP)

    @staticmethod
    def press_left(pos: tuple[Any, Any]) -> None:
        WindowManager.activate("Tibia -")
        Mouse.set_pos(pos)
        Mouse._mouse_event(win32con.MOUSEEVENTF_LEFTDOWN)

    @staticmethod
    def release_left(pos: tuple[Any, Any]) -> None:
        WindowManager.activate("Tibia -")
        Mouse.set_pos(pos)
        Mouse._mouse_event(win32con.MOUSEEVENTF_LEFTUP)

    @staticmethod
    def drag_left(start: tuple[Any, Any], end: tuple[Any, Any]) -> None:
        WindowManager.activate("Tibia -")
        Mouse.press_left(start)
        Mouse.release_left(end)
