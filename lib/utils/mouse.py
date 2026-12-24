import random
import threading
import time
from ctypes import windll
from typing import Any, Optional

import win32api
import win32con

from lib.config import Config
from lib.utils.console import Console
from lib.utils.input_lock import activate_tibia, input_allowed, input_lock
from lib.utils.math import Math


class Mouse:

    _lock: bool = False
    _lock_owner: int | None = None
    _lock_depth: int = 0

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
    def lock(value: bool) -> None:
        """Sequence lock: lock(True) acquires the shared input
        arbiter, so walk/loot/clean sequences cannot interleave
        with heal/stats input from other threads; the holding
        thread re-enters freely (RLock). BlockInput behaviour
        is unchanged. lock(False) from a non-owner is ignored
        instead of raising into the caller."""
        if value:
            input_lock.acquire()
            Mouse._lock_owner = threading.get_ident()
            Mouse._lock_depth += 1
        elif Mouse._lock_owner == threading.get_ident() and Mouse._lock_depth:
            Mouse._lock_depth -= 1
        else:
            return
        Mouse._lock = Mouse._lock_depth > 0
        try:
            windll.user32.BlockInput(Mouse._lock)
        except Exception as error:  # noqa: BLE001 - never kill the loop
            Mouse._log_error_once("BlockInput", error)
        if not value:
            if Mouse._lock_depth == 0:
                Mouse._lock_owner = None
            input_lock.release()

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
        with input_lock:
            Mouse._set_pos(end_pos, duration, useOffSet)

    @staticmethod
    def _set_pos(end_pos, duration=0.1, useOffSet=None) -> None:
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
        with input_lock:
            if not input_allowed():
                return
            activate_tibia()
            Mouse.set_pos(pos, duration=duration)
            Mouse._mouse_event(win32con.MOUSEEVENTF_LEFTDOWN)
            Mouse._mouse_event(win32con.MOUSEEVENTF_LEFTUP)

    @staticmethod
    def press_left(pos: tuple[Any, Any]) -> None:
        with input_lock:
            if not input_allowed():
                return
            activate_tibia()
            Mouse.set_pos(pos)
            Mouse._mouse_event(win32con.MOUSEEVENTF_LEFTDOWN)

    @staticmethod
    def release_left(pos: tuple[Any, Any]) -> None:
        # Always allowed: a held button must never stay stuck
        # because pause/disconnect hit mid-drag.
        with input_lock:
            activate_tibia()
            Mouse.set_pos(pos)
            Mouse._mouse_event(win32con.MOUSEEVENTF_LEFTUP)

    @staticmethod
    def drag_left(start: tuple[Any, Any], end: tuple[Any, Any]) -> None:
        with input_lock:
            if not input_allowed():
                return
            Mouse.press_left(start)
            Mouse.release_left(end)
