import re
import time

from pyscreeze import Box

from lib.config import ATTACK_KEY, STOP_ALL_ACTIONS_KEY, Config
from lib.modules.loot import (
    note_kill,
    recently_attacking,
    setHasLoot,
    signature_kill,
)
from lib.utils.console import Console
from lib.utils.image_locator import ImageLocator
from lib.utils.interface import GameUI
from lib.utils.keyboard import Keyboard
from lib.utils.status import Status

_enabled = True  # local controller, keep this on
# Set by setupAttack()/_defTargetPixel() once the battle window is
# located. None until then: hasTarget() is also called cross-module
# (walk._unstuck) when Attack was never enabled, so it must treat
# "not located yet" as "no target", never crash the main loop.
_target_pixel_x: int | None = None
_target_pixel_y: int | None = None

# Attack timing, all time.monotonic() timestamps (None = not set).
# _attack_start_time: when attack() last issued an attack. It must
# never be a sentinel datetime: the old code reset it to
# datetime(1, 1, 1) when no target, and (now - sentinel).seconds is
# the seconds component modulo a day, so the 20s timeout fired at
# random wall-clock moments -- hasTarget logged False with a full HP
# bar present, and isAttacking pressed STOP_ALL_ACTIONS ("attack
# timeout") on a fresh target, stopping the attack it had just
# started.
_attack_start_time: float | None = None
_last_attack_issued_at: float | None = None
_last_outline_seen_at: float | None = None
_timeout_pressed_for: float | None = None

# After issuing an attack, the red outline takes a moment to render
# (client + OBS frame latency). Re-checking isAttacking immediately
# reads "not attacking" and re-clicks, which toggles the attack OFF
# -- the start/stop/start cycling seen 2026-12-12. Within the grace
# period after issuing, and for a short memory after the outline was
# last seen (it can flicker out of individual frames), isAttacking
# reports True instead of inviting a re-click.
ATTACK_GRACE_SECONDS = 1.0
ATTACK_OUTLINE_MEMORY_SECONDS = 2.5
ATTACK_TIMEOUT_SECONDS = 20

# Retargeting after a kill (2026-12-12 test: ~5s to attack the next
# creature). When the target dies and the next creature is already in
# the battle list, the first-row HP bar never disappears, so hasTarget
# stays True and only the red outline vanishes. The outline memory
# above then keeps isAttacking reporting True for 2.5s (blocking both
# loot and the next attack), loot takes another ~1-2s, and attack()
# sleeps 0.5s before pressing -- ~5s total. Two death signals cut
# that short without reintroducing the toggle cycle:
# 1. The HP bar signature jumps: a dying creature's bar is short
#    and/or red-orange; the next creature's is long and green. A
#    large length increase (or color-rank recovery) between ticks
#    means a NEW creature occupies the first row, so grace/memory
#    from the dead one are cleared immediately.
# 2. The outline is absent continuously for
#    ATTACK_OUTLINE_ABSENT_SECONDS after having been seen. A flicker
#    is a frame or two; 0.8s of absence means the attack really
#    ended (death), so the remaining memory is dropped. The grace
#    period after issuing is NOT shortened by this: an outline that
#    has not rendered yet is still protected for the full grace.
ATTACK_OUTLINE_ABSENT_SECONDS = 0.8
_BAR_JUMP_PIXELS = 8  # keep in sync with loot.BAR_JUMP_PIXELS
_outline_absent_since: float | None = None
# Per-kill loot death signals (2026-12-13): the client auto-attacks
# the next creature when the current one dies, so isAttacking never
# goes False between kills and loot gated on that only ran after
# everything was dead. hasTarget/isAttacking therefore report kills
# directly to loot.note_kill(): HP-bar jump, bar disappearance,
# battle row count decrease, red outline moving to another row.
# Battle rows are 22px apart; the first row's HP bar sits at
# battle.top + 32 (see _defTargetPixel).
_BATTLE_ROW_PITCH = 22
_prev_row_count: int | None = None
_last_outline_row: int | None = None
_prev_bar_present: bool | None = None
_prev_bar_length: int | None = None
_prev_bar_color_rank: int | None = None
_prev_row_lengths: list | None = None
_last_loot_diag_at: float = 0.0
_last_loot_diag_sig: tuple | None = None

