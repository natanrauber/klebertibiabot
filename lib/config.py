import os

from screeninfo import get_monitors

from lib.utils.console import Console
from lib.utils.dir import Dir
from lib.utils.folder_manager import FolderManager
from lib.utils.keyboard import Key, KeyCode

# Expected Tibia window size: 1020x650
# Expected projector window size: 1020x318

# Screen
monitor: int = 0
visible_taskbar: bool = False

# Capture source ("screen" = BitBlt screenshots, "obs" = OBS Virtual Camera)
capture_source: str = "screen"
CAPTURE_SOURCE_OPTIONS: tuple[str, str] = ("screen", "obs")
CAPTURE_SOURCE_LABELS: dict[str, str] = {
    "screen": "Screen",
    "obs": "OBS Virtual Camera",
}

# OBS Virtual Camera index (usually 1 when a real webcam is 0)
obs_camera_index: int = 0

# Server ("Tibia.com" = OT Server off, "Pagodera" = OT Server on)
server: str = "Tibia.com"
SERVER_OPTIONS: tuple[str, str] = ("Tibia.com", "Pagodera")

# Attack
attack: bool = False
ATTACK_KEY: Key | KeyCode = Key.space

# Heal
heal: bool = False
HEAL_KEY: Key | KeyCode = Key.f1

# Loot
loot: bool = False
screenCenterX = 0
screenCenterY = 0
sqmSize = 0
LOOT_KEY: Key | KeyCode = Key.backspace
# Tibia.com quick loot: Alt+Q loots all corpses around the character,
# so no Alt+click sweep over the 9 SQMs is needed there.
LOOT_ALT_KEY: Key | KeyCode = KeyCode.from_char('q')

# Walk
walk: bool = False
ROPE_KEY: Key | KeyCode = Key.f5
STOP_ALL_ACTIONS_KEY: Key | KeyCode = Key.pause

# Eat
eat: bool = False
FOOD_KEY: Key | KeyCode = Key.f9

# Drop
drop: bool = False
MAX_CLEANER_AMOUNT = 2  # each cleaner runs in a CPU thread

# Haste
haste: bool = False
HASTE_KEY: Key | KeyCode = Key.f12

# Ring
ring: bool = False
RING_KEY: Key | KeyCode = Key.f10

# Utura
utura: bool = False
UTURA_KEY: Key | KeyCode = Key.f11

# Strike
strike: bool = False
STRIKE_KEY: Key | KeyCode = Key.f5

# Destroy
DESTROY: bool = False
DESTROY_KEY: Key | KeyCode = Key.f4


