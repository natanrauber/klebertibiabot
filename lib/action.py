import time

from lib.config import MAX_CLEANER_AMOUNT, Config
from lib.modules.attack import (
    attack,
    capture_battle_frame,
    hasTarget,
    isAttackEnabled,
    isAttacking,
    setupAttack,
)
from lib.modules.clean import Cleaner, cleanerAmount
from lib.modules.heal import Healer
from lib.modules.loot import (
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
from lib.utils.image_locator import ImageLocator
from lib.utils.interface import GameUI
from lib.utils.session import (
    consume_resume_refresh,
    session_paused,
    session_ready,
)
from lib.utils.status import Status
from lib.utils.window_manager import WindowManager

_last_hold_log_at = 0.0

def _refresh_interface_after_relogin() -> None:
    """Best-effort re-locate of interface boxes after a sustained
    disconnect: the layout may have moved while logged out, and
    the cached battle/map/health boxes would point at stale
    coordinates. Failures only log (the locate functions keep
    the old box); they never disable a module mid-session."""
    Console.log("Session: re-locating interface after re-login...")
    if Config.getAttack():
        setupAttack()
    if Config.getHeal():
        GameUI.locateHealthBar()
    if Config.getWalk():
        GameUI.locateMap()
    if Config.getLoot() or Config.getDrop():
        GameUI.locateGameWindow()
    if Config.getEat() or Config.getDrop():
        GameUI.locateDropContainer()
    if Config.anyStat():
        GameUI.locateStatsWindow()
    if Config.getRing():
        GameUI.locateRingSlot()



def executeAction() -> None:
    if Status.is_paused():
        return
    # Count ticks for the resource monitor's ticks/sec (the log
    # itself is emitted by a GUI timer, independent of RUNNING
    # state -- gating it on this loop is why it stayed silent).
    resources.note_tick()
    resources.set_current_action('checks')
    # While disconnected/logged out, do not keep activating the
    # Tibia window: that steals focus from the login screen the
    # user is typing on. The session gate below probes cheaply
    # and resumes on its own once logged back in.
    if not session_paused() and not WindowManager.isActive("Tibia"):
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

    # OBS selected but unavailable: pause every action instead of
    # falling back to (black, BattlEye) screen capture and
    # template-matching it every tick -- that saturated the CPU
    # and tripped the resource auto-pause on 2026-12-14.
    # capture_ready() retries OBS at most once per retry interval
    # and resumes automatically when it returns; the sleep keeps
    # this gate itself from spinning.
    if not ImageLocator.capture_ready():
        resources.set_current_action('waiting for OBS')
        time.sleep(0.25)
        return

    # Capture works but the game interface is gone: connection
    # dropped / character logged out. Pause everything (walk,
    # attack, loot, and -- via session_paused() -- the healer,
    # stats and cleaner threads) instead of clicking/keys on
    # the login screen and template-matching a missing map
    # until the CPU saturates. Probing is throttled inside
    # session_ready(); resume is automatic on login.
    if not session_ready():
        resources.set_current_action('disconnected - waiting for login')
        time.sleep(0.25)
        return
    if consume_resume_refresh():
        _refresh_interface_after_relogin()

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

    # Per-kill loot: kills are reported by attack.py death signals
    # (bar jump / bar gone / row count drop / outline moved) during
    # _has_target()/_is_attacking() above, because the client
    # auto-attacks the next creature and isAttacking never goes
    # False between kills. note_attack_state is only the fallback
    # transition signal. A pending kill loot has top priority: it
    # runs even while isAttacking (Alt+Q on the corpse while the
    # client already attacks the next creature), always before the
    # bot issues its next attack/strike/walk. If the minimum loot
    # interval has not elapsed, wait this tick instead of attacking
    # first -- loot must never lose the race to retargeting.
    if Config.getAttack() and Config.getLoot():
        note_attack_state(_is_attacking())

    if Status.is_paused():
        return
    if Config.getLoot() and kill_loot_pending():
        if loot_due():
            resources.set_current_action('loot')
            return loot(reason="kill")
        return

    if (
        Config.getLoot()
        and hasLoot()
        and not _is_attacking()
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
            if not hasLoot():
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
