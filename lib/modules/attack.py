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

# Width of the battle strip captured per tick. hasTarget samples the HP
# bar at battle.left + 26 (Pagodera) / +28..+32 (Tibia.com) and
# isAttacking reads the outline column at battle.left + 22 (+23 on
# Tibia.com, whose battle list sits further right), so a 40px-wide strip
# covers both with margin. A small region
# grab is far cheaper than a full-screen screenshot, and it is taken fresh
# every tick.
_BATTLE_STRIP_WIDTH = 40

# Last logged results, so diagnostics print on state change only instead
# of every tick.
_last_has_target: bool | None = None
_last_is_attacking: bool | None = None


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
    battle = GameUI.getBattleWindow()
    Console.log(
        f"Attack setup: battle box {int(battle.left)},{int(battle.top)} "
        f"{int(battle.width)}x{int(battle.height)}, target pixel "
        f"({_target_pixel_x},{_target_pixel_y}), attacking column "
        f"x={int(battle.left + _attacking_column_offset())} "
        f"({'Pagodera' if Config.getOTServer() else 'Tibia.com'})"
    )
    return True


def _target_pixel_offset() -> int:
    # First-row HP bar start, relative to battle.left. On Tibia.com the
    # bar's filled part starts at +28; +26 there is the bar's dark edge
    # (0,22,0 in a 2026-12-12 screenshot). hasTarget samples +28..+32
    # there. Pagodera's bar starts at +26 (single-pixel check).
    return 26 if Config.getOTServer() else 28


def _defTargetPixel() -> bool:
    battle = GameUI.getBattleWindow()
    if type(battle) == Box and battle.width > 0 and battle.height > 0:
        global _target_pixel_x
        global _target_pixel_y
        _target_pixel_x = int(battle.left + _target_pixel_offset())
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


def _is_bar_color(pixel) -> bool:
    # HP bar colors (green/yellow/orange/red/dark red, by HP%) are all
    # saturated: a large spread between the strongest and weakest
    # channel. The battle window background and empty bar track are
    # achromatic gray (spread ~0), and the bar's dark edge (0,22,0,
    # spread 22) stays below the threshold too.
    return max(pixel) - min(pixel) >= 40 and max(pixel) >= 50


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
    if Config.getOTServer():
        # Pagodera: original single-pixel check, unchanged.
        if frame is not None:
            _pixel = _frame_pixel(
                frame, frame_origin[0], frame_origin[1],
                _target_pixel_x, _target_pixel_y,
            )
            if _pixel is None:
                _pixel = ImageLocator.read_pixel(
                    _target_pixel_x, _target_pixel_y
                )
        else:
            _pixel = ImageLocator.read_pixel(_target_pixel_x, _target_pixel_y)
        if _pixel is None:
            return False
        _hasTarget = _pixel[0] > 90 or _pixel[1] > 90
    else:
        # Tibia.com: hasTarget means a creature is present, i.e. its HP
        # bar is drawn. The bar color varies with HP% (green, yellow,
        # orange, red, dark red), so test for "bar color", not green:
        # every bar color is saturated, while the window background and
        # the empty bar track are achromatic gray (~70,70,70). Sample
        # the bar's left end (+28..+32, filled even at low HP since the
        # bar depletes right-to-left) and require at least 2 of the 5
        # pixels to be bar-colored.
        if frame is None:
            frame, ox, oy = capture_battle_frame()
            frame_origin = (ox, oy)
        if frame is not None:
            _samples = [
                _frame_pixel(
                    frame, frame_origin[0], frame_origin[1],
                    _target_pixel_x + _dx, _target_pixel_y,
                )
                for _dx in range(5)
            ]
            _bar = [
                sp for sp in _samples
                if sp is not None and _is_bar_color(sp)
            ]
            _hasTarget = len(_bar) >= 2
            _pixel = f"bar samples {_samples} ({len(_bar)}/5 bar-colored)"
        else:
            # Capture failed: single direct read at the bar start,
            # same bar-color test (no 5x screenshot fallback).
            _pixel = ImageLocator.read_pixel(_target_pixel_x, _target_pixel_y)
            if _pixel is None:
                return False
            _hasTarget = _is_bar_color(_pixel)
            _pixel = f"bar pixel {_pixel}"
    if not _hasTarget:
        global _attack_start_time
        _attack_start_time = datetime(1, 1, 1)
        _log_has_target(False, _pixel)
        return False
    time = datetime.now() - _attack_start_time
    if time.seconds > 20 and time.seconds < 40:
        _log_has_target(False, _pixel)
        return False
    _log_has_target(True, _pixel)
    return True