class Config:
    # Screen
    @staticmethod
    def getMonitor() -> int:
        global monitor
        return monitor

    @staticmethod
    def setMonitor(value: int):
        global monitor
        monitors = get_monitors()
        if value < 0 or value >= len(monitors):
            raise ValueError(
                f"Unknown monitor: {value!r} (expected 0-{len(monitors) - 1})"
            )
        monitor = value

    @staticmethod
    def getMonitorList() -> list[str]:
        return [f"Monitor: {i}" for i in range(len(get_monitors()))]

    @staticmethod
    def getMonitorWidth() -> int:
        return int((get_monitors()[Config.getMonitor()].width))

    @staticmethod
    def getMonitorHeight() -> int:
        return int((get_monitors()[Config.getMonitor()].height))

    @staticmethod
    def getMonitorX() -> int:
        return int((get_monitors()[Config.getMonitor()].x))

    @staticmethod
    def getMonitorY() -> int:
        return int((get_monitors()[Config.getMonitor()].y))

    @staticmethod
    def getVisibleTaskbar() -> bool:
        global visible_taskbar
        return visible_taskbar

    @staticmethod
    def logScreenInfo():
        width: int = Config.getMonitorWidth()
        height: int = Config.getMonitorHeight()
        x: int = Config.getMonitorX()
        y: int = Config.getMonitorY()
        taskbar: str = "visible" if Config.getVisibleTaskbar() else "hidden"
        Console.log("--------------------")
        Console.log(f"Selected monitor: {Config.getMonitor()}")
        Console.log(f"Screen size: {width}x{height}")
        Console.log(f"Monitor position: {x},{y}")
        Console.log(f"Taskbar: {taskbar}")
        Console.log("--------------------")

    # Capture source
    @staticmethod
    def getCaptureSource() -> str:
        global capture_source
        return capture_source

    @staticmethod
    def setCaptureSource(value: str):
        global capture_source
        if value not in CAPTURE_SOURCE_OPTIONS:
            raise ValueError(
                f"Unknown capture source: {value!r} "
                f"(expected one of {CAPTURE_SOURCE_OPTIONS})"
            )
        capture_source = value

    @staticmethod
    def getCaptureSourceLabel() -> str:
        return CAPTURE_SOURCE_LABELS[Config.getCaptureSource()]

    @staticmethod
    def getCaptureSourceList() -> list[str]:
        return [
            f"Capture: {CAPTURE_SOURCE_LABELS[s]}"
            for s in CAPTURE_SOURCE_OPTIONS
        ]

    @staticmethod
    def getCaptureSourceKey(label: str) -> str:
        for key, name in CAPTURE_SOURCE_LABELS.items():
            if name == label:
                return key
        raise ValueError(f"Unknown capture source: {label!r}")

    @staticmethod
    def getObsCameraIndex() -> int:
        global obs_camera_index
        return obs_camera_index

    @staticmethod
    def setObsCameraIndex(value: int):
        global obs_camera_index
        value = int(value)
        if value < 0:
            raise ValueError(
                f"Unknown OBS camera index: {value!r} (expected >= 0)"
            )
        obs_camera_index = value

    # Server
    @staticmethod
    def getServer() -> str:
        global server
        return server

    @staticmethod
    def setServer(value: str):
        global server
        if value not in SERVER_OPTIONS:
            raise ValueError(
                f"Unknown server: {value!r} (expected one of {SERVER_OPTIONS})"
            )
        server = value
        Dir.setServer(value)

    @staticmethod
    def getServerList() -> list[str]:
        return [f"Server: {s}" for s in SERVER_OPTIONS]

    # OT Server (compatibility: "Pagodera" = OT Server on, "Tibia.com" = off)
    @staticmethod
    def getOTServer() -> bool:
        return Config.getServer() == "Pagodera"

    @staticmethod
    def setOTServer(value: bool):
        Config.setServer("Pagodera" if value else "Tibia.com")

    # Reset
    @staticmethod
    def resetDefaults():
        """Reset every module toggle to its startup default (off).

        The server selection is left untouched: the caller switches the
        server first and then resets everything else around it.
        """
        Config.setAttack(False)
        Config.setHeal(False)
        Config.setLoot(False)
        Config.setWalk(False)
        Config.setEat(False)
        Config.setDrop(False)
        Config.setHaste(False)
        Config.setRing(False)
        Config.setUtura(False)
        Config.setStrike(False)
        Config.setScreenCenter(0, 0)
        Config.setSqmSize(0)

    # Attack
    @staticmethod
    def getAttack() -> bool:
        global attack
        return attack

    @staticmethod
    def setAttack(value: bool):
        global attack
        attack = value

    # Heal
    @staticmethod
    def getHeal() -> bool:
        global heal
        return heal

    @staticmethod
    def setHeal(value: bool):
        global heal
        heal = value
        if heal is False:
            FolderManager.delete_file(f"{Dir.SESSION}/health.png")

    # Loot
    @staticmethod
    def getLoot() -> bool:
        global loot
        return loot

    @staticmethod
    def setLoot(value: bool):
        global loot
        loot = value
        if loot is False and Config.getDrop() is False:
            FolderManager.delete_file(f"{Dir.SESSION}/game_window.png")
            FolderManager.delete_file(f"{Dir.SESSION}/center_sqm.png")

    @staticmethod
    def getScreenCenterX() -> int:
        global screenCenterX
        return screenCenterX

    @staticmethod
    def getScreenCenterY() -> int:
        global screenCenterY
        return screenCenterY

    @staticmethod
    def setScreenCenter(x: int, y: int):
        global screenCenterX
        global screenCenterY
        screenCenterX = x
        screenCenterY = y

    @staticmethod
    def getSqmSize() -> int:
        global sqmSize
        return sqmSize

    @staticmethod
    def setSqmSize(value: int):
        global sqmSize
        sqmSize = value

    # Walk
    @staticmethod
    def getWalk() -> bool:
        global walk
        return walk

    @staticmethod
    def setWalk(value: bool):
        global walk
        walk = value
        if walk is False:
            FolderManager.delete_file(f"{Dir.SESSION}/map.png")

    # Eat
    @staticmethod
    def getEat() -> bool:
        global eat
        return eat

    @staticmethod
    def setEat(value: bool):
        global eat
        eat = value
        if eat is False:
            if Config.getDrop() is False:
                for file_name in os.listdir(Dir.SESSION):
                    if "container" in file_name:
                        os.remove(os.path.join(Dir.SESSION, file_name))
        if Config.anyStat() is False:
            FolderManager.delete_file(f"{Dir.SESSION}/stats_window.png")

    # Drop
    @staticmethod
    def getDrop() -> bool:
        global drop
        return drop

    @staticmethod
    def setDrop(value: bool):
        global drop
        drop = value
        if Config.getEat() is False and drop is False:
            for file_name in os.listdir(Dir.SESSION):
                if "container" in file_name:
                    os.remove(os.path.join(Dir.SESSION, file_name))
        if drop is False and not Config.getLoot():
            FolderManager.delete_file(f"{Dir.SESSION}/game_window.png")
            FolderManager.delete_file(f"{Dir.SESSION}/center_sqm.png")

    # Haste
    @staticmethod
    def getHaste() -> bool:
        global haste
        return haste

    @staticmethod
    def setHaste(value: bool):
        global haste
        haste = value
        if Config.anyStat() is False:
            FolderManager.delete_file(f"{Dir.SESSION}/stats_window.png")

    # Ring
    @staticmethod
    def getRing() -> bool:
        global ring
        return ring

    @staticmethod
    def setRing(value: bool):
        global ring
        ring = value
        if ring is False:
            FolderManager.delete_file(f"{Dir.SESSION}/ring_slot.png")
            if Config.anyStat() is False:
                FolderManager.delete_file(f"{Dir.SESSION}/stats_window.png")

    # Utura
    @staticmethod
    def getUtura() -> bool:
        global utura
        return utura

    @staticmethod
    def setUtura(value: bool):
        global utura
        utura = value
        if Config.anyStat() is False:
            FolderManager.delete_file(f"{Dir.SESSION}/stats_window.png")

    # Strike
    @staticmethod
    def getStrike() -> bool:
        global strike
        return strike

    @staticmethod
    def setStrike(value: bool):
        global strike
        strike = value

    @staticmethod
    def anyStat() -> bool:
        # Every module StatsWorker drives: Eat/Haste/Utura read the stats
        # window, Ring reads the ring slot, but all four run in that
        # worker, which is gated on anyStat() (lib/action.py and the
        # worker loop). Omitting Ring meant a ring-only setup never
        # started the worker, so the ring was never equipped/removed.
        if Config.getEat():
            return True
        if Config.getHaste():
            return True
        if Config.getRing():
            return True
        if Config.getUtura():
            return True
        return False