# Width of the battle strip captured per tick. hasTarget samples the HP
# bar at battle.left + 26 (Pagodera) / +28..+32 (Tibia.com) and
# isAttacking reads the outline column at battle.left + 22 (+23 on
# Tibia.com, whose battle list sits further right). On Tibia.com the
# strip must also cover the whole first-row HP bar (+28..+168):
# _bar_signature() measures its length to spot a dead creature being
# replaced by a fresh one (bar jump -> retarget + per-kill loot), and
# at the old 40px width only the first 12px of the bar were visible,
# so the jump could never trigger. 175x189 is still a tiny region
# grab vs a full frame. Pagodera keeps the narrow 40px strip.
_BATTLE_STRIP_WIDTH = 40
_BATTLE_STRIP_WIDTH_TIBIA = 175

# Last logged results, so diagnostics print on state change only instead
# of every tick.
_last_has_target: bool | None = None
_last_is_attacking: bool | None = None


def isAttackEnabled():
    global _enabled
    return _enabled


def enable_attack():
    global _enabled
    if not _enabled:
        _enabled = True
        Console.log("Attack: True", level="Config")


def disable_attack():
    global _enabled
    if _enabled:
        _enabled = False
        Console.log("Attack: False", level="Config")


def setupAttack() -> bool:
    if not GameUI.locateBattleWindow():
        return False
    _defTargetPixel()
    battle = GameUI.getBattleWindow()
    Console.log(
        f"Attack setup: battle box {int(battle.left)},{int(battle.top)} "
        f"{int(battle.width)}x{int(battle.height)}, target pixel "
        f"({_target_pixel_x},{_target_pixel_y}), attacking column "
        f"x={int(battle.left + _attacking_column_offset())} "
        f"({'Pagodera' if Config.getOTServer() else 'Tibia.com'})"
    )
    return True


def _target_pixel_offset() -> int:
    # First-row HP bar start, relative to battle.left. On Tibia.com the
    # bar's filled part starts at +28; +26 there is the bar's dark edge
    # (0,22,0 in a 2026-12-12 screenshot). hasTarget samples +28..+32
    # there. Pagodera's bar starts at +26 (single-pixel check).
    return 26 if Config.getOTServer() else 28


def _defTargetPixel() -> bool:
    battle = GameUI.getBattleWindow()
    if type(battle) == Box and battle.width > 0 and battle.height > 0:
        global _target_pixel_x
        global _target_pixel_y
        _target_pixel_x = int(battle.left + _target_pixel_offset())
        _target_pixel_y = int(battle.top + 32)
        return True
    return False


def capture_battle_frame():
    """Capture a fresh RGB strip of the battle window for this tick.

    Returns (frame, origin_x, origin_y): frame is an RGB NumPy array of a
    narrow strip (battle.left .. battle.left + 40, battle.top ..
    battle.top + battle.height) and (origin_x, origin_y) is the strip's
    top-left in virtual-screen coordinates. Returns (None, 0, 0) when the
    battle window is not located or the capture fails. The caller takes
    one frame per tick and shares it between hasTarget and isAttacking, so
    no check reads a frame from a previous tick.
    """
    battle = GameUI.getBattleWindow()
    if battle is None or battle.width <= 0 or battle.height <= 0:
        return None, 0, 0
    region = Box(
        int(battle.left),
        int(battle.top),
        _BATTLE_STRIP_WIDTH if Config.getOTServer()
        else _BATTLE_STRIP_WIDTH_TIBIA,
        int(battle.height),
    )
    frame = ImageLocator.screenshot_region_rgb(region, fresh=True)
    if frame is None:
        return None, 0, 0
    return frame, int(battle.left), int(battle.top)


