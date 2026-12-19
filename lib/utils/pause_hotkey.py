"""Global Pause/Break hotkey: toggle bot pause from any window.

A pynput global listener receives the Pause key even while the
Tibia window has focus. Two traps are handled here:

1. The bot itself SENDS the Pause key (STOP_ALL_ACTIONS_KEY =
   Key.pause, tapped by Status.pause() and the attack timeout).
   Without a guard, pausing would echo back through the listener
   and instantly resume, forever. Keyboard.press/hold therefore
   call mark_synthetic_pause() before sending, and the listener
   ignores Pause events for a short window afterwards.
2. Holding the key auto-repeats press events. Only the first
   press (until release) counts, plus a minimum interval between
   accepted toggles.

The listener thread never touches Tk: accepted presses go into a
queue that the GUI thread drains via poll() on an after() timer.
If the listener cannot start, it logs once and the bot runs
normally without the hotkey.

Note: if Tibia runs elevated (as administrator) and the bot does
not, Windows may not deliver the key to this hook while Tibia is
focused; running both at the same privilege level fixes that.
"""

import queue
import time

from lib.utils.console import Console

# Ignore Pause events this long after the bot itself sends one.
SYNTHETIC_GUARD_SECONDS = 0.5
# Minimum interval between two accepted physical toggles.
MIN_TOGGLE_INTERVAL_SECONDS = 0.3

# VK_PAUSE on Windows.
_VK_PAUSE = 0x13

_synthetic_until = 0.0


def mark_synthetic_pause() -> None:
    """Call right before the bot sends the Pause key itself."""
    global _synthetic_until
    _synthetic_until = time.monotonic() + SYNTHETIC_GUARD_SECONDS


def _is_pause_key(key) -> bool:
    if getattr(key, "vk", None) == _VK_PAUSE:
        return True
    if getattr(key, "name", None) == "pause":
        return True
    return str(key) == "Key.pause"


class PauseHotkey:
    def __init__(self, on_toggle):
        self._on_toggle = on_toggle
        self._requests: queue.Queue = queue.Queue()
        self._held = False
        self._last_toggle = 0.0
        self._listener = None
        self._failed = False

    def start(self) -> bool:
        try:
            from pynput import keyboard

            self._listener = keyboard.Listener(
                on_press=self._on_press,
                on_release=self._on_release,
            )
            self._listener.daemon = True
            self._listener.start()
        except Exception as exc:  # noqa: BLE001 - hotkey is optional
            if not self._failed:
                self._failed = True
                Console.log(
                    f"Pause key: global listener unavailable ({exc}); "
                    "hotkey disabled"
                )
            return False
        Console.log("Pause key: global hotkey active (toggles pause)")
        return True

    def stop(self) -> None:
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:  # noqa: BLE001
                pass
            self._listener = None

    def _on_press(self, key) -> None:
        if not _is_pause_key(key):
            return
        if self._held:
            return  # auto-repeat while held
        self._held = True
        now = time.monotonic()
        if now < _synthetic_until:
            return  # the bot sent this Pause itself
        if now - self._last_toggle < MIN_TOGGLE_INTERVAL_SECONDS:
            return
        self._last_toggle = now
        self._requests.put(now)

    def _on_release(self, key) -> None:
        if _is_pause_key(key):
            self._held = False

    def poll(self) -> int:
        """GUI thread: run pending toggles. Returns how many ran."""
        ran = 0
        while True:
            try:
                self._requests.get_nowait()
            except queue.Empty:
                return ran
            self._on_toggle()
            ran += 1
