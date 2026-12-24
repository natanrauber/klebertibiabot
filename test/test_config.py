import os

import lib.config as config_module
from lib.config import Config
from lib.utils.dir import Dir


# Monitor
def test_get_monitor_default():
    assert Config.getMonitor() == 0


def test_get_monitor_list():
    old = config_module.get_monitors
    config_module.get_monitors = lambda: [object(), object()]
    try:
        assert Config.getMonitorList() == ["Monitor: 0", "Monitor: 1"]
    finally:
        config_module.get_monitors = old


def test_set_monitor():
    old = config_module.get_monitors
    config_module.get_monitors = lambda: [object(), object()]
    try:
        Config.setMonitor(1)
        assert Config.getMonitor() == 1
        Config.setMonitor(0)
        assert Config.getMonitor() == 0
    finally:
        config_module.get_monitors = old


def test_set_monitor_invalid():
    old = config_module.get_monitors
    config_module.get_monitors = lambda: [object(), object()]
    try:
        for bad in (-1, 2):
            try:
                Config.setMonitor(bad)
            except ValueError:
                pass
            else:
                raise AssertionError(
                    f"setMonitor({bad}) did not raise ValueError"
                )
    finally:
        config_module.get_monitors = old
    assert Config.getMonitor() == 0


# Reset
def test_reset_defaults():
    os.makedirs(Dir.SESSION, exist_ok=True)
    Config.setServer("Pagodera")
    Config.setAttack(True)
    Config.setHeal(True)
    Config.setLoot(True)
    Config.setWalk(True)
    Config.setEat(True)
    Config.setDrop(True)
    Config.setHaste(True)
    Config.setRing(True)
    Config.setUtura(True)
    Config.setStrike(True)
    Config.setScreenCenter(100, 200)
    Config.setSqmSize(40)
    Config.resetDefaults()
    assert Config.getAttack() is False
    assert Config.getHeal() is False
    assert Config.getLoot() is False
    assert Config.getWalk() is False
    assert Config.getEat() is False
    assert Config.getDrop() is False
    assert Config.getHaste() is False
    assert Config.getRing() is False
    assert Config.getUtura() is False
    assert Config.getStrike() is False
    assert Config.getScreenCenterX() == 0
    assert Config.getScreenCenterY() == 0
    assert Config.getSqmSize() == 0
    assert Config.getServer() == "Pagodera"
    Config.setServer("Tibia.com")


# OT Server
def test_get_OTServer():
    Config.setServer("Tibia.com")
    assert Config.getOTServer() is False


def test_set_OTServer():
    Config.setOTServer(True)
    assert Config.getOTServer() is True
    Config.setOTServer(False)


# Server
def test_get_server_default():
    Config.setServer("Tibia.com")
    assert Config.getServer() == "Tibia.com"
    assert Config.getOTServer() is False


def test_get_server_list():
    assert Config.getServerList() == ["Server: Tibia.com", "Server: Pagodera"]


def test_set_server_pagodera():
    Config.setServer("Pagodera")
    assert Config.getServer() == "Pagodera"
    assert Config.getOTServer() is True
    Config.setServer("Tibia.com")


def test_set_OTServer_updates_server():
    Config.setOTServer(False)
    assert Config.getServer() == "Tibia.com"
    Config.setOTServer(True)
    assert Config.getServer() == "Pagodera"
    Config.setOTServer(False)


def test_connection_lost_template_per_server():
    # Each server has its exact dialog image (Tibia.com textured,
    # Pagodera flat dark); they must not be copies of each other.
    templates = {}
    for server in ("Tibia.com", "Pagodera"):
        Config.setServer(server)
        path = f"{Dir.INTERFACE}/connection_lost.png"
        with open(path, "rb") as f:
            templates[server] = f.read()
    Config.setServer("Tibia.com")
    assert templates["Tibia.com"] != templates["Pagodera"]


def test_set_server_invalid():
    try:
        Config.setServer("invalid")
    except ValueError:
        pass
    else:
        raise AssertionError("setServer did not raise ValueError")
    Config.setServer("Tibia.com")


# Attack
def test_get_attack():
    assert Config.getAttack() is False


def test_set_attack():
    Config.setAttack(True)
    assert Config.getAttack() is True


# Heal
def test_get_heal():
    assert Config.getHeal() is False


def test_set_heal():
    Config.setHeal(True)
    assert Config.getHeal() is True


# Loot
def test_get_loot():
    assert Config.getLoot() is False


def test_set_loot():
    Config.setLoot(True)
    assert Config.getLoot() is True


def test_get_screen_center_x():
    assert Config.getScreenCenterX() == 0


def test_get_screen_center_y():
    assert Config.getScreenCenterY() == 0


def test_set_screen_center():
    Config.setScreenCenter(x=100, y=200)
    assert Config.getScreenCenterX() == 100
    assert Config.getScreenCenterY() == 200


def test_get_SQM_size():
    assert Config.getSqmSize() == 0


def test_set_SQM_size():
    Config.setSqmSize(40)
    assert Config.getSqmSize() == 40


# Walk
def test_get_walk():
    assert Config.getWalk() is False


def test_set_walk():
    Config.setWalk(True)
    assert Config.getWalk() is True


# Eat
def test_get_eat():
    assert Config.getEat() is False


def test_set_eat():
    Config.setEat(True)
    assert Config.getEat() is True


# Drop
def test_get_drop():
    assert Config.getDrop() is False


def test_set_drop():
    Config.setDrop(True)
    assert Config.getDrop() is True


# anyStat
def test_any_stat_includes_ring():
    os.makedirs(Dir.SESSION, exist_ok=True)
    Config.setEat(False)
    Config.setHaste(False)
    Config.setUtura(False)
    Config.setRing(False)
    assert Config.anyStat() is False
    # Ring-only: StatsWorker is gated on anyStat(), so this must be True
    # or the ring is never equipped/removed.
    Config.setRing(True)
    try:
        assert Config.anyStat() is True
    finally:
        Config.setRing(False)
    assert Config.anyStat() is False
