"""OBS outage must pause, never fall back to screen capture.

2026-12-14: Tibia window closed -> OBS unavailable -> bot fell
back to SCREEN capture (black under BattlEye) and walk
template-matched it every tick: walk ticks 300-860ms, CPU
94-98%, resource auto-pause. These tests pin the fix: no screen
screenshot while OBS is selected-but-down, retry-gated probing,
automatic resume, walk pausing without rotating waypoints, and
walk scan throttling/shared map capture for legit screen mode.
"""

import sys
import time
import types
from collections import namedtuple

Box = namedtuple("Box", "left top width height")

_saved = {}


def _stub(name, **attrs):
    _saved[name] = sys.modules.get(name)
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    sys.modules[name] = module
    return module


class _Config:
    source = "obs"

    @staticmethod
    def getCaptureSource():
        return _Config.source

    @staticmethod
    def getObsCameraIndex():
        return 0

    @staticmethod
    def getMonitorX():
        return 0

    @staticmethod
    def getMonitorY():
        return 0

    @staticmethod
    def getMonitorWidth():
        return 1366

    @staticmethod
    def getMonitorHeight():
        return 768


class _FakeImage:
    size = (1366, 768)

    def save(self, _path):
        pass

    def close(self):
        pass

    def crop(self, _box):
        return _FakeImage()


_screen_calls = []


def _screen_screenshot(_filename=None, region=None):
    _screen_calls.append(region)
    return _FakeImage()


_logs = []
_stub("cv2", setNumThreads=lambda *_a: None)
_stub("pyautogui", screenshot=_screen_screenshot,
      pixel=lambda *_a: (0, 0, 0),
      locateOnScreen=lambda *_a, **_k: None)
_stub("PIL", ImageGrab=types.SimpleNamespace(grab=lambda **_k: None))
_stub("pyscreeze", Box=Box)
_stub("lib.config", Config=_Config, ROPE_KEY="r",
      STOP_ALL_ACTIONS_KEY="s")
_stub("lib.utils.console",
      Console=types.SimpleNamespace(log=_logs.append))
_stub("lib.utils.dir", Dir=types.SimpleNamespace(SESSION="/tmp",
                                                 TEMP="/tmp",
                                                 WAYPOINTS="/tmp"))

from lib.utils import image_locator as il  # noqa: E402

# Walk imports: stub its collaborators, keep the real locator
# interface shape via a fake we control per test.
_walk_calls = {"locate": 0, "ready": True, "shot": object()}


class _FakeLocator:
    @staticmethod
    def capture_ready():
        return _walk_calls["ready"]

    @staticmethod
    def screenshot_region_rgb(_box, fresh=False):
        return _walk_calls["shot"]

    @staticmethod
    def get_pos_on_region(_image, _region, grayscale=False,
                          screenshot=None):
        _walk_calls["locate"] += 1
        return Box(10, 10, 5, 5)

    @staticmethod
    def screenshot(*_a, **_k):
        return None


_stub("lib.modules.attack", attack=lambda: None,
      disable_attack=lambda: None, enable_attack=lambda: None,
      hasTarget=lambda: False)
_stub("lib.modules.unstuck", destroy_items=lambda: None,
      rope_all=lambda: None, stack_items=lambda: None)
_stub("lib.utils.image_locator", ImageLocator=_FakeLocator)
_stub("lib.utils.interface",
      GameUI=types.SimpleNamespace(getMap=lambda: Box(0, 0, 106, 109)))
_stub("lib.utils.keyboard",
      Keyboard=types.SimpleNamespace(press=lambda *_a: None))
_clicks = []
_stub("lib.utils.mouse", Mouse=types.SimpleNamespace(
    is_locked=lambda: False, lock=lambda *_a: None,
    get_pos=lambda: (0, 0),
    click_left=_clicks.append, set_pos=lambda *_a, **_k: None))
_stub("lib.utils.status",
      Status=types.SimpleNamespace(is_paused=lambda: False))

from lib.modules import walk as walk_mod  # noqa: E402

for _name, _module in _saved.items():
    if _module is None:
        sys.modules.pop(_name, None)
    else:
        sys.modules[_name] = _module
sys.modules.pop("lib.utils.image_locator", None)
sys.modules.pop("lib.modules.walk", None)


class _FakeObs:
    def __init__(self):
        self.last_error = None
        self.available = False
        self.composite_calls = 0
        self.probe_calls = 0

    def composite(self, _monitor):
        self.composite_calls += 1
        if not self.available:
            self.last_error = "Tibia client window not found"
            return None
        self.last_error = None
        return _FakeImage()

    def composite_region(self, _monitor, _region):
        return self.composite(_monitor)

    def region_rgb(self, _region):
        if not self.available:
            self.last_error = "Tibia client window not found"
            return None
        self.last_error = None
        return object()

    def probe(self):
        self.probe_calls += 1
        if not self.available:
            self.last_error = "Tibia client window not found"
            return False, "OBS Virtual Camera unavailable: x"
        self.last_error = None
        return True, "OBS Virtual Camera active"

    def status_message(self):
        return "OBS Virtual Camera active"


