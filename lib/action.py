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
from lib.modules.loot import hasLoot, loot
from lib.modules.stats_worker import StatsWorker
from lib.modules.strike import Strike
from lib.modules.walk import walk, walkOnCooldown
from lib.utils.status import Status
from lib.utils.window_manager import WindowManager


def executeAction() -> None:
    if not WindowManager.isActive("Tibia"):
        WindowManager.activate("Tibia -")
    if not Config.getOTServer() and not WindowManager.isActive("Projector"):
        WindowManager.activate("Projector")

    if Status.is_sleeping():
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

    def _push_overlay():
        # CV overlay highlights (cheap, non-blocking): only the values
        # already computed this tick are used — never force a fresh
        # hasTarget/isAttacking computation just for the overlay. The
        # push mainly carries the combat marker (TARGET/ATTACKING);
        # region boxes are rebuilt by the overlay from GameUI each
        # redraw, so boxes also show while the bot is paused.
        from lib.utils.overlay import build_and_push_highlights

        build_and_push_highlights(
            _target if _target_known else False,
            _attacking if _attacking_known else False,
        )

    try:
        if Config.getLoot() and hasLoot() and not _is_attacking():
            return loot()

        if Config.getAttack() and isAttackEnabled() and _has_target():
            if _is_attacking():
                if Config.getStrike() and not Strike.onCooldown():
                    return Strike.use()
            else:
                if not hasLoot():
                    return attack()

        if Config.getWalk() and not walkOnCooldown():
            if Config.getAttack() and _has_target():
                return
            if Config.getLoot() and hasLoot():
                return
            return walk()
    finally:
        # Runs on every dispatch path (the branches above return early).
        _push_overlay()
