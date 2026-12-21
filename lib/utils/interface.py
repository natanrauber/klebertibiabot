from typing import List, Optional

from pyscreeze import Box

from lib.config import Config
from lib.utils.console import Console
from lib.utils.dir import Dir
from lib.utils.image_locator import ImageLocator

# battle (resolved at call time: the image folder follows the selected server)
def _battle_window_header() -> str:
    return f"{Dir.INTERFACE}/battle_window_title.png"


def _battle_window_footer() -> str:
    return f"{Dir.INTERFACE}/window_footer.png"


battle_window: Box = Box(0, 0, 0, 0)

# stats
def _stop_button() -> str:
    return f"{Dir.INTERFACE}/stop_button.png"


stats_window: Box = Box(0, 0, 0, 0)

# screen center
def _local_chat() -> str:
    return f"{Dir.INTERFACE}/local_chat.png"


def _store_button1() -> str:
    return f"{Dir.INTERFACE}/store_button1.png"


def _store_button2() -> str:
    return f"{Dir.INTERFACE}/store_button2.png"


def _store_button3() -> str:
    return f"{Dir.INTERFACE}/store_button3.png"


game_window: Box = Box(0, 0, 0, 0)
center_sqm: Box = Box(0, 0, 0, 0)

# containers
def _container_window_footer() -> str:
    return f"{Dir.INTERFACE}/window_footer.png"


container_window_list: List[Box] = []
selected_container: str = ""

# health bar
def _health_bar_list() -> list[str]:
    return Dir.getFiles(Dir.HEALTH)


health_bar: Box = Box(0, 0, 0, 0)

# map
def _map_controls() -> str:
    return f"{Dir.INTERFACE}/map_controls.png"


map: Box = Box(0, 0, 0, 0)

# slots
def _empty_ring_slot() -> str:
    return f"{Dir.INTERFACE}/empty_ring_slot.png"


ring_slot: Box = Box(0, 0, 0, 0)


def _connection_lost_dialog() -> str:
    return f"{Dir.INTERFACE}/connection_lost.png"


