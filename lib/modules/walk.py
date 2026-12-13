import time
from datetime import datetime

from pyscreeze import Box

from lib.config import ROPE_KEY, STOP_ALL_ACTIONS_KEY, Config
from lib.modules.attack import attack, disable_attack, enable_attack, hasTarget
from lib.modules.unstuck import destroy_items, rope_all, stack_items
from lib.utils.console import Console
from lib.utils.dir import Dir
from lib.utils.image_locator import ImageLocator
from lib.utils.interface import GameUI
from lib.utils.keyboard import Keyboard
from lib.utils.mouse import Mouse
from lib.utils.status import Status

_lastWalkTime = None
_walk_cooldown = 1

_try = 0

# Unstuck behavior disabled for now (Natan, 2026-12-12 OBS test): Walk
# was tracking waypoints correctly, then the unstuck path kicked in
# (destroy_items from _reachedLastWaypoint at _try == 10) and the bot
# "freaked out" and crashed. Keep every unstuck entry point gated off
# until it is revisited; flip this back to True to re-enable.
UNSTUCK_ENABLED = False

_unstuck_disabled_logged = False


def _log_unstuck_disabled(action: str) -> None:
    global _unstuck_disabled_logged
    if not _unstuck_disabled_logged:
        _unstuck_disabled_logged = True
        Console.log(
            f"Unstuck disabled (UNSTUCK_ENABLED=False), skipping {action}"
        )


def getHuntList() -> list[str]:
    hunt_list = Dir.getFolders(Dir.WAYPOINTS, fullPath=False)
    hunt_list.insert(0, "")
    return hunt_list


selected_hunt_dir: str = ""
_waypoints = []


def setHunt(value: str):
    global selected_hunt_dir
    selected_hunt_dir = f"{Dir.WAYPOINTS}/{value}/"
    global _waypoints
    _waypoints = Dir.getFiles(selected_hunt_dir)


def _locateOnMap(image: str) -> Box | None:
    return ImageLocator.get_pos_on_region(
        image,
        GameUI.getMap(),
        grayscale=True,
    )


def _locateOnMapCenter(image: str, size: int = 28) -> Box | None:
    if type(GameUI.getMap()) == Box:
        _centerx = int(GameUI.getMap().left + (GameUI.getMap().width / 2))
        _centery = int(GameUI.getMap().top + (GameUI.getMap().height / 2))
        _region = Box(
            int(_centerx - (size / 2)),
            int(_centery - (size / 2)),
            size,
            size,
        )
        return ImageLocator.get_pos_on_region(
            image,
            region=_region,
            grayscale=True,
        )


def _getWaypointName(image: str) -> str:
    aux = image.split(".")[0]
    aux = aux.split("/")
    aux = aux[len(aux) - 1]
    return aux


def _walk(box: Box) -> None:
    if Status.is_paused():
        return
    if Mouse.is_locked():
        time.sleep(0.1)
        return _walk(box)
    # Keyboard.press(STOP_ALL_ACTIONS_KEY)
    # time.sleep(0.5)
    Mouse.lock(True)
    _initPos = Mouse.get_pos()
    Mouse.click_left((box.left + 3, box.top + 3))
    Mouse.set_pos(_initPos, useOffSet=False)
    Mouse.lock(False)
    global _lastWalkTime
    _lastWalkTime = datetime.now()
    global _try
    _try = _try + 1


def walkOnCooldown():
    if _lastWalkTime is None:
        return False
    return (datetime.now() - _lastWalkTime).seconds < _walk_cooldown


def _repeatLastWaypoint():
    _waypoint = _waypoints[len(_waypoints) - 1]
    _waypoints.remove(_waypoint)
    _waypoints.insert(0, _waypoint)

    global _maybe_stuck
    _maybe_stuck = True
    ImageLocator.screenshot(
        f"{Dir.TEMP}/last_map_view.png",
        region=GameUI.getMap(),
    )


def _reachedLastWaypoint():
    _waypoint = _waypoints[len(_waypoints) - 1]
    _name = _getWaypointName(_waypoint)
    _box = None

    if _try == 10:
        if not UNSTUCK_ENABLED:
            _log_unstuck_disabled("stack/destroy items")
            # Fall through to the normal reached check below so
            # waypoint progression continues without unstuck.
        else:
            for _ in range(5):
                stack_items()
                time.sleep(0.5)
            for _ in range(3):
                destroy_items()
            for _ in range(5):
                stack_items()
                time.sleep(0.5)
            return True

    if "stairs" in _name or "hole" in _name:
        return not _isLastWaypointVisible()
    elif "ladder" in _name or "ropespot" in _name:
        if not _isLastWaypointVisible():
            return True
        _box = _locateOnMapCenter(_waypoint, size=8)
    else:
        _box = _locateOnMapCenter(_waypoint)

    return isinstance(_box, Box)


