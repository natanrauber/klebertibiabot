import win32com.client as comclt
import win32con
import win32gui
from win32gui import GetForegroundWindow, GetWindowText

wsh = comclt.Dispatch("WScript.Shell")


def _find_window(name: str):
    """HWND of the first visible window whose title starts with name."""
    found = []

    def _enum(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            if win32gui.GetWindowText(hwnd).startswith(name):
                found.append(hwnd)
                return False
        return True

    win32gui.EnumWindows(_enum, None)
    return found[0] if found else None


class WindowManager:

    @staticmethod
    def isActive(name: str) -> bool:
        if name in GetWindowText(GetForegroundWindow()):
            return True
        return False

    @staticmethod
    def activate(name: str) -> bool:
        # AppActivate alone cannot restore windows minimized with Win+M
        # (Show Desktop): restore the window first, then bring it to the
        # front. Never raise: setup() activates several windows in a row,
        # and a failure in one must not abort the rest or close the bot.
        try:
            hwnd = _find_window(name)
        except Exception:  # noqa: BLE001 - fall back to AppActivate alone
            hwnd = None
        if hwnd is not None:
            try:
                if win32gui.IsIconic(hwnd):
                    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            except Exception:  # noqa: BLE001 - focus may still work
                pass
        try:
            if wsh.AppActivate(name):
                return True
        except Exception:  # noqa: BLE001 - any COM failure means "not found"
            pass
        return hwnd is not None
