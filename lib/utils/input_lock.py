"""Single input arbiter shared by Keyboard and Mouse.

Main loop, Healer, StatsWorker and Cleaner threads all send
keyboard/mouse input. Without one lock their operations could
interleave (one thread moves the cursor, another clicks).
RLock so a thread holding a sequence (Mouse.lock(True) around
walk/loot/clean) can still press/click inside it, while other
threads wait for the whole sequence.
"""

import threading

input_lock = threading.RLock()


def input_allowed() -> bool:
    """Central gate: no input while paused or disconnected.
    Checked at the input layer so a new module cannot forget
    it. Releases are exempt (callers skip this) so a key/button
    held when pause hits is never left stuck, and the
    STOP_ALL_ACTIONS key is exempt in Keyboard."""
    from lib.utils.status import Status

    return Status.state() == "RUNNING"


def activate_tibia() -> None:
    """Focus the game only when it is not already focused,
    instead of AppActivate on every key/click. Support threads
    still recover focus after the user alt-tabs."""
    from lib.utils.window_manager import WindowManager

    try:
        if not WindowManager.isActive("Tibia"):
            WindowManager.activate("Tibia -")
    except Exception:  # noqa: BLE001 - focus must never kill a thread
        pass
