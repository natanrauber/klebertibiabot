import os
import tempfile

os.environ["LOCALAPPDATA"] = tempfile.mkdtemp()

from lib.utils import watchdog


def test_should_restart_only_on_abnormal_exit():
    assert watchdog.should_restart(-1073741819, 0)  # 0xC0000005
    assert watchdog.should_restart(1, 4)
    assert not watchdog.should_restart(0, 0)  # normal close
    assert not watchdog.should_restart(1, watchdog.MAX_QUICK_RESTARTS)


def test_state_roundtrip_and_staleness():
    watchdog.save_state({"server": "Tibia.com", "running": True})
    state = watchdog.load_state()
    assert state["server"] == "Tibia.com"
    assert state["running"] is True
    assert watchdog.load_state(max_age=-1) is None
