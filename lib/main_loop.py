import time
from datetime import datetime

from lib.action import executeAction
from lib.utils import crash, resources
from lib.utils.status import Status


def main_loop() -> None:
    """
    Executes actions until the current time is 06:00.
    If the program is paused, execution is stopped.
    """
    while not (datetime.now().hour == 6 and datetime.now().minute == 0):
        if Status.is_paused():
            break
        tick_start = time.monotonic()
        try:
            executeAction()
        except Exception as e:  # noqa: BLE001 - log origin, pause, keep GUI
            crash.report("Main loop error", type(e), e, e.__traceback__)
            Status.pause()
            break
        # Throttle: with nothing to do a tick is just a few capture
        # reads, and an unthrottled loop spins those (full-frame
        # OBS reads + conversions) as fast as the CPU allows,
        # starving the Tk main thread and the game. 30ms floor
        # (~33 ticks/s max) is well above the action cadence.
        elapsed = time.monotonic() - tick_start
        resources.note_slow_tick(elapsed)
        if elapsed < 0.03:
            time.sleep(0.03 - elapsed)

    if datetime.now().hour == 6 and datetime.now().minute == 0:
        Status.exit()