def _isLastWaypointVisible():
    _waypoint = _waypoints[len(_waypoints) - 1]
    _box = ImageLocator.get_pos_on_region(
        _waypoint,
        GameUI.getMap(),
        grayscale=True,
    )
    if isinstance(_box, Box):
        return True
    return False


_maybe_stuck = False


def _maybeStuck():
    global _maybe_stuck
    return _maybe_stuck


def _isStuck():
    if _maybeStuck():
        # last_map_view.png is a crop of the map region itself, so
        # match it inside the map region only. The old get_pos()
        # took a full-monitor screenshot and matchTemplate over
        # 1366x768 every walk tick -- a major CPU cost for a
        # yes/no "map unchanged" check.
        _last_map_view = f"{Dir.TEMP}/last_map_view.png"
        _box = ImageLocator.get_pos_on_region(
            _last_map_view,
            GameUI.getMap(),
            grayscale=True,
        )
        if isinstance(_box, Box):
            return True
    return False


def _unstuck():
    global _maybe_stuck
    _maybe_stuck = False
    if not UNSTUCK_ENABLED:
        _log_unstuck_disabled("unstuck attack")
        return
    if hasTarget():
        attack()


def _checkLastWaypointSpecial():
    _waypoint = _waypoints[len(_waypoints) - 1]

    if "ladder" in _getWaypointName(_waypoint):
        if _isLastWaypointVisible():
            _useLadder()
    if "ropespot" in _getWaypointName(_waypoint):
        if _isLastWaypointVisible():
            _useRope()
    if "enable_attack" in _getWaypointName(_waypoint):
        enable_attack()
    elif "disable_attack" in _getWaypointName(_waypoint):
        disable_attack()


def _useLadder() -> None:
    if Mouse.is_locked():
        time.sleep(0.1)
        return _useLadder()
    Keyboard.press(STOP_ALL_ACTIONS_KEY)
    time.sleep(0.5)
    Mouse.lock(True)
    _initPos = Mouse.get_pos()
    Mouse.click_left(
        (
            Config.getScreenCenterX(),
            Config.getScreenCenterY(),
        ),
    )
    Mouse.set_pos(_initPos, useOffSet=False)
    Mouse.lock(False)


def _useRope() -> None:
    if Mouse.is_locked():
        time.sleep(0.1)
        return _useRope()
    if _try == 10 and UNSTUCK_ENABLED:
        return rope_all()
    if _try == 10:
        _log_unstuck_disabled("rope_all")
    Keyboard.press(STOP_ALL_ACTIONS_KEY)
    time.sleep(0.5)
    Mouse.lock(True)
    _initPos = Mouse.get_pos()
    Keyboard.press(ROPE_KEY)
    Mouse.click_left(
        (
            Config.getScreenCenterX(),
            Config.getScreenCenterY(),
        ),
    )
    Mouse.set_pos(_initPos, useOffSet=False)
    Mouse.lock(False)


def walk():
    if len(_waypoints) == 0:
        Console.log("No hunt selected")
        return
    if _lastWalkTime is not None:
        if _reachedLastWaypoint():
            _checkLastWaypointSpecial()
            global _try
            _try = 0
        else:
            if _isLastWaypointVisible():
                if _isStuck():
                    if UNSTUCK_ENABLED:
                        return _unstuck()
                    # Unstuck disabled: clear the stuck flag and keep
                    # walking to the next waypoint normally instead of
                    # returning early or re-arming the stuck check.
                    global _maybe_stuck
                    _maybe_stuck = False
                    _log_unstuck_disabled("unstuck")
                else:
                    _repeatLastWaypoint()
    _waypoint = _waypoints[0]
    _box = _locateOnMap(_waypoint)
    if isinstance(_box, Box):
        _map = GameUI.getMap()
        Console.log(
            f"walking to waypoint {_getWaypointName(_waypoint)} "
            f"(map box {_map.left},{_map.top} {_map.width}x{_map.height}, "
            f"waypoint at {_box.left},{_box.top}, "
            f"click {_box.left + 3},{_box.top + 3})"
        )
        _walk(_box)
    _waypoints.remove(_waypoint)
    _waypoints.append(_waypoint)
