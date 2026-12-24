import random
import time
from typing import Any

from lib.config import LOOT_ALT_KEY, Config
from lib.utils.console import Console
from lib.utils.keyboard import Key, Keyboard
from lib.utils.mouse import Mouse

_hasLoot: bool = False

# Per-kill loot (2026-12-13): loot was only happening after every
# creature on screen was dead, instead of after each kill.
#
# First attempt used the was-attacking -> no-longer-attacking
# transition, and it did NOT work on Windows: the Tibia client
# auto-attacks the next creature when the current one dies (the red
# outline jumps straight to the next battle row), so isAttacking
# never reports False between kills and a loot gate on
# "not attacking" only opens once everything is dead. Kill
# detection therefore must not depend on observing
# isAttacking=False. lib/modules/attack.py now reports kills
# directly via note_kill() from signals that fire even under
# instant auto-retarget: HP-bar signature jump (dead creature
# replaced in the first row), first-row bar disappearance, battle
# row count decrease, and the red outline moving to another row.
# The was-attacking transition remains as a fallback signal for
# when the client does not auto-retarget. A pending kill loot has
# top priority in lib/action.py and runs even while isAttacking
# (Alt+Q while attacking the next creature is fine), always before
# the bot issues its next attack. One kill = one loot: the pending
# flag is consumed by loot(), and a minimum interval keeps
# back-to-back kills from spamming Alt+Q (one Alt+Q loots every
# corpse around, so a kill during the cooldown is still covered).
# False positives (creature left the battle list, attack timeout)
# loot harmlessly: Alt+Q with no corpse nearby does nothing.
#
# Why per-kill still failed (2026-12-13, user test): the signals
# above are narrower than they look. The battle list compacts on
# death, so the auto-retargeted creature shifts into the dead
# one's slot and the outline stays on the SAME row; the first-row
# bar jump does not fire when the next creature is already damaged
# to a similar HP; and the row count does not drop when another
# creature enters the list on the same tick. Pending loot then
# never armed, and the legacy hasLoot path (gated on
# not-attacking) only ran once everything was dead.
# signature_kill() below therefore compares EVERY row's bar
# length, not just the first row: a count drop, any row jumping
# up, or the total bar length jumping up (fresh creature
# replacing a dead one, even at a similar first-row HP) all arm
# the pending loot. A creature merely entering the list while
# attacking can false-positive -- harmless Alt+Q, min interval
# applies.
LOOT_MIN_INTERVAL_SECONDS = 0.8
# Corpse/quick-loot timing: Alt+Q in the same tick as the death
# signal can race the corpse becoming lootable (and the OBS frame
# is already ~1/15s old), so wait briefly, then press twice.
LOOT_KILL_DELAY_SECONDS = 0.35
RECENT_ATTACK_SECONDS = 5.0
_was_attacking: bool = False
_kill_loot_pending: bool = False
_kill_pending_since: float | None = None
_last_loot_at: float | None = None
_last_attacking_at: float | None = None


def note_kill(
    reason: str, was_attacking_hint: bool = False, now: float | None = None
) -> bool:
    """Arm one kill loot from a death signal in attack.py (bar
    jump, bar gone, row count drop, outline moved). Only arms when
    we were actually attacking -- a creature leaving the battle
    list while walking is not a kill. was_attacking_hint covers
    signals detected before note_attack_state() ran this tick (or
    right after a loot reset _was_attacking) while attack.py still
    knows an attack was active. Returns True when pending."""
    global _kill_loot_pending, _kill_pending_since
    if not Config.getLoot():
        return _kill_loot_pending
    if not (_was_attacking or was_attacking_hint or recently_attacking(now=now)):
        Console.log(f"Kill signal ignored, not attacking ({reason})")
        return _kill_loot_pending
    if not _kill_loot_pending:
        _kill_pending_since = time.monotonic() if now is None else now
        Console.log(f"Kill detected ({reason}), loot pending", level="Action")
    _kill_loot_pending = True
    setHasLoot(True)
    return _kill_loot_pending


