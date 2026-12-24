import os
import re

from lib.utils import log


def test_format_line():
    line = log.format_line("Action", "haste.py", "Casting haste")
    assert re.fullmatch(
        r"\[\d{2}:\d{2}:\d{2}\] \[Action\] \[haste\.py\] Casting haste",
        line,
    )


def test_classify():
    assert log.classify("Casting haste") == "Action"
    assert log.classify("Attack: True") == "Config"
    assert log.classify("Server: Tibia.com") == "Config"
    assert log.classify("Cannot find map") == "Warning"
    assert log.classify("Walk: select waypoints first") == "Warning"
    assert log.classify("Heal: setup failed, disabled") == "Error"
    assert log.classify("Resources: RSS 130 MB") == "Debug"
    assert log.classify("Slow tick: loot took 406ms") == "Debug"
    assert log.classify("PAUSED") == "Info"


def test_emit_persists(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(log, "_session_file", None)
    monkeypatch.setattr(log, "_session_path", None)
    line, level = log.emit("Casting haste", "Action", "haste.py")
    assert level == "Action"
    path = log.session_path()
    assert path is not None
    assert os.path.dirname(path) == str(tmp_path / "Kleber" / "logs")
    text = open(path, encoding="utf-8").read()
    assert line in text
    assert "Session started" in text


def test_origin():
    try:
        raise ValueError("boom")
    except ValueError as e:
        assert log.origin(e.__traceback__).startswith("test_log.py:")
