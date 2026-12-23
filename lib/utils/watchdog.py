"""Watchdog: restart the bot after a native crash.

2026-12-21 session died after ~66 min with a Windows access
violation surfaced in the Tk mainloop (faulthandler dump, no
Python traceback). A native crash cannot be caught with
try/except -- the process is gone. So main.py, when elevated,
first runs as a lean parent that spawns the real bot as a child
and restarts it when it exits abnormally (nonzero exit code,
which includes 0xC0000005 access violations). A normal close
(window X, scheduled 06:00 close) exits 0 and is never
restarted. Quick crash loops are capped: 5 restarts when the
child keeps dying within 60s; a run of 60s+ resets the counter.

The child snapshots its GUI state (server/capture/hunt/modules/
running) every few seconds; a restarted child restores it and
resumes hunting instead of coming back paused with defaults.
State lives outside the temp clone so it survives run1 cleanup.
Opt out with KLEBER_NO_WATCHDOG=1.
"""

import json
import os
import subprocess
import tempfile
import time
from datetime import datetime

CHILD_ENV = "KLEBER_WATCHDOG_CHILD"
RESTART_ENV = "KLEBER_WATCHDOG_RESTARTS"
NO_WATCHDOG_ENV = "KLEBER_NO_WATCHDOG"
MAX_QUICK_RESTARTS = 5
QUICK_RUN_SECONDS = 60
RESTART_DELAY_SECONDS = 5
STATE_MAX_AGE_SECONDS = 600
ALIVE_FILE = "watchdog.alive"


def _base_dir() -> str:
    local = os.environ.get("LOCALAPPDATA")
    base = os.path.join(local, "Kleber") if local else os.path.join(
        tempfile.gettempdir(), "Kleber"
    )
    os.makedirs(base, exist_ok=True)
    return base


def state_path() -> str:
    return os.path.join(_base_dir(), "watchdog-state.json")


def save_state(state: dict) -> None:
    try:
        path = state_path()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({**state, "saved_at": time.time()}, f)
        os.replace(tmp, path)
    except Exception:  # noqa: BLE001 - snapshot never breaks GUI
        pass


def load_state(max_age: float = STATE_MAX_AGE_SECONDS) -> dict | None:
    try:
        with open(state_path(), encoding="utf-8") as f:
            state = json.load(f)
        if time.time() - float(state.get("saved_at", 0)) > max_age:
            return None
        return state
    except Exception:  # noqa: BLE001 - no/corrupt state = fresh start
        return None


def should_restart(exit_code: int, quick_restarts: int) -> bool:
    return exit_code != 0 and quick_restarts < MAX_QUICK_RESTARTS


def _log(message: str) -> None:
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] [Watchdog] {message}"
    print(line, flush=True)
    try:
        log_dir = os.path.join(_base_dir(), "logs")
        os.makedirs(log_dir, exist_ok=True)
        with open(os.path.join(log_dir, "watchdog.log"), "a",
                  encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:  # noqa: BLE001 - logging never blocks restart
        pass


def supervise(command: list[str]) -> int:
    """Run `command` as the bot child; restart it after crashes.

    Writes watchdog.alive (our pid) in the cwd so run1.ps1 does
    not delete the temp clone during the restart gap, when no
    bot window exists but we are about to relaunch it.
    """
    alive = os.path.join(os.getcwd(), ALIVE_FILE)
    try:
        with open(alive, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except Exception:  # noqa: BLE001 - best effort
        alive = None
    restarts = 0
    quick_restarts = 0
    try:
        while True:
            env = {**os.environ, CHILD_ENV: "1",
                   RESTART_ENV: str(restarts)}
            started = time.monotonic()
            code = subprocess.run(command, env=env).returncode
            ran = time.monotonic() - started
            if code == 0:
                _log("Bot closed normally; not restarting.")
                return 0
            quick_restarts = 0 if ran >= QUICK_RUN_SECONDS \
                else quick_restarts + 1
            if not should_restart(code, quick_restarts):
                _log(f"Bot crashed again after {ran:.0f}s "
                     f"(exit {code}); giving up after "
                     f"{MAX_QUICK_RESTARTS} quick restarts.")
                return code
            restarts += 1
            _log(f"Bot exited abnormally after {ran:.0f}s "
                 f"(exit {code}); restarting in "
                 f"{RESTART_DELAY_SECONDS}s (restart #{restarts}).")
            time.sleep(RESTART_DELAY_SECONDS)
    except KeyboardInterrupt:
        return 0
    finally:
        if alive:
            try:
                os.remove(alive)
            except Exception:  # noqa: BLE001 - best effort
                pass