class GameUI:
    @staticmethod
    def connection_lost_template() -> str:
        """The modal 'Connection lost' dialog (331x152) shown
        when the game server connection drops. Resolved per
        server: Tibia.com's dialog is textured, Pagodera's is
        flat dark, so each folder carries its exact image.
        It overlays the frozen game screen, so the in-game anchors below can
        still match behind it -- session.py checks this first.
        Detection only: the bot never clicks its Ok button."""
        return _connection_lost_dialog()

    @staticmethod
    def session_anchor_templates() -> list[str]:
        """In-game interface anchors for logout detection
        (lib/utils/session.py): any one visible means the
        character is in game; all missing on a working capture
        means logged out / character select / loading."""
        return [_battle_window_header(), _map_controls(), _local_chat()]

    # battle
    @staticmethod
    def getBattleWindow() -> Box:
        global battle_window
        return battle_window

    @staticmethod
    def locateBattleWindow():
        global battle_window
        try:
            _box = ImageLocator.locate_window(
                _battle_window_header(), _battle_window_footer(), save_as="battle"
            )
            if isinstance(_box, Box):
                battle_window = _box
            else:
                Console.log("cannot find battle window")
                return False
            return True
        except Exception:
            Console.log("cannot find battle window")
            return False

    # stats
    @staticmethod
    def getStatsWindow() -> Box:
        global stats_window
        return stats_window

    @staticmethod
    def locateStatsWindow():
        global stats_window
        try:
            _box = ImageLocator.get_pos(_stop_button())
            if isinstance(_box, Box):
                stats_window = Box(_box.left - 118, _box.top, 108, 13)
                screenshot_path = f"{Dir.SESSION}/stats_window.png"
                ImageLocator.screenshot(screenshot_path, region=stats_window)
            else:
                Console.log("Cannot find stats window")
                return False
            return True
        except Exception:
            Console.log("Cannot find stats window")
            return False

    @staticmethod
    def getRingSlot() -> Box:
        global ring_slot
        return ring_slot

    @staticmethod
    def locateRingSlot():
        global ring_slot
        try:
            _box = ImageLocator.get_pos(_empty_ring_slot())
            if isinstance(_box, Box):
                ring_slot = Box(_box.left - 7, _box.top - 10, 34, 34)
                screenshot_path = f"{Dir.SESSION}/ring_slot.png"
                ImageLocator.screenshot(screenshot_path, region=ring_slot)
            else:
                Console.log("Cannot find ring slot")
                return False
            return True
        except Exception:
            Console.log("Cannot find ring slot")
            return False

    # screen center
    @staticmethod
    def getGameWindow() -> Box:
        global game_window
        return game_window

    @staticmethod
    def getGameWindowCenter() -> Box:
        global center_sqm
        return center_sqm

    @staticmethod
    def locateGameWindow():
        global game_window
        global center_sqm
        try:
            # One screenshot for all template matches in this locate.
            shot = ImageLocator.screenshot_bgr()
            _box1 = ImageLocator.get_pos(_local_chat(), screenshot=shot)
            _box2 = ImageLocator.get_pos(_store_button1(), screenshot=shot)
            if not isinstance(_box2, Box):
                _box2 = ImageLocator.get_pos(_store_button2(), screenshot=shot)
            if not isinstance(_box2, Box):
                _box2 = ImageLocator.get_pos(_store_button3(), screenshot=shot)
            if isinstance(_box1, Box) and isinstance(_box2, Box):
                _box1 = Box(_box1.left - 13, _box1.top - 84, 50, 50)
                _box2 = Box(_box2.left - 13, _box2.top + 23, 50, 50)
                width = _box2.left - _box1.left
                height = _box1.top - _box2.top
                Config.setScreenCenter(
                    _box1.left + (width // 2),
                    _box2.top + (height // 2),
                )
                Config.setSqmSize(width // 15)
                game_window = Box(_box1.left, _box2.top, width, height)
                center_sqm = Box(
                    Config.getScreenCenterX() - (Config.getSqmSize() // 2),
                    Config.getScreenCenterY() - (Config.getSqmSize() // 2),
                    Config.getSqmSize(),
                    Config.getSqmSize(),
                )
                ImageLocator.screenshot(
                    f"{Dir.SESSION}/game_window.png", region=game_window
                )
                ImageLocator.screenshot(
                    f"{Dir.SESSION}/center_sqm.png",
                    region=center_sqm,
                )
            else:
                Console.log("Cannot find screen center")
                return False
            return True
        except Exception:
            Console.log("Cannot find screen center")
            return False

    # containers
    @staticmethod
    def getContainerList() -> list[str]:
        container_list: list[str] = Dir.getFiles(
            Dir.CONTAINERS,
            fullPath=False,
            rstrip=-4,
        )
        container_list.insert(0, "")
        return container_list

    @staticmethod
    def getSelectedContainer():
        global selected_container
        return selected_container

    @staticmethod
    def setContainer(value: str):
        global selected_container
        selected_container = value

    @staticmethod
    def getContainerWindows() -> List[Box]:
        global container_window_list
        return container_window_list

    @staticmethod
    def locateDropContainer():
        global container_window_list
        try:
            _boxes = ImageLocator.locate_all_windows(
                f"{Dir.CONTAINERS}/{GameUI.getSelectedContainer()}.png",
                _container_window_footer(),
                save_as="container",
            )
            if _boxes is None:
                Console.log("Cannot find any container")
                return False
            else:
                container_window_list = _boxes
            return True
        except Exception:
            Console.log("Cannot find any container")
            return False

    # health bar
    @staticmethod
    def getHealthBar():
        global health_bar
        return health_bar

    @staticmethod
    def locateHealthBar():
        global health_bar
        try:
            # One screenshot for all health templates in this locate.
            shot = ImageLocator.screenshot_bgr()
            _box: Optional[Box] = None
            for i in _health_bar_list():
                _box = ImageLocator.get_pos(i, screenshot=shot)
                if isinstance(_box, Box):
                    break
            if isinstance(_box, Box):
                health_bar = Box(_box.left, _box.top, 269, 16)
                screenshot_path = f"{Dir.SESSION}/health.png"
                ImageLocator.screenshot(screenshot_path, region=health_bar)
            else:
                Console.log("Cannot find health bar")
                return False
            return True
        except Exception:
            Console.log("Cannot find health bar")
            return False

    # map
    @staticmethod
    def getMap():
        global map
        return map

    @staticmethod
    def locateMap():
        global map
        try:
            _box = ImageLocator.get_pos(_map_controls())
            if isinstance(_box, Box):
                map = Box(_box.left - 117, _box.top - 50, 106, 109)
                ImageLocator.screenshot(f"{Dir.SESSION}/map.png", region=map)
                ImageLocator.screenshot(
                    f"{Dir.TEMP}/last_map_view.png",
                    region=map,
                )
            else:
                Console.log("Cannot find map")
                return False
            return True
        except Exception:
            Console.log("Cannot find map")
            return False
