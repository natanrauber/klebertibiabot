"""Game-session (logged-in) detection.

2026-12-14 long session: the game connection dropped, the
character logged out, and the bot kept running against the
login screen. The interface boxes (battle/map/health) are
located once at setup and never revalidated, so walk kept
template-matching a map that was not there, attack/loot kept
reading a battle strip that was not there, and the healer /
stats / cleaner threads kept scanning -- CPU saturation and
clicks/keys aimed at a logged-out client.

This module distinguishes that from an OBS capture outage:
- capture returns no frame at all -> OBS outage, handled by
  ImageLocator.capture_ready(); NOT counted as a logout.
- capture works but every in-game interface anchor (battle
  window title, map controls, local chat) is missing -> the
  character is not in game (logout / character select /
  loading). Actions pause on the first all-missing probe;
  after MISSING_THRESHOLD consecutive misses it is declared
  disconnected and logged once.
- the modal "Connection lost" dialog is visible -> the
  connection dropped even though the frozen game screen (and
  its anchors) may still match behind the dialog. Checked
  before the anchors, pauses immediately, declared
  disconnected on the first sighting. Detection only: the
  bot never clicks the dialog's Ok button; the user dismisses
  it and logs back in, then anchors returning resumes.
- while paused, one cheap probe (one screenshot, anchors
  matched against the shared frame, early exit on first hit)
  every DISCONNECTED_PROBE_SECONDS; any anchor returning
  resumes automatically.

Probing is throttled (PROBE_INTERVAL_SECONDS while logged in)
so the per-tick gate is just a monotonic-clock compare.
"""

import threading
import time

from lib.utils.console import Console
from lib.utils.image_locator import ImageLocator
from lib.utils.interface import GameUI

PROBE_INTERVAL_SECONDS = 3.0
DISCONNECTED_PROBE_SECONDS = 5.0
MISSING_THRESHOLD = 3

_lock = threading.Lock()
_state = "unknown"  # unknown | ready | suspect | disconnected | connection_lost
_missing = 0
_next_probe_at = 0.0
_resume_refresh_pending = False


def _probe_interface():
    """True: an in-game anchor is visible. False: capture works
    but no anchor is (logged out). "connection_lost": the modal
    Connection lost dialog is visible (checked first -- it
    overlays the frozen game screen, so anchors can still
    match behind it). None: no capture at all (OBS outage --
    not a logout, never counted as one). One screenshot shared
    by every template match."""
    shot = ImageLocator.screenshot_bgr()
    if shot is None:
        return None
    if ImageLocator.get_pos(
        GameUI.connection_lost_template(), screenshot=shot
    ) is not None:
        return "connection_lost"
    for template in GameUI.session_anchor_templates():
        if ImageLocator.get_pos(template, screenshot=shot) is not None:
            return True
    return False


def session_ready(now=None, probe=None) -> bool:
    """Per-tick gate for the main loop. True only while the
    character is in game. Probes at most once per interval;
    between probes this is a clock compare."""
    global _state, _missing, _next_probe_at, _resume_refresh_pending
    if now is None:
        now = time.monotonic()
    with _lock:
        if now < _next_probe_at:
            return _state in ("unknown", "ready")
    result = (probe or _probe_interface)()
    with _lock:
        if result is None:
            # Capture outage: ImageLocator.capture_ready() owns
            # that pause/retry; do not count it as a logout.
            _next_probe_at = now + DISCONNECTED_PROBE_SECONDS
            return False
        if result == "connection_lost":
            # Definitive disconnect, no threshold: pause now.
            # Never click Ok -- the user dismisses the dialog
            # and logs back in; anchors returning resumes.
            if _state != "connection_lost":
                Console.log(
                    "Session: 'Connection lost' dialog detected "
                    "-- disconnected. Pausing walk/attack/loot/"
                    "heal/stats; not clicking Ok. Checking for "
                    f"login every {DISCONNECTED_PROBE_SECONDS:.0f}s."
                )
            _state = "connection_lost"
            _missing = MISSING_THRESHOLD
            _next_probe_at = now + DISCONNECTED_PROBE_SECONDS
            return False
        if result:
            if _state in ("disconnected", "connection_lost"):
                Console.log(
                    "Session: interface back -- logged in again, "
                    "resuming actions."
                )
                _resume_refresh_pending = True
            elif _state == "suspect":
                Console.log("Session: interface back, resuming actions.")
            _state = "ready"
            _missing = 0
            _next_probe_at = now + PROBE_INTERVAL_SECONDS
            return True
        _missing += 1
        if _missing >= MISSING_THRESHOLD:
            if _state == "connection_lost":
                # Dialog dismissed but no interface yet (login
                # screen): still disconnected, keep waiting.
                Console.log(
                    "Session: 'Connection lost' dialog gone but "
                    "game interface not back -- still logged out. "
                    f"Checking for login every "
                    f"{DISCONNECTED_PROBE_SECONDS:.0f}s."
                )
            elif _state != "disconnected":
                Console.log(
                    "Session: game interface not found "
                    f"({_missing} checks) -- disconnected / logged "
                    "out. Pausing walk/attack/loot/heal/stats; "
                    f"checking for login every "
                    f"{DISCONNECTED_PROBE_SECONDS:.0f}s."
                )
            _state = "disconnected"
            _next_probe_at = now + DISCONNECTED_PROBE_SECONDS
        else:
            if _state != "suspect":
                Console.log(
                    "Session: game interface missing -- pausing "
                    "actions until it returns (logout/loading?)."
                )
            _state = "suspect"
            _next_probe_at = now + PROBE_INTERVAL_SECONDS
        return False


def session_paused() -> bool:
    """For worker threads (healer/stats/cleaner): True while the
    interface is missing/disconnected. Never probes -- the main
    loop owns probing; threads just wait."""
    with _lock:
        return _state in ("suspect", "disconnected", "connection_lost")


def consume_resume_refresh() -> bool:
    """True once after a sustained disconnect ends, so the
    caller can re-locate interface boxes that may have moved
    while logged out."""
    global _resume_refresh_pending
    with _lock:
        pending = _resume_refresh_pending
        _resume_refresh_pending = False
        return pending


def reset_session_state() -> None:
    """Forget the state (server switch / reload): next tick
    probes immediately against the new server's templates."""
    global _state, _missing, _next_probe_at, _resume_refresh_pending
    with _lock:
        _state = "unknown"
        _missing = 0
        _next_probe_at = 0.0
        _resume_refresh_pending = False
