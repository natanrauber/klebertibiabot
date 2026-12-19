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

# Walk scan throttle + shared map capture (2026-12-14 CPU
# saturation): walk() used to run on every main-loop tick whenever
# no waypoint click had set the cooldown -- each run doing up to
# four separate region captures + template matches (reached /
# visible / stuck / locate). Against a black BattlEye screen
# fallback nothing ever matched, so that repeated ~30x/s and
# saturated the CPU. Now: at most one scan per interval, and all
# matches in a scan share one captured map region (also the legit
# screen-source path: one pyautogui region grab instead of four
# locateOnScreen calls).
_WALK_SCAN_INTERVAL = 0.25
_last_walk_scan_at = 0.0
_map_shot = None
_map_shot_at = 0.0
_map_shot_box = None


def _map_screenshot():
    """The map region as an RGB array, captured at most once per
    scan interval and shared by every match in the scan. None when
    capture is unavailable (OBS outage) -- callers must not click
    or rotate waypoints on None."""
    global _map_shot, _map_shot_at, _map_shot_box
    box = GameUI.getMap()
    now = time.monotonic()
    if (
        _map_shot is not None
        and _map_shot_box == box
        and now - _map_shot_at < _WALK_SCAN_INTERVAL
    ):
        return _map_shot
    _map_shot = ImageLocator.screenshot_region_rgb(box)
    _map_shot_at = now
    _map_shot_box = box
    return _map_shot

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
    shot = _map_screenshot()
    if shot is None:
        return None
    return ImageLocator.get_pos_on_region(
        image,
        GameUI.getMap(),
        grayscale=True,
        screenshot=shot,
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
        shot = _map_screenshot()
        if shot is None:
            return None
        # Slice the shared map capture to the center region;
        # get_pos_on_region treats `screenshot` as that region's
        # crop, so coordinates stay correct without a new capture.
        _map = GameUI.getMap()
        _x0 = max(0, int(_region.left) - int(_map.left))
        _y0 = max(0, int(_region.top) - int(_map.top))
        _crop = shot[_y0:_y0 + size, _x0:_x0 + size]
        if _crop.shape[0] == 0 or _crop.shape[1] == 0:
            return None
        return ImageLocator.get_pos_on_region(
            image,
            region=_region,
            grayscale=True,
            screenshot=_crop,
        )


def _getWaypointName(image: str) -> str:
    aux = image.split(".")[0]
    aux = aux.split("/")
    aux = aux[len(aux) - 1]
    return aux


def _walk(box: Box) -> None:
    if Status.is_paused():
        return
    if not Mouse.wait_for_unlock():
        Console.log("walk skipped: mouse lock not released in time")
        return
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
    _box = _locateOnMap(_waypoint)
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
        _box = _locateOnMap(_last_map_view)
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
    if not Mouse.wait_for_unlock():
        Console.log("ladder use skipped: mouse lock not released in time")
        return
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
    if not Mouse.wait_for_unlock():
        Console.log("rope use skipped: mouse lock not released in time")
        return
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
    # Capture unavailable (OBS outage): pause safely -- no clicks,
    # no waypoint rotation, no template matching against a black
    # screen fallback. capture_ready() retries OBS periodically
    # and walk resumes on its own when it returns.
    if not ImageLocator.capture_ready():
        return
    # Throttle scans: a not-found waypoint used to re-scan (four
    # captures + matches) every main-loop tick.
    global _last_walk_scan_at
    _now = time.monotonic()
    if _now - _last_walk_scan_at < _WALK_SCAN_INTERVAL:
        return
    _last_walk_scan_at = _now
    if _map_screenshot() is None:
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
