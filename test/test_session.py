"""Disconnect/logout handling.

2026-12-14 long session: connection dropped, character logged
out, bot kept walk/attack/loot/heal scanning the login screen
(interface boxes are cached at setup, never revalidated) until
CPU saturated. These tests pin the session gate: pause on the
first all-anchors-missing probe, declare disconnected after a
sustained miss, throttled cheap probing while out, automatic
resume (+ one interface refresh) on login, and OBS capture
outage (no frame) never counted as a logout.
"""

import sys
import types

_saved = {}


def _stub(name, **attrs):
    _saved[name] = sys.modules.get(name)
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    sys.modules[name] = module
    return module


_logs = []
_shot = {"value": object()}
_found = {"templates": set()}


class _FakeLocator:
    @staticmethod
    def screenshot_bgr():
        return _shot["value"]

    @staticmethod
    def get_pos(template, screenshot=None):
        return object() if template in _found["templates"] else None


_stub("lib.utils.console",
      Console=types.SimpleNamespace(log=_logs.append))
_stub("lib.utils.image_locator", ImageLocator=_FakeLocator)
_stub("lib.utils.interface", GameUI=types.SimpleNamespace(
    connection_lost_template=lambda: "connection_lost.png",
    session_anchor_templates=lambda: ["battle.png", "map.png",
                                       "chat.png"]))

from lib.utils import session  # noqa: E402

for _name, _module in _saved.items():
    if _module is None:
        sys.modules.pop(_name, None)
    else:
        sys.modules[_name] = _module
sys.modules.pop("lib.utils.session", None)


def setup_function():
    _logs.clear()
    _shot["value"] = object()
    _found["templates"] = {"map.png"}
    session.reset_session_state()


def test_logged_in_ready_and_probe_throttled():
    calls = []

    def probe():
        calls.append(1)
        return True

    assert session.session_ready(now=100.0, probe=probe) is True
    # Between probes: clock compare only, no new probe.
    assert session.session_ready(now=101.0, probe=probe) is True
    assert len(calls) == 1
    assert session.session_paused() is False


def test_pause_on_first_miss_disconnected_after_sustained():
    assert session.session_ready(now=0.0, probe=lambda: True) is True
    # Logout: first all-missing probe already pauses actions.
    assert session.session_ready(now=3.0, probe=lambda: False) is False
    assert session.session_paused() is True
    assert session.session_ready(now=6.0, probe=lambda: False) is False
    assert not any("disconnected" in m for m in _logs)
    assert session.session_ready(now=9.0, probe=lambda: False) is False
    assert any("disconnected / logged out" in m for m in _logs)
    # While disconnected probing is throttled to 5s: a probe
    # that would succeed is not even called before the deadline.
    calls = []
    assert session.session_ready(
        now=11.0, probe=lambda: calls.append(1) or True) is False
    assert calls == []


def test_resume_on_login_with_one_refresh():
    for t in (0.0, 3.0, 6.0):
        assert session.session_ready(now=t, probe=lambda: False) is False
    assert session.consume_resume_refresh() is False
    assert session.session_ready(now=11.0, probe=lambda: True) is True
    assert session.session_paused() is False
    assert any("logged in again" in m for m in _logs)
    assert session.consume_resume_refresh() is True
    assert session.consume_resume_refresh() is False


def test_transient_miss_resumes_without_refresh():
    assert session.session_ready(now=0.0, probe=lambda: False) is False
    assert session.session_ready(now=3.0, probe=lambda: True) is True
    assert session.consume_resume_refresh() is False


def test_capture_outage_is_not_a_logout():
    # No frame at all (OBS down): never counts toward logout.
    for t in (0.0, 5.0, 10.0, 15.0):
        assert session.session_ready(now=t, probe=lambda: None) is False
    assert session.session_paused() is False
    assert not any("disconnected" in m for m in _logs)
    # Capture back with interface present: ready immediately.
    assert session.session_ready(now=20.0, probe=lambda: True) is True


def test_default_probe_anchors():
    # Any single anchor visible = in game.
    _found["templates"] = {"chat.png"}
    assert session.session_ready(now=0.0) is True
    # Working capture, no anchor = logged out.
    session.reset_session_state()
    _found["templates"] = set()
    assert session.session_ready(now=0.0) is False
    # No capture = unknown/OBS outage, not a logout.
    session.reset_session_state()
    _shot["value"] = None
    assert session.session_ready(now=0.0) is False
    assert session.session_paused() is False


def test_connection_lost_dialog_pauses_immediately():
    assert session.session_ready(now=0.0, probe=lambda: True) is True
    # Dialog sighting is a definitive disconnect: pause on the
    # first probe, no missing-threshold wait, log once.
    assert session.session_ready(
        now=3.0, probe=lambda: "connection_lost") is False
    assert session.session_paused() is True
    assert any("'Connection lost' dialog detected" in m
               and "not clicking Ok" in m for m in _logs)
    # Re-probe throttled to the disconnected interval.
    calls = []
    assert session.session_ready(
        now=5.0, probe=lambda: calls.append(1) or True) is False
    assert calls == []
    # Still showing at the deadline: stays paused, no repeat log.
    assert session.session_ready(
        now=8.0, probe=lambda: "connection_lost") is False
    assert sum("dialog detected" in m for m in _logs) == 1


def test_connection_lost_resume_and_dialog_gone_logged_out():
    assert session.session_ready(
        now=0.0, probe=lambda: "connection_lost") is False
    # User clicked Ok, now on the login screen (no anchors):
    # still disconnected, not a fresh suspect countdown.
    assert session.session_ready(now=5.0, probe=lambda: False) is False
    assert session.session_paused() is True
    assert any("dialog gone but" in m for m in _logs)
    # Logged back in: resume + one interface refresh.
    assert session.session_ready(now=10.0, probe=lambda: True) is True
    assert session.session_paused() is False
    assert session.consume_resume_refresh() is True
    assert session.consume_resume_refresh() is False


def test_default_probe_dialog_overrides_anchors():
    # The dialog overlays the frozen game screen: anchors still
    # match behind it, so the dialog must win.
    _found["templates"] = {"connection_lost.png", "map.png"}
    assert session.session_ready(now=0.0) is False
    assert session.session_paused() is True
    assert any("dialog detected" in m for m in _logs)
