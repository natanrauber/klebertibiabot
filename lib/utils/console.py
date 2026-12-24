"""GUI console: standardized, colored, persistent log lines.

``Console.log(msg)`` formats ``[time] [Level] [module.py] msg``
(see lib.utils.log), appends it to the session file in
%LOCALAPPDATA%\\Kleber\\logs, and shows it in the Tk text widget
colored by level. Worker threads never touch Tk: lines queue and
drain on the main thread. The widget keeps only recent lines; the
full session is in the file.
"""

import queue
import sys
import tkinter as tk
from tkinter import ttk

from lib.utils import log as _log

MAX_LOG_LINES = 500
_TRIM_TO_LINES = 400


class Console(ttk.Frame):
    _active: "Console | None" = None
    _last_key = ""

    def __init__(self, master: ttk.Frame):
        ttk.Frame.__init__(self, master=master)
        self.text = tk.Text(self, wrap="word", bg="#F9F9F9")
        self.text.pack(side="left", fill="both", expand=True)
        for level, (fg, bg) in _log.COLORS.items():
            self.text.tag_configure(
                level,
                foreground=fg,
                background=bg or "#F9F9F9",
                font=(
                    "TkDefaultFont",
                    9,
                    "bold" if level == "Error" else "normal",
                ),
            )
        self._queue: queue.Queue = queue.Queue()
        Console._active = self
        sys.stdout = self
        sys.stderr = self
        self.after(100, self._drain)

    # -- stdout/stderr compatibility ---------------------------------
    def write(self, message: str):
        for chunk in message.splitlines():
            if chunk.strip():
                self._queue.put(
                    _log.emit(chunk.strip(), source=_log.caller_source())
                )

    def flush(self):
        pass

    # -- display ------------------------------------------------------
    def _drain(self):
        try:
            while True:
                try:
                    line, level = self._queue.get_nowait()
                except queue.Empty:
                    break
                self.text.insert("end", line + "\n", level)
            self._trim()
            self.text.see("end")
        except Exception:  # noqa: BLE001 - logging must never crash
            pass
        finally:
            self.after(100, self._drain)

    def _trim(self):
        try:
            lines = int(self.text.index("end-1c").split(".")[0])
            if lines > MAX_LOG_LINES:
                self.text.delete("1.0", f"{lines - _TRIM_TO_LINES}.0")
        except Exception:  # noqa: BLE001 - logging must never crash
            pass

    def get_text(self) -> str:
        """Visible log text for the copy button (full session: file)."""
        try:
            while True:
                try:
                    line, level = self._queue.get_nowait()
                except queue.Empty:
                    break
                self.text.insert("end", line + "\n", level)
            self._trim()
            return self.text.get("1.0", "end-1c")
        except Exception:  # noqa: BLE001 - never crash on copy
            return ""

    # -- the one entry point ------------------------------------------
    @staticmethod
    def log(msg: str, level: str | None = None,
            source: str | None = None) -> None:
        key = f"{level}|{source}|{msg}"
        if key == Console._last_key:
            return
        Console._last_key = key
        line, resolved = _log.emit(msg, level=level, source=source)
        if Console._active is not None:
            Console._active._queue.put((line, resolved))
        else:
            # Before the GUI exists (startup): real stdout, plain.
            sys.__stdout__.write(line + "\n")
