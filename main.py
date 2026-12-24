import ctypes
import os
import sys

from lib.utils import watchdog


def is_admin() -> bool:
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False


if is_admin():
    if (os.environ.get(watchdog.CHILD_ENV) != "1"
            and os.environ.get(watchdog.NO_WATCHDOG_ENV) != "1"):
        # Lean parent: supervise the real bot and restart it after
        # a native crash (access violation etc.), which no
        # try/except in the bot itself can survive. Normal close
        # exits 0 and is not restarted. GUI/native imports stay in
        # the child so the parent cannot die the same death.
        command = [sys.executable] if getattr(sys, "frozen", False) \
            else [sys.executable, os.path.abspath(sys.argv[0]),
                  *sys.argv[1:]]
        sys.exit(watchdog.supervise(command))
    from lib.setup import setup
    from lib.utils import crash
    from lib.utils.folder_manager import FolderManager
    from lib.utils.gui_manager import GUIManager

    crash.install()
    FolderManager.delete_file("./dist/compiler.exe")
    setup()
    gui_manager = GUIManager()
    gui_manager.start()
else:
    # Elevated process must keep this folder as working directory and get
    # an absolute script path, otherwise ./main.py and ./uid.txt resolve
    # against System32 and the bot never starts
    ctypes.windll.shell32.ShellExecuteW(
        None,
        "runas",
        sys.executable,
        f'"{os.path.abspath(sys.argv[0])}"',
        os.getcwd(),
        1,
    )
