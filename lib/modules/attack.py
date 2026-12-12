import time
from datetime import datetime

import pyautogui
from pyscreeze import Box

from lib.config import ATTACK_KEY, STOP_ALL_ACTIONS_KEY
from lib.modules.loot import setHasLoot
from lib.utils.console import Console
from lib.utils.image_locator import ImageLocator
from lib.utils.interface import GameUI
from lib.utils.keyboard import Keyboard
from lib.utils.status import Status

_enabled = True  # local controller, keep this on
_target_pixel_x: int
_target_pixel_y: int
# None means no attack is in progress. (A datetime(1, 1, 1) sentinel made
# elapsed-time checks depend on the wall-clock time of day.)
_attack_start_time = None

# Width of the battle strip captured per tick. hasTarget reads the pixel at
# battle.left + 26 and isAttacking reads the column at battle.left + 22,
# so a 40px-wide strip covers both with margin. A small region grab is far
# cheaper than a full-screen screenshot, and it is taken fresh every tick.
_BATTLE_STRIP_WIDTH = 40


def isAttackEnabled():
    global _enabled
    return _enabled


def enable_attack():
    global _enabled
    if not _enabled:
        _enabled = True
        Console.log("attack enabled")


def disable_attack():
    global _enabled
    if _enabled:
        _enabled = False
        Console.log("attack disabled")


def setupAttack() -> bool:
    if not GameUI.locateBattleWindow():
        return False
    _defTargetPixel()
    return True


def _defTargetPixel():
    if type(GameUI.getBattleWindow()) == Box:
        global _target_pixel_x
        global _target_pixel_y
        _target_pixel_x = int(GameUI.getBattleWindow().left + 26)
        _target_pixel_y = int(GameUI.getBattleWindow().top + 32)


def capture_battle_frame():
    """Capture a fresh RGB strip of the battle window for this tick.

    Returns (frame, origin_x, origin_y): frame is an RGB NumPy array of a
    narrow strip (battle.left .. battle.left + 40, battle.top ..
    battle.top + battle.height) and (origin_x, origin_y) is the strip's
    top-left in virtual-screen coordinates. Returns (None, 0, 0) when the
    battle window is not located or the capture fails. The caller takes
    one frame per tick and shares it between hasTarget and isAttacking, so
    no check reads a frame from a previous tick.
    """
    battle = GameUI.getBattleWindow()
    if battle is None:
        return None, 0, 0
    region = Box(
        int(battle.left),
        int(battle.top),
        _BATTLE_STRIP_WIDTH,
        int(battle.height),
    )
    frame = ImageLocator.screenshot_region_rgb(region)
    if frame is None:
        return None, 0, 0
    return frame, int(battle.left), int(battle.top)


def _frame_pixel(frame, origin_x, origin_y, x, y):
    """(R, G, B) at virtual-screen (x, y) in a battle strip frame, or None
    when the point is outside the captured strip."""
    if frame is None:
        return None
    fx = int(x) - origin_x
    fy = int(y) - origin_y
    if fx < 0 or fy < 0:
        return None
    if fy >= frame.shape[0] or fx >= frame.shape[1]:
        return None
    px = frame[fy, fx]
    return (int(px[0]), int(px[1]), int(px[2]))


def hasTarget(frame=None, frame_origin=(0, 0)):
    global _target_pixel_x
    global _target_pixel_y
    # frame is the current tick's battle strip (from capture_battle_frame).
    # Reading from it costs a memory lookup instead of a full-screen
    # screenshot per call. Without a frame, fall back to a direct read.
    if frame is not None:
        _pixel = _frame_pixel(
            frame, frame_origin[0], frame_origin[1],
            _target_pixel_x, _target_pixel_y,
        )
        if _pixel is None:
            _pixel = pyautogui.pixel(_target_pixel_x, _target_pixel_y)
    else:
        _pixel = pyautogui.pixel(_target_pixel_x, _target_pixel_y)
    _hasTarget = _pixel[0] > 90 or _pixel[1] > 90
    if not _hasTarget:
        global _attack_start_time
        _attack_start_time = None
        return False
    if _attack_start_time is not None:
        elapsed = (datetime.now() - _attack_start_time).total_seconds()
        if 20 < elapsed < 40:
            return False
    return True


def isAttacking(frame=None, frame_origin=(0, 0)):
    # Without a frame, capture a fresh battle strip (one small region grab)
    # instead of a full-screen screenshot per pixel. Both passes read from
    # the same frame; the next tick re-captures, so the data is at most one
    # tick old.
    if frame is None:
        frame, ox, oy = capture_battle_frame()
        frame_origin = (ox, oy)
        if frame is None:
            return False
    for _ in range(2):
        if (
            _attack_start_time is None
            or (datetime.now() - _attack_start_time).total_seconds() > 20
        ):
            Keyboard.press(STOP_ALL_ACTIONS_KEY)
            return False
        battle = GameUI.getBattleWindow()
        for i in range(int(battle.height / 20)):
            _pixel = _frame_pixel(
                frame,
                frame_origin[0],
                frame_origin[1],
                int(battle.left + 22),
                int(battle.top + (i * 20)),
            )
            if _pixel is None:
                continue
            if _pixel[0] > 250:
                return True
        time.sleep(0.05)
    return False


def attack():
    if Status.is_paused():
        return
    Keyboard.press(STOP_ALL_ACTIONS_KEY)
    time.sleep(0.5)
    global _attack_start_time
    _attack_start_time = datetime.now()
    Console.log("attacking...")
    Keyboard.press(ATTACK_KEY)
    setHasLoot(True)
    time.sleep(0.1)
