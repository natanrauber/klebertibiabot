import threading
import time

from pyscreeze import Box

from lib.config import HEAL_KEY, Config
from lib.utils.console import Console
from lib.utils.dir import Dir
from lib.utils.image_locator import ImageLocator
from lib.utils.interface import GameUI
from lib.utils.keyboard import Keyboard
from lib.utils.session import session_paused
from lib.utils.status import Status

def _low_health_list() -> list[str]:
    return [
        f"{Dir.HEALTH}/health_green2.png",
        f"{Dir.HEALTH}/health_yellow.png",
        f"{Dir.HEALTH}/health_red1.png",
        f"{Dir.HEALTH}/health_red2.png",
    ]


healing = False


class Healer(threading.Thread):
    def __init__(self):
        threading.Thread.__init__(self)

    def run(self):
        global healing
        healing = True
        Console.log("Healer started...")
        while not Status.is_paused() and Config.getHeal():
            # Logged out: no health bar to read, no heal key on
            # the login screen. Main loop probes for re-login.
            if session_paused():
                time.sleep(0.5)
                continue
            if self.isWounded() and not Status.is_paused() \
                    and not session_paused():
                Console.log("Healing", level="Action")
                Keyboard.press(HEAL_KEY)
            time.sleep(0.5)
        healing = False
        Console.log("Healer stopped...")

    def isWounded(self):
        # One capture of the health bar, shared by all four
        # templates (was one capture per template).
        _region = GameUI.getHealthBar()
        _shot = ImageLocator.screenshot_region_rgb(_region)
        if _shot is None:
            return False
        for _image in _low_health_list():
            _box = ImageLocator.get_pos_on_region(
                _image, _region, confidence=0.95, screenshot=_shot
            )
            if isinstance(_box, Box):
                return True
        return False

    @staticmethod
    def active():
        global healing
        return healing