def note_attack_state(attacking: bool, now: float | None = None) -> bool:
    """Feed one tick's isAttacking() result. Returns True when a
    kill loot is pending. Fallback kill signal only: under client
    auto-retarget isAttacking stays True across kills and this
    transition never fires -- note_kill() is the primary path."""
    global _was_attacking, _kill_loot_pending, _last_attacking_at
    if attacking:
        _was_attacking = True
        _last_attacking_at = time.monotonic() if now is None else now
    elif _was_attacking:
        _was_attacking = False
        note_kill("no longer attacking", was_attacking_hint=True)
    return _kill_loot_pending


def recently_attacking(now: float | None = None) -> bool:
    """Attack was active within RECENT_ATTACK_SECONDS.

    Kill signals in hasTarget() can arrive after attack timing was
    cleared by an earlier retarget/loot and before note_attack_state()
    runs again; gating only on the instantaneous flags dropped
    those kills (per-kill loot worked only sometimes)."""
    if _was_attacking:
        return True
    if _last_attacking_at is None:
        return False
    if now is None:
        now = time.monotonic()
    return now - _last_attacking_at <= RECENT_ATTACK_SECONDS


# 25px was ~18% of a full bar: a replacement creature damaged to
# within 24px of the dead one (common in a pack taking area/strike
# damage) produced no signal. HP bars do not grow while a creature
# lives (no mob healing in these hunts), so 8px is safely above
# 1-2px sampling/frame jitter and catches similar-HP replacements.
# False positives cost one harmless Alt+Q, rate-limited below.
BAR_JUMP_PIXELS = 8


def signature_kill(prev_lengths, lengths) -> str | None:
    """Kill signal from all battle rows' HP-bar lengths.

    prev_lengths/lengths: per-row bar lengths (None entries =
    unreadable row, ignored). Returns a reason string when the
    change looks like a kill under auto-retarget, else None.
    Pure function so it is unit-testable without a frame."""
    if prev_lengths is None or lengths is None:
        return None
    prev = [n for n in prev_lengths if n is not None]
    cur = [n for n in lengths if n is not None]
    if not prev or not cur:
        return None
    if len(cur) < len(prev):
        return f"battle rows {len(prev)}->{len(cur)}"
    for i, (before, after) in enumerate(zip(prev, cur)):
        if after - before >= BAR_JUMP_PIXELS:
            return f"row {i} HP bar jumped {before}->{after}px"
    if sum(cur) - sum(prev) >= BAR_JUMP_PIXELS:
        return f"total HP bar jumped {sum(prev)}->{sum(cur)}px"
    return None


def kill_loot_pending() -> bool:
    return _kill_loot_pending


def loot_due(now: float | None = None) -> bool:
    """Kill loot respects the minimum interval; the legacy
    hasLoot path (no kill pending) is always due."""
    if not _kill_loot_pending:
        return True
    if now is None:
        now = time.monotonic()
    if (
        _kill_pending_since is not None
        and now - _kill_pending_since < LOOT_KILL_DELAY_SECONDS
    ):
        return False
    if _last_loot_at is None:
        return True
    return now - _last_loot_at >= LOOT_MIN_INTERVAL_SECONDS


def hasLoot() -> bool:
    if not Config.getLoot():
        return False
    return _hasLoot or _kill_loot_pending


def setHasLoot(value: bool):
    global _hasLoot
    _hasLoot = value


def loot(reason: str = "kill") -> None:
    global _kill_loot_pending, _kill_pending_since, _was_attacking, _last_loot_at
    if not Mouse.wait_for_unlock():
        Console.log("loot skipped: mouse lock not released in time")
        return
    _kill_loot_pending = False
    _kill_pending_since = None
    _was_attacking = False
    _last_loot_at = time.monotonic()
    if not Config.getOTServer():
        # Tibia.com: Alt+Q quick-loots every corpse around the character;
        # no need to Alt+click each of the 9 SQMs.
        Console.log(f"Loot: Alt+Q x2 ({reason})", level="Action")
        Mouse.lock(True)
        time.sleep(0.1)
        Keyboard.hold(Key.alt)
        time.sleep(0.05)
        Keyboard.press(LOOT_ALT_KEY)
        time.sleep(0.2)
        Keyboard.press(LOOT_ALT_KEY)
        time.sleep(0.05)
        Keyboard.release(Key.alt)
        Mouse.lock(False)
        setHasLoot(False)
        return
    Console.log(f"Looting ({reason})", level="Action")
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