def setup_function():
    _Config.source = "obs"
    _screen_calls.clear()
    _logs.clear()
    _clicks.clear()
    il._obs = _FakeObs()
    il._obs_camera_index = 0
    il._obs_outage_logged = False
    il._obs_active_logged = False
    il._obs_unavailable_until = 0.0
    il._obs_healthy = False
    il._clear_frame_cache()
    walk_mod._waypoints = ["wp1.png", "wp2.png"]
    walk_mod._lastWalkTime = None
    walk_mod._last_walk_scan_at = 0.0
    walk_mod._map_shot = None
    walk_mod._map_shot_at = 0.0
    _walk_calls.update(locate=0, ready=True, shot=object())


def test_obs_outage_never_screens_and_retry_is_gated():
    assert il.ImageLocator.screenshot() is None
    assert _screen_calls == []
    assert il._obs.composite_calls == 1
    # Within the retry interval: no new OBS attempt, no screen.
    assert il.ImageLocator.screenshot() is None
    assert il.ImageLocator.screenshot_bgr() is None
    assert il.ImageLocator.screenshot_rgb() is None
    assert il.ImageLocator.get_pos("x.png") is None
    assert il.ImageLocator.get_all_pos("x.png") == []
    assert il.ImageLocator.capture_ready() is False
    assert il._obs.composite_calls == 1
    assert il._obs.probe_calls == 0
    assert _screen_calls == []
    assert any("Pausing actions" in m for m in _logs)
    assert not any("Falling back to SCREEN" in m for m in _logs)


def test_obs_resumes_after_retry_deadline():
    assert il.ImageLocator.screenshot() is None
    il._obs.available = True
    # Still gated until the deadline passes.
    assert il.ImageLocator.capture_ready() is False
    il._obs_unavailable_until = time.monotonic() - 1
    assert il.ImageLocator.capture_ready() is True
    assert il._obs.probe_calls == 1
    assert il.ImageLocator.screenshot() is not None
    assert _screen_calls == []


def test_screen_source_still_screenshots():
    _Config.source = "screen"
    assert il.ImageLocator.capture_ready() is True
    assert il.ImageLocator.screenshot() is not None
    assert len(_screen_calls) == 1


def test_walk_pauses_without_rotating_when_capture_down():
    _walk_calls["ready"] = False
    walk_mod.walk()
    assert walk_mod._waypoints == ["wp1.png", "wp2.png"]
    assert _walk_calls["locate"] == 0
    assert _clicks == []


def test_walk_scan_is_throttled():
    walk_mod.walk()
    first = _walk_calls["locate"]
    assert first >= 1
    assert len(_clicks) == 1
    # Immediate re-entry (next main-loop tick) does no new scan.
    walk_mod._lastWalkTime = None
    walk_mod.walk()
    assert _walk_calls["locate"] == first


def test_region_capture_is_shared_within_ttl():
    # Phase 4: same region recaptured per template/check within a
    # tick now shares one frame; fresh=True forces a new capture
    # (battle strip / walk map must not read a previous tick).
    il._obs.available = True
    calls = []
    il._obs.region_rgb = lambda _r: calls.append(_r) or object()
    box = Box(10, 10, 40, 100)
    first = il.ImageLocator.screenshot_region_rgb(box)
    assert il.ImageLocator.screenshot_region_rgb(box) is first
    assert len(calls) == 1
    fresh = il.ImageLocator.screenshot_region_rgb(box, fresh=True)
    assert fresh is not first and len(calls) == 2
    # The fresh frame seeds the cache for the next reader.
    assert il.ImageLocator.screenshot_region_rgb(box) is fresh
    # A different region is a different frame.
    il.ImageLocator.screenshot_region_rgb(Box(0, 0, 40, 100))
    assert len(calls) == 3


def test_region_capture_expires_after_ttl():
    il._obs.available = True
    calls = []
    il._obs.region_rgb = lambda _r: calls.append(_r) or object()
    box = Box(10, 10, 40, 100)
    il.ImageLocator.screenshot_region_rgb(box)
    key = il._frame_key(box)
    _at, frame = il._frame_cache[key]
    il._frame_cache[key] = (_at - il._FRAME_TTL_SECONDS - 1, frame)
    il.ImageLocator.screenshot_region_rgb(box)
    assert len(calls) == 2
