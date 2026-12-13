"""Loot must wait until all mobs are dead (battle clear)."""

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


class _Config:
    @staticmethod
    def getLoot():
        return True

    @staticmethod
    def getOTServer():
        return False


_stub("lib.config", LOOT_ALT_KEY="q", Config=_Config)
_stub("lib.utils.console", Console=types.SimpleNamespace(log=lambda *a: None))
_stub(
    "lib.utils.keyboard",
    Key=types.SimpleNamespace(alt="alt"),
    Keyboard=types.SimpleNamespace(
        hold=lambda *a: None, press=lambda *a: None, release=lambda *a: None
    ),
)
_stub(
    "lib.utils.mouse",
    Mouse=types.SimpleNamespace(
        is_locked=lambda: False,
        lock=lambda *a: None,
        get_pos=lambda: (0, 0),
        click_left=lambda *a, **k: None,
        set_pos=lambda *a, **k: None,
    ),
)

from lib.modules.loot import battle_clear  # noqa: E402

# Restore real modules so other test files import them normally.
for _name, _module in _saved.items():
    if _module is None:
        sys.modules.pop(_name, None)
    else:
        sys.modules[_name] = _module
sys.modules.pop("lib.modules.loot", None)


def test_battle_clear_only_when_no_mobs_remain():
    assert battle_clear(has_target=False, attacking=False) is True
    # Other mobs still in the battle list: no loot yet.
    assert battle_clear(has_target=True, attacking=False) is False
    # Still attacking (incl. auto-retarget to next mob): no loot yet.
    assert battle_clear(has_target=False, attacking=True) is False
    assert battle_clear(has_target=True, attacking=True) is False
