import win32com.client as comclt
import win32con
import win32gui
from win32gui import GetForegroundWindow, GetWindowText

wsh = comclt.Dispatch("WScript.Shell")


def _find_window(name: str):
    """HWND of the first visible window whose title starts with name.

    The callback must always return True: returning False to stop
    early makes pywin32 raise pywintypes.error even though the
    window WAS found (same trap obs_capture documents)."""
    found = []

    def _enum(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            if win32gui.GetWindowText(hwnd).startswith(name):
                found.append(hwnd)
        return True

    try:
        win32gui.EnumWindows(_enum, None)
    except Exception:  # noqa: BLE001 - treat as not found
        return None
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

    @staticmethod
    def get_window_rect(name: str):
        """Outer rect (x, y, width, height) of the first visible
        window whose title starts with name, in virtual-screen
        coordinates, or None. Used to size the bot window into
        the free strip beside the Tibia window."""
        hwnd = _find_window(name)
        if hwnd is None:
            return None
        try:
            if win32gui.IsIconic(hwnd):
                return None
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        except Exception:  # noqa: BLE001 - window closed mid-call
            return None
        if right - left <= 0 or bottom - top <= 0:
            return None
        return (int(left), int(top), int(right - left), int(bottom - top))

    @staticmethod
    def get_client_rect(name: str):
        """Client-area rect (x, y, width, height) in virtual-screen
        coordinates, or None. Fallback when the outer rect is
        unavailable."""
        hwnd = _find_window(name)
        if hwnd is None:
            return None
        try:
            if win32gui.IsIconic(hwnd):
                return None
            origin_x, origin_y = win32gui.ClientToScreen(hwnd, (0, 0))
            _l, _t, width, height = win32gui.GetClientRect(hwnd)
        except Exception:  # noqa: BLE001 - window closed mid-call
            return None
        if width <= 0 or height <= 0:
            return None
        return (int(origin_x), int(origin_y), int(width), int(height))
