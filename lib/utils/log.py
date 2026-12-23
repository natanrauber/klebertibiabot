"""Standardized, persistent log lines for the whole bot.

Every line, in the GUI console and in the session file alike, is

    [HH:MM:SS] [Level] [module.py] message

Levels: Action (the bot did something in game), Config (a setting
changed), Info, Warning, Error, Debug (resource/slow-tick noise).
Callers may pass a level/source explicitly; otherwise the level is
inferred from the message and the source is the caller's file, so
existing ``Console.log(msg)`` call sites are standardized as-is.
Errors carry ``module.py:line`` so the origin is in the line itself.

Session logs live in ``%LOCALAPPDATA%\\Kleber\\logs`` (temp fallback),
never in the run1/run2 temp clone, so they survive both a crash and
the launcher deleting the clone. One file per process start; the
newest ``_KEEP_SESSIONS`` files are kept.
"""

import inspect
import os
import platform
import re
import sys
import tempfile
import threading
from datetime import datetime

LEVELS = ("Action", "Config", "Info", "Warning", "Error", "Debug")

# Tk foreground/background per level (console is a light surface).
COLORS = {
    "Action": ("#1a7f37", None),
    "Config": ("#0969da", None),
    "Info": ("#24292f", None),
    "Warning": ("#9a6700", "#fff8c5"),
    "Error": ("#b42318", "#ffebe9"),
    "Debug": ("#6e7781", None),
}

_KEEP_SESSIONS = 30
_lock = threading.Lock()
_session_path: str | None = None
_session_file = None


def log_dir() -> str:
    """Persistent log folder, created on demand."""
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    path = os.path.join(base, "Kleber", "logs")
    os.makedirs(path, exist_ok=True)
    return path


def session_path() -> str | None:
    with _lock:
        _open_session()
    return _session_path


def _prune(folder: str) -> None:
    try:
        names = sorted(
            n
            for n in os.listdir(folder)
            if n.startswith("kleber_") and n.endswith(".log")
        )
        for name in names[:-_KEEP_SESSIONS]:
            os.remove(os.path.join(folder, name))
    except Exception:  # noqa: BLE001 - logging must never crash
        pass


def _open_session() -> None:
    global _session_path, _session_file
    if _session_file is not None:
        return
    try:
        folder = log_dir()
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        _session_path = os.path.join(
            folder, f"kleber_{stamp}_{os.getpid()}.log"
        )
        _session_file = open(
            _session_path, "a", encoding="utf-8", buffering=1
        )
        branch = os.environ.get("KLEBER_BRANCH", "?")
        _session_file.write(
            format_line(
                "Config",
                "log.py",
                f"Session started (pid {os.getpid()}, "
                f"python {platform.python_version()}, "
                f"branch {branch}, cwd {os.getcwd()}, "
                f"log {_session_path})",
            )
            + "\n"
        )
        _prune(folder)
    except Exception:  # noqa: BLE001 - logging must never crash
        _session_path, _session_file = None, None


def append(line: str) -> None:
    """Append one formatted line to the session file (line-buffered,
    so the last line before a crash is already on disk)."""
    with _lock:
        _open_session()
        try:
            if _session_file is not None:
                _session_file.write(line + "\n")
        except Exception:  # noqa: BLE001 - logging must never crash
            pass


def format_line(level: str, source: str, msg: str) -> str:
    stamp = datetime.now().strftime("%H:%M:%S")
    return f"[{stamp}] [{level}] [{source}] {msg}"


_ERROR = re.compile(
    r"setup failed|layout failed|scan error|crashed|exception|"
    r"traceback|unhandled",
    re.IGNORECASE,
)
_WARNING = re.compile(
    r"WARNING|cannot find|can't find|unavailable|invalid|"
    r"select .* first|disabled \(no|not reloading|ignored|"
    r"connection lost|disconnected|paused actions",
    re.IGNORECASE,
)
_ACTION = re.compile(
    r"^(casting|healing|equipping|eating|dropping|attacking|"
    r"looting|moving|destroying|retarget|kill detected|"
    r"loot: alt|removing cleaner)",
    re.IGNORECASE,
)
_CONFIG = re.compile(
    r"^(server|monitor|capture|camera index|selected hunt|"
    r"selected container|pause key|attack|heal|walk|loot|eat|"
    r"drop|haste|ring|utura|strike|crash log|session log):",
    re.IGNORECASE,
)
_DEBUG = re.compile(r"^(resources:|slow tick:)", re.IGNORECASE)


def classify(msg: str) -> str:
    """Infer the level of a message that did not declare one."""
    text = msg.strip()
    if _ERROR.search(text):
        return "Error"
    if _WARNING.search(text):
        return "Warning"
    if _DEBUG.search(text):
        return "Debug"
    if _ACTION.search(text):
        return "Action"
    if _CONFIG.search(text):
        return "Config"
    return "Info"


def caller_source(skip_files=("log.py", "console.py")) -> str:
    """Basename of the first caller outside the logging plumbing."""
    for frame in inspect.stack()[1:]:
        name = os.path.basename(frame.filename)
        if name not in skip_files:
            return name
    return "kleber.py"


def origin(tb) -> str:
    """``module.py:line`` of the deepest traceback frame."""
    last = None
    while tb is not None:
        last = tb
        tb = tb.tb_next
    if last is None:
        return "kleber.py"
    name = os.path.basename(last.tb_frame.f_code.co_filename)
    return f"{name}:{last.tb_lineno}"


def emit(msg: str, level: str | None = None,
         source: str | None = None) -> tuple[str, str]:
    """Format, persist and return ``(line, level)`` for display."""
    level = level if level in LEVELS else classify(msg)
    source = source or caller_source()
    if level == "Error" and ":" not in source:
        # Pin the exact call site; other levels stay module-only.
        for frame in inspect.stack()[1:]:
            if os.path.basename(frame.filename) == source:
                source = f"{source}:{frame.lineno}"
                break
    line = format_line(level, source, msg)
    append(line)
    return line, level


if __name__ == "__main__":  # pragma: no cover - manual smoke check
    print(emit("Casting haste", "Action", "haste.py")[0], file=sys.stderr)
