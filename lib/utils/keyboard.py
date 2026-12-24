from pynput.keyboard import Controller, Key, KeyCode

from lib.utils import pause_hotkey
from lib.utils.input_lock import activate_tibia, input_allowed, input_lock


class Keyboard:

    @staticmethod
    def press(key: Key | KeyCode) -> None:
        with input_lock:
            # STOP_ALL_ACTIONS (Key.pause) must work while paused:
            # Status.pause() itself sends it after setting paused.
            if key != Key.pause and not input_allowed():
                return
            if key == Key.pause:
                # Don't let the global Pause hotkey listener
                # mistake our own key for the user's.
                pause_hotkey.mark_synthetic_pause()
            activate_tibia()
            Controller().tap(key)

    @staticmethod
    def hold(key: Key | KeyCode) -> None:
        with input_lock:
            if key != Key.pause and not input_allowed():
                return
            if key == Key.pause:
                pause_hotkey.mark_synthetic_pause()
            activate_tibia()
            Controller().press(key)

    @staticmethod
    def release(key: Key | KeyCode) -> None:
        # Always allowed: a held key must never stay stuck
        # because pause/disconnect hit mid-sequence.
        with input_lock:
            activate_tibia()
            Controller().release(key)
