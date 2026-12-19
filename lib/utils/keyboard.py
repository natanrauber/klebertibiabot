from pynput.keyboard import Controller, Key, KeyCode

from lib.utils import pause_hotkey
from lib.utils.window_manager import WindowManager


class Keyboard:

    @staticmethod
    def press(key: Key | KeyCode) -> None:
        if key == Key.pause:
            # STOP_ALL_ACTIONS: don't let the global Pause hotkey
            # listener mistake our own key for the user's.
            pause_hotkey.mark_synthetic_pause()
        WindowManager.activate("Tibia -")
        Controller().tap(key)

    @staticmethod
    def hold(key: Key | KeyCode) -> None:
        if key == Key.pause:
            pause_hotkey.mark_synthetic_pause()
        WindowManager.activate("Tibia -")
        Controller().press(key)

    @staticmethod
    def release(key: Key | KeyCode) -> None:
        WindowManager.activate("Tibia -")
        Controller().release(key)
