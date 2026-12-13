import time

from lib.config import MAX_CLEANER_AMOUNT, Config
from lib.modules.attack import (
    attack,
    capture_battle_frame,
    hasTarget,
    isAttackEnabled,
    isAttacking,
)
from lib.modules.clean import Cleaner, cleanerAmount
from lib.modules.heal import Healer
from lib.modules.loot import (
    battle_clear,
    hasLoot,
    kill_loot_pending,
    loot,
    loot_due,
    note_attack_state,
)
from lib.modules.stats_worker import StatsWorker
from lib.modules.strike import Strike
from lib.modules.walk import walk, walkOnCooldown
from lib.utils import resources
from lib.utils.console import Console
from lib.utils.status import Status
from lib.utils.window_manager import WindowManager

_last_hold_log_at = 0.0


def executeAction() -> None:
    # Count ticks for the resource monitor's ticks/sec (the log
    # itself is emitted by a GUI timer, independent of RUNNING
    # state -- gating it on this loop is why it stayed silent).
    resources.note_tick()
    resources.set_current_action('checks')
    if not WindowManager.isActive("Tibia"):
        WindowManager.activate("Tibia -")
    # Projector window only exists in the Tibia.com screen-capture
    # workflow; OBS Virtual Camera mode has no projector to raise.
    if (
        not Config.getOTServer()
        and Config.getCaptureSource() != "obs"
        and not WindowManager.isActive("Projector")
    ):
        WindowManager.activate("Projector")

    if Status.is_sleeping():
        resources.set_current_action('sleeping')
        time.sleep(1)
        return executeAction()

    if Config.getHeal() is True and Healer.active() is False:
        healer = Healer()
        healer.daemon = True
        return healer.start()

    if Config.anyStat() is True and StatsWorker.active() is False:
        stats_worker = StatsWorker()
        stats_worker.daemon = True
        return stats_worker.start()

    # if DESTROY:
    #     if not destroying():
    #         destroyer = Destroyer()
    #         destroyer.daemon = True
    #         destroyer.start()

    if Config.getDrop():
        for _ in range(MAX_CLEANER_AMOUNT - cleanerAmount()):
            cleaner = Cleaner()
            cleaner.daemon = True
            cleaner.start()

    # One fresh battle frame per tick, shared by the state checks below.
    # The frame is a narrow strip of the battle window, captured once on
    # first use in this tick and discarded when executeAction returns, so
    # no check ever reads a frame from a previous tick. hasTarget and
    # isAttacking are each computed once per tick and reused (both were
    # called twice per tick before).
    _battle_frame = None
    _frame_origin = (0, 0)
    _target_known = False
    _target = False
    _attacking_known = False
    _attacking = False

    def _frame():
        nonlocal _battle_frame, _frame_origin
        if _battle_frame is None:
            _battle_frame, _ox, _oy = capture_battle_frame()
            _frame_origin = (_ox, _oy)
        return _battle_frame, _frame_origin

    def _has_target():
        nonlocal _target_known, _target
        if not _target_known:
            _f, _o = _frame()
            _target = hasTarget(frame=_f, frame_origin=_o)
            _target_known = True
        return _target

    def _is_attacking():
        nonlocal _attacking_known, _attacking
        if not _attacking_known:
            _f, _o = _frame()
            _attacking = isAttacking(frame=_f, frame_origin=_o)
            _attacking_known = True
        return _attacking

    # Evaluate hasTarget BEFORE isAttacking/loot: when the target
    # died and a new creature took the first battle row, hasTarget
    # clears the dead target's outline memory, so this same tick can
    # loot and the next can attack instead of waiting out the memory.
    if Config.getAttack():
        _has_target()

    # Loot only after killing all mobs: a kill arms a pending
    # loot (attack.py death signals / note_attack_state fallback,
    # which fire even under client auto-retarget), but it runs
    # only once the battle list is clear -- no target present
    # and not attacking. While mobs remain, fall through to
    # attack/strike so the fight continues; the pending flag
    # survives until the last mob dies, then one loot sweeps
    # every corpse. If clear but the minimum interval has not
    # elapsed, wait this tick instead of walking away.
    if Config.getAttack() and Config.getLoot():
        note_attack_state(_is_attacking())

    if Config.getLoot() and kill_loot_pending():
        if battle_clear(_has_target(), _is_attacking()):
            if loot_due():
                resources.set_current_action('loot')
                return loot(reason="battle clear")
            return
        # Mobs remain: keep fighting, loot stays pending.

    if (
        Config.getLoot()
        and hasLoot()
        and battle_clear(_has_target(), _is_attacking())
        and loot_due()
    ):
        resources.set_current_action('loot')
        return loot(reason="no longer attacking")

    # Attacking implies a creature exists even when hasTarget reads
    # False (1-HP bar too small/dark to sample): treat isAttacking
    # as a target for action priority so the bot never walks away
    # from a creature it is still hitting.
    _attacking_now = Config.getAttack() and _is_attacking()
    if Config.getAttack() and isAttackEnabled() and (
        _has_target() or _attacking_now
    ):
        if _attacking_now:
            if Config.getStrike() and not Strike.onCooldown():
                resources.set_current_action('strike')
                return Strike.use()
        else:
            # Attack even with loot pending: loot is deferred
            # until every mob is dead, so it must not block
            # engaging the next creature.
            resources.set_current_action('attack')
            return attack()

    if Config.getWalk() and not walkOnCooldown():
        if Config.getAttack() and _has_target():
            return
        if _attacking_now:
            global _last_hold_log_at
            _now = time.monotonic()
            if _now - _last_hold_log_at >= 5.0:
                _last_hold_log_at = _now
                Console.log(
                    "hasTarget: False but isAttacking True "
                    "— holding position"
                )
            return
        if Config.getLoot() and hasLoot():
            return
        resources.set_current_action('walk')
        return walk()
