import os
from os import listdir
from typing import Optional

from genericpath import isfile


class _DirMeta(type):
    """Resolves server-dependent image folders against the current server.

    The image templates differ per server, so BLACKLIST, CONTAINERS,
    DESTROY, FOOD, HEALTH, INTERFACE and WAYPOINTS point at
    ``images/<server>/...`` for the server selected in Config. They are
    resolved on every access (not stored as class attributes) so switching
    the server at runtime takes effect immediately.
    """

    _SERVER_DIRS = {
        "BLACKLIST": "blacklist",
        "CONTAINERS": "containers",
        "DESTROY": "destroy",
        "FOOD": "food",
        "HEALTH": "heal",
        "INTERFACE": "interface",
        "WAYPOINTS": "waypoints",
    }

    # Server name -> image folder (Pagodera's folder is lowercase;
    # Windows would not care, Linux does).
    _SERVER_FOLDERS = {"Tibia.com": "Tibia.com", "Pagodera": "pagodera"}

    def __getattr__(cls, name: str) -> str:
        folder = _DirMeta._SERVER_DIRS.get(name)
        if folder is None:
            raise AttributeError(name)
        server = _DirMeta._SERVER_FOLDERS.get(cls._server, cls._server)
        return f"{cls.CWD}/images/{server}/{folder}"


class Dir(metaclass=_DirMeta):
    CWD = os.getcwd().replace("\\", "/")
    _server: str = "Tibia.com"
    # Runtime folders, shared by every server.
    SESSION = f"{CWD}/images/session"
    TEMP = f"{CWD}/images/temp"

    @staticmethod
    def setServer(server: str) -> None:
        Dir._server = server

    @staticmethod
    def getFiles(
        dir: str,
        fullPath: bool = True,
        rstrip: Optional[int] = None,
    ) -> list[str]:
        return [
            (f"{dir}/{f}" if fullPath else f)[:rstrip]
            for f in listdir(dir)
            if isfile(f"{dir}/{f}")
        ]

    @staticmethod
    def getFolders(
        dir: str,
        fullPath: bool = True,
    ) -> list[str]:
        return [
            (f"{dir}/{d}" if fullPath else d)
            for d in os.listdir(dir)
            if os.path.isdir(os.path.join(dir, d))
        ]