def _frame_pixel(frame, origin_x, origin_y, x, y):
    """(R, G, B) at virtual-screen (x, y) in a battle strip frame, or None
    when the point is outside the captured strip."""
    if frame is None:
        return None
    fx = int(x) - origin_x
    fy = int(y) - origin_y
    if fx < 0 or fy < 0:
        return None
    if fy >= frame.shape[0] or fx >= frame.shape[1]:
        return None
    px = frame[fy, fx]
    return (int(px[0]), int(px[1]), int(px[2]))


def _is_dark_red_bar(pixel) -> bool:
    # 1-HP bar: 1-2px wide, dark red almost black (e.g. ~(45,10,10)
    # or ~(70,20,15)). Too dark for the saturation rule below, so
    # accept strongly red-dominant pixels: gray background (~70,70,70),
    # empty track and the black selected frame are achromatic, and
    # the bar's dark edge (0,22,0) is green-dominant -- none pass.
    r, g, b = pixel
    return r >= 35 and r > 2 * g and r > 2 * b


def _is_bar_color(pixel) -> bool:
    # HP bar colors (green/yellow/orange/red/dark red, by HP%) are all
    # saturated: a large spread between the strongest and weakest
    # channel. The battle window background and empty bar track are
    # achromatic gray (spread ~0), and the bar's dark edge (0,22,0,
    # spread 22) stays below the threshold too. The 1-HP dark-red
    # bar is the exception: near-black, caught by _is_dark_red_bar.
    if _is_dark_red_bar(pixel):
        return True
    return max(pixel) - min(pixel) >= 40 and max(pixel) >= 50


def _bar_color_rank(pixel) -> int:
    # HP-bar color by HP%: green (full) > yellow > orange > red.
    # Rank only needs to order "healthier than", not identify exactly.
    r, g = pixel[0], pixel[1]
    if g >= r:
        return 3
    if g >= 0.6 * r:
        return 2
    if g >= 0.3 * r:
        return 1
    return 0


def _bar_signature(frame, frame_origin):
    """(length, color_rank) of the first-row HP bar in the battle
    strip, or (None, None) when no bar is drawn. Length is the last
    bar-colored pixel offset from the bar start; the bar depletes
    right-to-left, so length tracks HP%. Used to spot a new creature
    replacing a dead one in the first row (see retarget notes)."""
    if frame is None or _target_pixel_x is None:
        return None, None
    length = None
    rank = None
    for dx in range(140):
        px = _frame_pixel(
            frame, frame_origin[0], frame_origin[1],
            _target_pixel_x + dx, _target_pixel_y,
        )
        if px is not None and _is_bar_color(px):
            length = dx + 1
            if rank is None:
                rank = _bar_color_rank(px)
    return length, rank


def _battle_row_count(frame, frame_origin):
    """How many battle rows currently show an HP bar, or None when
    it cannot be read. A decrease while attacking means a creature
    left the list -- under auto-retarget that is our kill, even
    when the new first-row bar looks like the dead one's."""
    battle = GameUI.getBattleWindow()
    if frame is None or battle is None or _target_pixel_x is None:
        return None
    count = 0
    row = 0
    while True:
        y = int(battle.top + 32 + row * _BATTLE_ROW_PITCH)
        if y >= int(battle.top + battle.height):
            break
        samples = [
            _frame_pixel(
                frame, frame_origin[0], frame_origin[1],
                _target_pixel_x + dx, y,
            )
            for dx in range(5)
        ]
        # A 1-HP row's bar is 1-2px: one dark-red pixel at the bar
        # start counts, else the row vanishing at 1 HP would read
        # as a kill (row-count drop) while the creature still lives.
        if sum(
            1 for sp in samples if sp is not None and _is_bar_color(sp)
        ) >= 2 or any(
            sp is not None and _is_dark_red_bar(sp)
            for sp in samples[:2]
        ):
            count += 1
        row += 1
    return count


