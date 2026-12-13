import random
import time
from typing import Any

from lib.config import LOOT_ALT_KEY, Config
from lib.utils.console import Console
from lib.utils.keyboard import Key, Keyboard
from lib.utils.mouse import Mouse

_hasLoot: bool = False

# Loot after the fight (2026-12-13): a kill only arms a pending
# loot; it must NOT run per-kill while other creatures remain.
# lib/action.py runs the pending loot only once the battle list
# is clear -- no target present (hasTarget False) and not
# attacking (isAttacking False) -- so every mob is dead first.
# One Alt+Q / SQM sweep then loots every corpse around at once.
# Kill signals from attack.py (bar jump/gone, row count drop,
# outline moved) and the was-attacking transition still arm the
# pending flag, including under client auto-retarget where
# isAttacking never goes False between kills; they just no
# longer trigger an immediate loot. A minimum interval keeps
# back-to-back fights from spamming loot. False positives
# (creature left the battle list, attack timeout) loot
# harmlessly once clear: Alt+Q with no corpse nearby does
# nothing.
LOOT_MIN_INTERVAL_SECONDS = 0.8
_was_attacking: bool = False
_kill_loot_pending: bool = False
_last_loot_at: float | None = None


def note_kill(reason: str, was_attacking_hint: bool = False) -> bool:
    """Arm one kill loot from a death signal in attack.py (bar
    jump, bar gone, row count drop, outline moved). Only arms when
    we were actually attacking -- a creature leaving the battle
    list while walking is not a kill. was_attacking_hint covers
    signals detected before note_attack_state() ran this tick (or
    right after a loot reset _was_attacking) while attack.py still
    knows an attack was active. Returns True when pending."""
    global _kill_loot_pending
    if not Config.getLoot():
        return _kill_loot_pending
    if not (_was_attacking or was_attacking_hint):
        return _kill_loot_pending
    if not _kill_loot_pending:
        Console.log(f"Kill detected ({reason}), loot pending until battle clear")
    _kill_loot_pending = True
    setHasLoot(True)
    return _kill_loot_pending


def note_attack_state(attacking: bool, now: float | None = None) -> bool:
    """Feed one tick's isAttacking() result. Returns True when a
    kill loot is pending. Fallback kill signal only: under client
    auto-retarget isAttacking stays True across kills and this
    transition never fires -- note_kill() is the primary path."""
    global _was_attacking, _kill_loot_pending
    if attacking:
        _was_attacking = True
    elif _was_attacking:
        _was_attacking = False
        note_kill("no longer attacking", was_attacking_hint=True)
    return _kill_loot_pending


def kill_loot_pending() -> bool:
    return _kill_loot_pending


def battle_clear(has_target: bool, attacking: bool) -> bool:
    """True only when no mobs remain: battle list empty (no
    target) and not attacking. Pending loot waits for this."""
    return not has_target and not attacking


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
