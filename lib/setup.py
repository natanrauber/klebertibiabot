import os

from lib.config import Config
from lib.uid import uid
from lib.utils.dir import Dir
from lib.utils.folder_manager import FolderManager
from lib.utils.window_manager import WindowManager


def setup() -> None:
    if not os.path.exists(Dir.SESSION):
        os.makedirs(Dir.SESSION)

    if not os.path.exists(Dir.TEMP):
        os.makedirs(Dir.TEMP)

    # No Win+M anymore: minimizing every window and relying on AppActivate
    # to bring them back left the user with a minimized desktop and a
    # closed bot when a restore failed. Each activate() restores a
    # minimized window before focusing it, so just bring forward the
    # windows the bot needs.
    FolderManager.clear_folder(Dir.SESSION)
    # Session folder is NOT opened here anymore (it popped an
    # Explorer window on every startup/server switch); the GUI
    # has a "Session folder" button for that.
    WindowManager.activate("Tibia -")
    if not Config.getOTServer() and Config.getCaptureSource() != "obs":
        WindowManager.activate("Projector")
    WindowManager.activate(uid)