def _battle_row_lengths(frame, frame_origin):
    """Per-row HP-bar lengths for every battle row, or None when
    unreadable. Feeds loot.signature_kill(): comparing all rows
    catches kills the first-row/outline signals miss when the
    list compacts and the next creature has similar HP."""
    battle = GameUI.getBattleWindow()
    if frame is None or battle is None or _target_pixel_x is None:
        return None
    lengths = []
    row = 0
    while True:
        y = int(battle.top + 32 + row * _BATTLE_ROW_PITCH)
        if y >= int(battle.top + battle.height):
            break
        length = None
        for dx in range(140):
            px = _frame_pixel(
                frame, frame_origin[0], frame_origin[1],
                _target_pixel_x + dx, y,
            )
            if px is not None and _is_bar_color(px):
                length = dx + 1
        if length is not None:
            lengths.append(length)
        row += 1
    return lengths


def _clear_attack_timing(reason: str) -> None:
    global _attack_start_time, _last_attack_issued_at
    global _last_outline_seen_at, _outline_absent_since
    if (
        _attack_start_time is not None
        or _last_attack_issued_at is not None
        or _last_outline_seen_at is not None
    ):
        Console.log(f"Retarget: {reason}, attacking next creature", level="Action")
    _attack_start_time = None
    _last_attack_issued_at = None
    _last_outline_seen_at = None
    _outline_absent_since = None