def _log_has_target(result: bool, pixel) -> None:
    global _last_has_target
    if result != _last_has_target:
        _last_has_target = result
        Console.log(
            f"hasTarget: {result} (pixel {_target_pixel_x},"
            f"{_target_pixel_y} = {pixel})"
        )


def _attacking_column_offset() -> int:
    # Battle-list attack indicator column, relative to battle.left.
    # Tibia.com's client renders it 1px further right than Pagodera's.
    return 22 if Config.getOTServer() else 23


def _is_attack_indicator(pixel) -> bool:
    # Pagodera marks the attacked row with a bright red frame (R>250).
    return pixel[0] > 250


def _is_red_outline(pixel) -> bool:
    # Tibia.com marks the creature being attacked with a dark-red
    # outline around its battle-list icon (R up to 166 in a 2026-12-12
    # screenshot; R>=90 and R>2*G). ONLY that red outline counts: a
    # black frame means the creature is merely selected, not being
    # attacked, and must not trigger isAttacking. The caller requires
    # a >=10px consecutive run in one frame-edge column, so scattered
    # red sprite pixels inside the icon cannot trigger it.
    return pixel[0] >= 90 and pixel[0] > 2 * pixel[1]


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
            _log_is_attacking(False, "attack timeout")
            return False
        battle = GameUI.getBattleWindow()
        if battle is None or battle.width <= 0 or battle.height <= 0:
            return False
        column_x = int(battle.left + _attacking_column_offset())
        if Config.getOTServer():
            rows = [int(battle.top + (i * 20)) for i in range(int(battle.height / 20))]
            for row_y in rows:
                _pixel = _frame_pixel(
                    frame, frame_origin[0], frame_origin[1], column_x, row_y
                )
                if _pixel is None:
                    continue
                if _is_attack_indicator(_pixel):
                    _log_is_attacking(
                        True, f"column x={column_x} pixel at y={row_y} = {_pixel}"
                    )
                    return True
        else:
            # Tibia.com: being attacked shows as a dark-red outline
            # around the creature icon; its right edge is a ~20px
            # vertical run in columns +23..+25. Scan every row of
            # those columns (strip already in memory) and require a
            # >=10px consecutive red run in one column, so stray red
            # sprite pixels cannot false-positive. The scan stays on
            # the frame edge, never the icon interior. A black frame
            # (selected, not attacked) never counts.
            for scan_x in range(column_x, column_x + 3):
                run = 0
                run_start = None
                for row_y in range(
                    int(battle.top), int(battle.top + battle.height)
                ):
                    _pixel = _frame_pixel(
                        frame, frame_origin[0], frame_origin[1], scan_x, row_y
                    )
                    if _pixel is not None and _is_red_outline(_pixel):
                        if run == 0:
                            run_start = row_y
                        run += 1
                    else:
                        run = 0
                        run_start = None
                    if run >= 10:
                        _log_is_attacking(
                            True,
                            f"column x={scan_x} red outline run "
                            f"y={run_start}..{row_y}",
                        )
                        return True
        time.sleep(0.05)
    _log_is_attacking(False, "no red outline in column")
    return False


def _log_is_attacking(result: bool, detail: str) -> None:
    global _last_is_attacking
    if result != _last_is_attacking:
        _last_is_attacking = result
        Console.log(f"isAttacking: {result} ({detail})")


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
