import time
from datetime import datetime

from pyscreeze import Box

from lib.config import ATTACK_KEY, STOP_ALL_ACTIONS_KEY, Config
from lib.modules.loot import setHasLoot
from lib.utils.console import Console
from lib.utils.image_locator import ImageLocator
from lib.utils.interface import GameUI
from lib.utils.keyboard import Keyboard
from lib.utils.status import Status

_enabled = True  # local controller, keep this on
# Set by setupAttack()/_defTargetPixel() once the battle window is
# located. None until then: hasTarget() is also called cross-module
# (walk._unstuck) when Attack was never enabled, so it must treat
# "not located yet" as "no target", never crash the main loop.
_target_pixel_x: int | None = None
_target_pixel_y: int | None = None
_attack_start_time = datetime.now()

# Width of the battle strip captured per tick. hasTarget reads the pixel at
# battle.left + 26 and isAttacking reads the column at battle.left + 22
# (+23 on Tibia.com, whose battle list sits 1px further right), so a
# 40px-wide strip covers both with margin. A small region grab is far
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


def _defTargetPixel() -> bool:
    battle = GameUI.getBattleWindow()
    if type(battle) == Box and battle.width > 0 and battle.height > 0:
        global _target_pixel_x
        global _target_pixel_y
        _target_pixel_x = int(battle.left + 26)
        _target_pixel_y = int(battle.top + 32)
        return True
    return False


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
    if battle is None or battle.width <= 0 or battle.height <= 0:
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
    if _target_pixel_x is None or _target_pixel_y is None:
        # Attack setup never ran (e.g. Walk-only run calling in from
        # walk._unstuck). Locate lazily if the battle window is known;
        # otherwise there is no target pixel to read yet.
        if not _defTargetPixel():
            return False
    # frame is the current tick's battle strip (from capture_battle_frame).
    # Reading from it costs a memory lookup instead of a full-screen
    # screenshot per call. Without a frame, fall back to a direct read
    # through ImageLocator.read_pixel so the OBS capture source is
    # honoured (pyautogui.pixel would read the real, black, screen).
    if frame is not None:
        _pixel = _frame_pixel(
            frame, frame_origin[0], frame_origin[1],
            _target_pixel_x, _target_pixel_y,
        )
        if _pixel is None:
            _pixel = ImageLocator.read_pixel(_target_pixel_x, _target_pixel_y)
    else:
        _pixel = ImageLocator.read_pixel(_target_pixel_x, _target_pixel_y)
    if _pixel is None:
        return False
    _hasTarget = _pixel[0] > 90 or _pixel[1] > 90
    if not _hasTarget:
        global _attack_start_time
        _attack_start_time = datetime(1, 1, 1)
        return False
    time = datetime.now() - _attack_start_time
    if time.seconds > 20 and time.seconds < 40:
        return False
    return True


def _attacking_column_offset() -> int:
    # Battle-list attack indicator column, relative to battle.left.
    # Tibia.com's client renders it 1px further right than Pagodera's.
    return 22 if Config.getOTServer() else 23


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
        if (datetime.now() - _attack_start_time).seconds > 20:
            Keyboard.press(STOP_ALL_ACTIONS_KEY)
            return False
        battle = GameUI.getBattleWindow()
        if battle is None or battle.width <= 0 or battle.height <= 0:
            return False
        for i in range(int(battle.height / 20)):
            _pixel = _frame_pixel(
                frame,
                frame_origin[0],
                frame_origin[1],
                int(battle.left + _attacking_column_offset()),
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