def hasTarget(frame=None, frame_origin=(0, 0)):
    if _target_pixel_x is None or _target_pixel_y is None:
        # Attack setup never ran (e.g. Walk-only run calling in from
        # walk._unstuck). Locate lazily if the battle window is known;
        # otherwise there is no target pixel to read yet.
        if not _defTargetPixel():
            return False
    # frame is the current tick's battle strip (from capture_battle_frame).
    # Reading from it costs a memory lookup instead of a full-screen
    # screenshot per call. Without a frame, fall back to a direct read
    # through ImageLocator.read_pixel so the OBS capture source is
    # honoured (pyautogui.pixel would read the real, black, screen).
    _bar_length = None
    _bar_rank = None
    if Config.getOTServer():
        # Pagodera: original single-pixel check, unchanged.
        if frame is not None:
            _pixel = _frame_pixel(
                frame, frame_origin[0], frame_origin[1],
                _target_pixel_x, _target_pixel_y,
            )
            if _pixel is None:
                _pixel = ImageLocator.read_pixel(
                    _target_pixel_x, _target_pixel_y
                )
        else:
            _pixel = ImageLocator.read_pixel(_target_pixel_x, _target_pixel_y)
        if _pixel is None:
            return False
        _hasTarget = _pixel[0] > 90 or _pixel[1] > 90
    else:
        # Tibia.com: hasTarget means a creature is present, i.e. its HP
        # bar is drawn. The bar color varies with HP% (green, yellow,
        # orange, red, dark red), so test for "bar color", not green:
        # every bar color is saturated, while the window background and
        # the empty bar track are achromatic gray (~70,70,70). Sample
        # the bar's left end (+28..+32, filled even at low HP since the
        # bar depletes right-to-left) and require at least 2 of the 5
        # pixels to be bar-colored.
        if frame is None:
            frame, ox, oy = capture_battle_frame()
            frame_origin = (ox, oy)
        if frame is not None:
            _samples = [
                _frame_pixel(
                    frame, frame_origin[0], frame_origin[1],
                    _target_pixel_x + _dx, _target_pixel_y,
                )
                for _dx in range(5)
            ]
            _bar = [
                sp for sp in _samples
                if sp is not None and _is_bar_color(sp)
            ]
            # 1-HP bar is only 1-2px wide: a single dark-red pixel
            # at the bar start (+28/+29) is a living creature, even
            # though it cannot reach 2/5 bar-colored samples.
            _one_hp = any(
                sp is not None and _is_dark_red_bar(sp)
                for sp in _samples[:2]
            )
            _hasTarget = len(_bar) >= 2 or _one_hp
            _pixel = f"bar samples {_samples} ({len(_bar)}/5 bar-colored)"
            if _one_hp and len(_bar) < 2:
                _pixel += " (1-HP dark-red bar)"
            if _hasTarget:
                _bar_length, _bar_rank = _bar_signature(frame, frame_origin)
        else:
            # Capture failed: single direct read at the bar start,
            # same bar-color test (no 5x screenshot fallback).
            _pixel = ImageLocator.read_pixel(_target_pixel_x, _target_pixel_y)
            if _pixel is None:
                return False
            _hasTarget = _is_bar_color(_pixel)
            _pixel = f"bar pixel {_pixel}"
    global _attack_start_time, _last_attack_issued_at, _last_outline_seen_at
    global _prev_bar_present, _prev_bar_length, _prev_bar_color_rank
    global _prev_row_count, _prev_row_lengths
    _row_count = _battle_row_count(frame, frame_origin)
    _attack_was_active = (
        _last_outline_seen_at is not None
        or _attack_start_time is not None
        or recently_attacking()
    )
    if not _hasTarget:
        if _prev_bar_present and _attack_was_active:
            # Bar was there, now gone, while attacking: the target
            # died (last creature, or list emptied). Loot it.
            note_kill("target bar gone", was_attacking_hint=True)
        if _row_count is not None:
            _prev_row_count = _row_count
        _attack_start_time = None
        _last_attack_issued_at = None
        _last_outline_seen_at = None
        _prev_bar_present = False
        _prev_bar_length = None
        _prev_bar_color_rank = None
        _prev_row_lengths = None
        _log_has_target(False, _pixel)
        return False
    # Retarget fast path (see notes at ATTACK_OUTLINE_ABSENT_SECONDS):
    # bar gone -> present, or bar signature jumped up (dead creature
    # replaced by a fresh one in the first row). Clear the dead
    # target's grace/memory now so loot/next attack are not delayed.
    # Same-creature flicker does not jump the bar, so the toggle
    # protection stays intact.
    if _prev_bar_present is False:
        _clear_attack_timing("new target appeared")
    elif (
        _bar_length is not None
        and _prev_bar_length is not None
        and (
            _bar_length - _prev_bar_length >= _BAR_JUMP_PIXELS
            or (
                _bar_rank is not None
                and _prev_bar_color_rank is not None
                and _bar_rank - _prev_bar_color_rank >= 2
                and _bar_length - _prev_bar_length >= 10
            )
        )
    ):
        if _attack_was_active:
            note_kill(
                f"HP bar jumped {_prev_bar_length}->{_bar_length}px",
                was_attacking_hint=True,
            )
        _clear_attack_timing(
            f"HP bar jumped {_prev_bar_length}->{_bar_length}px "
            "(previous target died)"
        )
    if _row_count is not None:
        if (
            _prev_row_count is not None
            and _row_count < _prev_row_count
            and _attack_was_active
        ):
            note_kill(
                f"battle rows {_prev_row_count}->{_row_count}",
                was_attacking_hint=True,
            )
        _prev_row_count = _row_count
    _row_lengths = _battle_row_lengths(frame, frame_origin)
    if _attack_was_active:
        _reason = signature_kill(_prev_row_lengths, _row_lengths)
        if _reason:
            note_kill(_reason, was_attacking_hint=True)
        elif (
            _prev_row_lengths is not None
            and _row_lengths is not None
            and _prev_row_lengths != _row_lengths
        ):
            # Calibration diagnostics (copy-logs button): show the
            # exact bar lengths around a kill that produced no
            # signal, at most once/sec and only on change.
            global _last_loot_diag_at, _last_loot_diag_sig
            _sig = (tuple(_prev_row_lengths), tuple(_row_lengths))
            _now = time.monotonic()
            if _sig != _last_loot_diag_sig and _now - _last_loot_diag_at >= 1.0:
                _last_loot_diag_sig = _sig
                _last_loot_diag_at = _now
                Console.log(
                    f"Loot diag: battle bars {_prev_row_lengths} -> "
                    f"{_row_lengths}, no kill signal"
                )
    if _row_lengths is not None:
        _prev_row_lengths = _row_lengths
    _prev_bar_present = True
    if _bar_length is not None:
        _prev_bar_length = _bar_length
        _prev_bar_color_rank = _bar_rank
    if _attack_start_time is not None:
        _elapsed = time.monotonic() - _attack_start_time
        if ATTACK_TIMEOUT_SECONDS < _elapsed < 2 * ATTACK_TIMEOUT_SECONDS:
            # Attacking the same target for over the timeout: report
            # no target for a while so walk/loot can take over. The
            # log says why, so it never reads as a pixel misread.
            _log_has_target(
                False, f"{_pixel} (attack timeout window, "
                f"{_elapsed:.0f}s on target)"
            )
            return False
    _log_has_target(True, _pixel)
    return True


