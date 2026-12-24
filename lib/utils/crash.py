"""Crash diagnostics in the persistent log folder.

Native crashes (OpenCV/DirectShow/Tk), unhandled Python/thread/Tk
callback exceptions and clean exits all leave evidence in
``%LOCALAPPDATA%\\Kleber\\logs\\kleber_crash.log`` — outside the
run1/run2 temp clone, so the launcher cleanup cannot delete it.
Lines use the standard format with the error origin
(``[time] [Error] [module.py:line] ...``) followed by the traceback.
"""

import atexit
import faulthandler
import os
import sys
import threading
import traceback

from lib.utils import log as _log

_installed = False
_log_path: str | None = None
_log_file = None


def log_path() -> str | None:
    return _log_path


def _write(text: str) -> None:
    try:
        if _log_file is not None:
            _log_file.write(text)
            _log_file.flush()
    except Exception:  # noqa: BLE001 - diagnostics never crash
        pass


def report(kind: str, exc_type, exc, tb) -> None:
    source = _log.origin(tb)
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    _write(
        _log.format_line("Error", source, f"{kind}: {exc!r}")
        + f"\n{text}\n"
    )
    try:
        from lib.utils.console import Console

        Console.log(
            f"{kind}: {exc!r} (see {_log_path})",
            level="Error",
            source=source,
        )
    except Exception:  # noqa: BLE001
        pass


def _excepthook(exc_type, exc, tb):
    report("Unhandled exception", exc_type, exc, tb)
    sys.__excepthook__(exc_type, exc, tb)


def _threading_excepthook(args):
    name = args.thread.name if args.thread else "?"
    report(
        f"Thread {name} crashed",
        args.exc_type,
        args.exc_value,
        args.exc_traceback,
    )


def report_callback_exception(exc_type, exc, tb):
    """Tk callback hook: assign to root.report_callback_exception."""
    report("Tk callback exception", exc_type, exc, tb)


def _atexit():
    rss = None
    try:
        from lib.utils import resources

        rss = resources.rss_bytes()
    except Exception:  # noqa: BLE001
        pass
    rss_text = f", RSS {rss / (1024 * 1024):.0f} MB" if rss else ""
    _write(
        _log.format_line(
            "Info", "crash.py", f"Bot exiting (atexit{rss_text})"
        )
        + "\n"
    )


def install() -> str | None:
    """Install crash diagnostics once. Returns the log path."""
    global _installed, _log_path, _log_file
    if _installed:
        return _log_path
    _installed = True
    try:
        _log_path = os.path.join(_log.log_dir(), "kleber_crash.log")
        _log_file = open(_log_path, "a", encoding="utf-8", buffering=1)
        faulthandler.enable(file=_log_file, all_threads=True)
        _write(
            _log.format_line(
                "Config", "crash.py", f"Bot started, crash log: {_log_path}"
            )
            + "\n"
        )
    except Exception:  # noqa: BLE001 - best effort
        _log_path, _log_file = None, None
    sys.excepthook = _excepthook
    threading.excepthook = _threading_excepthook
    atexit.register(_atexit)
    return _log_path
