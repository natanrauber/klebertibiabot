import threading
import time

from lib.config import Config
from lib.modules.food import Food
from lib.modules.haste import Haste
from lib.modules.ring import Ring
from lib.modules.utura import Utura
from lib.utils.console import Console
from lib.utils.session import session_paused
from lib.utils.status import Status

_active = False


class StatsWorker(threading.Thread):
    def __init__(self):
        threading.Thread.__init__(self)

    def run(self):
        global _active
        _active = True
        Console.log("Stats worker started...")
        while not Status.is_paused() and Config.anyStat():
            # Logged out: no food/ring/utura/haste keys on the
            # login screen, no status template scans.
            if session_paused():
                time.sleep(0.5)
                continue
            if not Status.is_paused() and Config.getEat() \
                    and Food.status() is False:
                Food.use()
                Console.log("Eating food", level="Action", source="food.py")
            if not Status.is_paused() and Config.getRing() \
                    and Ring.status() is False:
                Ring.use()
                Console.log("Equipping ring", level="Action", source="ring.py")
            if not Status.is_paused() and Config.getUtura() \
                    and Utura.status() is False:
                Utura.use()
                Console.log("Casting utura", level="Action", source="utura.py")
            if not Status.is_paused() and Config.getHaste() \
                    and Haste.status() is False:
                Haste.use()
                Console.log("Casting haste", level="Action", source="haste.py")
            time.sleep(0.1)
        _active = False
        Console.log("Stats worker stopped...")

    @staticmethod
    def active():
        global _active
        return _active