def _log_has_target(result: bool, pixel) -> None:
    global _last_has_target
    if result != _last_has_target:
        _last_has_target = result
        Console.log(
            f"hasTarget: {result} (pixel {_target_pixel_x},"
            f"{_target_pixel_y} = {pixel})"
        )


def _attacking_column_offset() -> int:
    # Battle-list attack indicator column, relative to battle.left.
    # Tibia.com's client renders it 1px further right than Pagodera's.
    return 22 if Config.getOTServer() else 23


def _is_attack_indicator(pixel) -> bool:
    # Pagodera marks the attacked row with a bright red frame (R>250).
    return pixel[0] > 250


def _is_red_outline(pixel) -> bool:
    # Tibia.com marks the creature being attacked with a dark-red
    # outline around its battle-list icon (R up to 166 in a 2026-12-12
    # screenshot; R>=90 and R>2*G). ONLY that red outline counts: a
    # black frame means the creature is merely selected, not being
    # attacked, and must not trigger isAttacking. The caller requires
    # a >=10px consecutive run in one frame-edge column, so scattered
    # red sprite pixels inside the icon cannot trigger it.
    return pixel[0] >= 90 and pixel[0] > 2 * pixel[1]


def _scan_red_outline(frame, frame_origin, battle):
    """Detail string when the red attack outline is present in the
    battle strip, else None. Tibia.com: dark-red outline right edge is
    a ~20px vertical run in columns +23..+25; require a >=10px
    consecutive run in one column, scanning only the frame edge, never
    the icon interior, so stray red sprite pixels cannot
    false-positive. A black frame (selected, not attacked) never
    counts. Pagodera: bright red frame pixel (R>250) in column +22."""
    column_x = int(battle.left + _attacking_column_offset())
    if Config.getOTServer():
        rows = [
            int(battle.top + (i * 20))
            for i in range(int(battle.height / 20))
        ]
        for row_y in rows:
            _pixel = _frame_pixel(
                frame, frame_origin[0], frame_origin[1], column_x, row_y
            )
            if _pixel is not None and _is_attack_indicator(_pixel):
                return f"column x={column_x} pixel at y={row_y} = {_pixel}"
        return None
    for scan_x in range(column_x, column_x + 3):
        run = 0
        run_start = None
        for row_y in range(int(battle.top), int(battle.top + battle.height)):
            _pixel = _frame_pixel(
                frame, frame_origin[0], frame_origin[1], scan_x, row_y
            )
            if _pixel is not None and _is_red_outline(_pixel):
                if run == 0:
                    run_start = row_y
                run += 1
            else:
                run = 0
                run_start = None
            if run >= 10:
                return (
                    f"column x={scan_x} red outline run "
                    f"y={run_start}..{row_y}"
                )
    return None


