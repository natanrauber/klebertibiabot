import random
import time
from typing import Any

from lib.config import LOOT_ALT_KEY, Config
from lib.utils.console import Console
from lib.utils.keyboard import Key, Keyboard
from lib.utils.mouse import Mouse

_hasLoot: bool = False

# Per-kill loot (2026-12-13): loot was only happening after every
# creature on screen was dead, instead of after each kill. The kill
# signal is the transition was-attacking -> no-longer-attacking: the
# red outline was seen (or grace/memory held isAttacking True) and
# now it is gone, so that creature died -- even if other creatures
# are still in the battle list. note_attack_state() is fed the
# isAttacking() result every tick from lib/action.py; a True->False
# transition arms exactly one kill loot, which the action loop runs
# before attacking the next creature. One kill = one loot: the
# pending flag is consumed by loot(), and a minimum interval keeps
# back-to-back kills from spamming Alt+Q. Attack timeout on a
# still-alive creature also transitions; looting then is a harmless
# no-op (Alt+Q with no corpse nearby does nothing).
LOOT_MIN_INTERVAL_SECONDS = 0.8
_was_attacking: bool = False
_kill_loot_pending: bool = False
_last_loot_at: float | None = None


def note_attack_state(attacking: bool, now: float | None = None) -> bool:
    """Feed one tick's isAttacking() result. Returns True when a
    kill loot is pending."""
    global _was_attacking, _kill_loot_pending
    if attacking:
        _was_attacking = True
    elif _was_attacking:
        _was_attacking = False
        _kill_loot_pending = True
        setHasLoot(True)
    return _kill_loot_pending


def kill_loot_pending() -> bool:
    return _kill_loot_pending


def loot_due(now: float | None = None) -> bool:
    """Kill loot respects the minimum interval; the legacy
    hasLoot path (no kill pending) is always due."""
    if not _kill_loot_pending:
        return True
    if _last_loot_at is None:
        return True
    if now is None:
        now = time.monotonic()
    return now - _last_loot_at >= LOOT_MIN_INTERVAL_SECONDS


def hasLoot() -> bool:
    if not Config.getLoot():
        return False
    return _hasLoot or _kill_loot_pending


def setHasLoot(value: bool):
    global _hasLoot
    _hasLoot = value


def loot(reason: str = "kill") -> None:
    global _kill_loot_pending, _was_attacking, _last_loot_at
    if Mouse.is_locked():
        time.sleep(0.1)
        return loot(reason)
    _kill_loot_pending = False
    _was_attacking = False
    _last_loot_at = time.monotonic()
    if not Config.getOTServer():
        # Tibia.com: Alt+Q quick-loots every corpse around the character;
        # no need to Alt+click each of the 9 SQMs.
        Console.log(f"Loot: Alt+Q ({reason})")
        Mouse.lock(True)
        time.sleep(0.1)
        Keyboard.hold(Key.alt)
        Keyboard.press(LOOT_ALT_KEY)
        Keyboard.release(Key.alt)
        Mouse.lock(False)
        setHasLoot(False)
        return
    Console.log(f"looting... ({reason})")
    Mouse.lock(True)
    _initPos = Mouse.get_pos()
    time.sleep(0.3)
    Keyboard.hold(Key.alt)
    sqm_list: list[tuple[Any, Any]] = [
        (
            Config.getScreenCenterX() + Config.getSqmSize(),
            Config.getScreenCenterY() - Config.getSqmSize(),
        ),
        (
            Config.getScreenCenterX(),
            Config.getScreenCenterY() - Config.getSqmSize(),
        ),
        (
            Config.getScreenCenterX() - Config.getSqmSize(),
            Config.getScreenCenterY() - Config.getSqmSize(),
        ),
        (
            Config.getScreenCenterX() - Config.getSqmSize(),
            Config.getScreenCenterY(),
        ),
        (
            Config.getScreenCenterX() - Config.getSqmSize(),
            Config.getScreenCenterY() + Config.getSqmSize(),
        ),
        (
            Config.getScreenCenterX(),
            Config.getScreenCenterY() + Config.getSqmSize(),
        ),
        (
            Config.getScreenCenterX() + Config.getSqmSize(),
            Config.getScreenCenterY() + Config.getSqmSize(),
        ),
        (
            Config.getScreenCenterX() + Config.getSqmSize(),
            Config.getScreenCenterY(),
        ),
        (
            Config.getScreenCenterX(),
            Config.getScreenCenterY(),
        ),
    ]
    random.shuffle(sqm_list)
    for i in range(len(sqm_list)):
        Mouse.click_left(sqm_list[i], duration=0.05)

    Keyboard.release(Key.alt)
    Mouse.set_pos(_initPos, useOffSet=False)
    Mouse.lock(False)
    setHasLoot(False)
