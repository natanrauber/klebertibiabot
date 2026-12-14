import queue
import sys
import tkinter as tk
from tkinter import ttk

from lib.utils.datetime import dateTime

# The log widget used to grow without bound for the whole session
# (every line ever printed stayed in the Tk text widget), which
# steadily eats memory and makes each insert/see slower -- a prime
# suspect in the 2026-12-12 slowdown. Keep only the most recent
# lines; older history is not needed to debug a live run.
MAX_LOG_LINES = 500
_TRIM_TO_LINES = 400


class Console(ttk.Frame):

    def __init__(self, master: ttk.Frame):
        ttk.Frame.__init__(self, master=master)
        self.text = tk.Text(self, wrap="word", bg="#F9F9F9")
        self.text.pack(side="left", fill="both", expand=True)
        # write() is called from worker threads (main loop, heal,
        # cleaners) via sys.stdout/stderr. Tk widgets are not
        # thread-safe: touching them off the main thread can corrupt
        # state, hang, or crash after a while. Queue the text and
        # drain it on the Tk main thread with after().
        self._queue: queue.Queue = queue.Queue()
        sys.stdout = self
        sys.stderr = self
        self.after(100, self._drain)

    def write(self, message: str):
        self._queue.put(message)

    def _drain(self):
        try:
            chunks = []
            while True:
                try:
                    chunks.append(self._queue.get_nowait())
                except queue.Empty:
                    break
            if chunks:
                self.text.insert("end", "".join(chunks))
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
        """All log text currently shown, for the copy-logs button.
        Drains the pending queue first so the copy is complete."""
        try:
            chunks = []
            while True:
                try:
                    chunks.append(self._queue.get_nowait())
                except queue.Empty:
                    break
            if chunks:
                self.text.insert("end", "".join(chunks))
                self._trim()
            return self.text.get("1.0", "end-1c")
        except Exception:  # noqa: BLE001 - never crash on copy
            return ""

    def flush(self):
        """
        Does nothing.
        Required for compatibility with sys.stdout and sys.stderr.
        """
        pass

    _last_msg = ""

    @staticmethod
    def log(msg: str) -> None:
        if msg == Console._last_msg:
            return
        Console._last_msg = msg
        print(f"[{dateTime()}] {msg}")
