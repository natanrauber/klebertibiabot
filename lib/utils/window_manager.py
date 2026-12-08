import win32com.client as comclt
from win32gui import GetForegroundWindow, GetWindowText

wsh = comclt.Dispatch("WScript.Shell")


class WindowManager:

    @staticmethod
    def isActive(name: str) -> bool:
        if name in GetWindowText(GetForegroundWindow()):
            return True
        return False

    @staticmethod
    def activate(name: str) -> bool:
        # A window that is not open (e.g. the Tibia client at the login
        # screen, whose title has no " - " suffix) must not abort the
        # caller: setup() activates several windows in a row, and one
        # missing window used to leave every window minimized.
        try:
            return bool(wsh.AppActivate(name))
        except Exception:  # noqa: BLE001 - any COM failure means "not found"
            return False