def isAttacking(frame=None, frame_origin=(0, 0)):
    # Without a frame, capture a fresh battle strip (one small region
    # grab) instead of a full-screen screenshot per pixel. The frame is
    # at most one tick old; the grace/memory logic below covers the
    # outline not having rendered into it yet.
    global _last_outline_seen_at, _timeout_pressed_for
    global _outline_absent_since
    if frame is None:
        frame, ox, oy = capture_battle_frame()
        frame_origin = (ox, oy)
        if frame is None:
            return False
    battle = GameUI.getBattleWindow()
    if battle is None or battle.width <= 0 or battle.height <= 0:
        return False
    now = time.monotonic()
    elapsed = (
        now - _attack_start_time if _attack_start_time is not None else None
    )
    if elapsed is not None and elapsed > ATTACK_TIMEOUT_SECONDS:
        # On the same target past the timeout: stop actions once and
        # report not attacking, so walk/loot can take over. Only fires
        # when an attack was actually issued (start time set) -- never
        # on a fresh target.
        if _timeout_pressed_for != _attack_start_time:
            _timeout_pressed_for = _attack_start_time
            Keyboard.press(STOP_ALL_ACTIONS_KEY)
        _log_is_attacking(False, "attack timeout")
        return False
    detail = _scan_red_outline(frame, frame_origin, battle)
    if detail is not None:
        global _last_outline_row
        # Outline on a different battle row than last time, while
        # it was seen moments ago: the client auto-retargeted --
        # the previous creature died. This is the signal that
        # fires when isAttacking never goes False between kills.
        _m = re.search(r"y=(\d+)", detail)
        _y = int(_m.group(1)) if _m else None
        if _y is not None:
            _row = int((_y - battle.top) // _BATTLE_ROW_PITCH)
            if (
                _last_outline_row is not None
                and _row != _last_outline_row
                and _last_outline_seen_at is not None
                and now - _last_outline_seen_at
                < ATTACK_OUTLINE_MEMORY_SECONDS
            ):
                note_kill(
                    "outline moved to another creature",
                    was_attacking_hint=True,
                )
            _last_outline_row = _row
        _last_outline_seen_at = now
        _outline_absent_since = None
        _log_is_attacking(True, detail)
        return True
    if _outline_absent_since is None:
        _outline_absent_since = now
    if (
        _last_outline_seen_at is not None
        and now - _outline_absent_since >= ATTACK_OUTLINE_ABSENT_SECONDS
    ):
        # Outline was seen, then continuously absent: the target
        # died (or the attack really ended). Drop the remaining
        # outline memory instead of blocking loot/retarget for the
        # full 2.5s. Grace after issuing is unaffected (handled
        # below, and _last_outline_seen_at is None until the outline
        # has actually rendered once).
        _last_outline_seen_at = None
    if (
        _last_attack_issued_at is not None
        and now - _last_attack_issued_at < ATTACK_GRACE_SECONDS
    ):
        # Attack just issued; the outline may not have rendered into
        # this frame yet. Report attacking-in-progress rather than
        # inviting a re-click that would toggle the attack off.
        _log_is_attacking(True, "attack grace period")
        return True
    if (
        _last_outline_seen_at is not None
        and now - _last_outline_seen_at < ATTACK_OUTLINE_MEMORY_SECONDS
    ):
        # Outline seen moments ago but missing from this frame
        # (flicker / frame latency). Same reasoning: do not re-click.
        _log_is_attacking(True, "red outline seen recently")
        return True
    _log_is_attacking(False, "no red outline in column")
    return False


def _log_is_attacking(result: bool, detail: str) -> None:
    global _last_is_attacking
    if result != _last_is_attacking:
        _last_is_attacking = result
        Console.log(f"isAttacking: {result} ({detail})")


def attack():
    if Status.is_paused():
        return
    Keyboard.press(STOP_ALL_ACTIONS_KEY)
    time.sleep(0.5)
    global _attack_start_time, _last_attack_issued_at, _last_outline_seen_at
    global _outline_absent_since
    _attack_start_time = time.monotonic()
    _last_attack_issued_at = _attack_start_time
    _last_outline_seen_at = None
    _outline_absent_since = None
    Console.log("Attacking", level="Action")
    Keyboard.press(ATTACK_KEY)
    setHasLoot(True)
    time.sleep(0.1)
