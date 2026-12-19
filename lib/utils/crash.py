"""Crash diagnostics: leave evidence when the bot closes.

2026-12-12/13: the bot lagged after a while and closed with no
traceback in the GUI log. A native crash (OpenCV/DirectShow/Tk),
an OOM kill, or an unhandled thread exception all look identical
from the GUI: the window just disappears. So:

- faulthandler dumps native-crash tracebacks (segfault/abort in
  cv2, Tk, win32) to kleber_crash.log;
- sys.excepthook / threading.excepthook write Python tracebacks
  to the same file AND the GUI log;
- an atexit line records RSS at exit when Python exits cleanly
  enough to run it (its absence after a close is itself a clue:
  hard kill / native crash).

The log lives next to the bot (cwd, which for run1.ps1 is the temp
clone) with a temp-dir fallback. Path is printed at startup.
"""

import atexit
import faulthandler
import os
import sys
import tempfile
import threading
import traceback
from datetime import datetime

_installed = False
_log_path: str | None = None
_log_file = None


def log_path() -> str | None:
    return _log_path


def _open_log():
    for base in (os.getcwd(), tempfile.gettempdir()):
        try:
            path = os.path.join(base, "kleber_crash.log")
            return path, open(path, "a", encoding="utf-8", buffering=1)
        except Exception:  # noqa: BLE001 - try next location
            continue
    return None, None


def _write(text: str) -> None:
    try:
        if _log_file is not None:
            _log_file.write(text)
            _log_file.flush()
    except Exception:  # noqa: BLE001 - diagnostics never crash
        pass


def _stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _excepthook(exc_type, exc, tb):
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    _write(f"\n[{_stamp()}] Unhandled exception:\n{text}")
    try:
        from lib.utils.console import Console

        Console.log(f"Unhandled exception (see {_log_path}): {exc!r}")
    except Exception:  # noqa: BLE001
        pass
    sys.__excepthook__(exc_type, exc, tb)


def _threading_excepthook(args):
    text = "".join(
        traceback.format_exception(
            args.exc_type, args.exc_value, args.exc_traceback
        )
    )
    name = args.thread.name if args.thread else "?"
    _write(f"\n[{_stamp()}] Thread {name} crashed:\n{text}")
    try:
        from lib.utils.console import Console

        Console.log(
            f"Thread {name} crashed (see {_log_path}): "
            f"{args.exc_value!r}"
        )
    except Exception:  # noqa: BLE001
        pass


def _atexit():
    rss = None
    try:
        from lib.utils import resources

        rss = resources.rss_bytes()
    except Exception:  # noqa: BLE001
        pass
    rss_text = (
        f", RSS {rss / (1024 * 1024):.0f} MB" if rss else ""
    )
    _write(f"[{_stamp()}] Bot exiting (atexit{rss_text})\n")


def install() -> str | None:
    """Install crash diagnostics once. Returns the log path."""
    global _installed, _log_path, _log_file
    if _installed:
        return _log_path
    _installed = True
    _log_path, _log_file = _open_log()
    if _log_file is not None:
        try:
            faulthandler.enable(file=_log_file, all_threads=True)
        except Exception:  # noqa: BLE001 - best effort
            pass
        _write(f"\n[{_stamp()}] Bot started, crash log: {_log_path}\n")
    sys.excepthook = _excepthook
    threading.excepthook = _threading_excepthook
    atexit.register(_atexit)
    return _log_path
