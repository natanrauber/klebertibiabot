"""Per-kill loot: a kill arms pending loot that runs immediately,
even while other mobs remain / client auto-retargeted."""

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

from lib.modules import loot as loot_mod  # noqa: E402
from lib.modules.loot import (  # noqa: E402
    kill_loot_pending,
    loot_due,
    note_attack_state,
    note_kill,
    signature_kill,
)

# Restore real modules so other test files import them normally.
for _name, _module in _saved.items():
    if _module is None:
        sys.modules.pop(_name, None)
    else:
        sys.modules[_name] = _module
sys.modules.pop("lib.modules.loot", None)


def setup_function():
    loot_mod._kill_loot_pending = False
    loot_mod._kill_pending_since = None
    loot_mod._was_attacking = False
    loot_mod._last_loot_at = None
    loot_mod._last_attacking_at = None
    loot_mod._hasLoot = False


def test_kill_arms_pending_while_still_attacking():
    note_attack_state(True)
    assert note_kill("row 0 HP bar jumped 10->140px") is True
    assert kill_loot_pending() is True
    # Corpse delay: not due in the same tick, due after it.
    since = loot_mod._kill_pending_since
    assert loot_due(now=since + 0.1) is False
    assert loot_due(now=since + loot_mod.LOOT_KILL_DELAY_SECONDS + 0.01) is True


def test_kill_arms_when_attack_recently_active():
    # Attack timing cleared by retarget/loot, signal arrives before
    # note_attack_state runs again: recent attack still arms loot.
    note_attack_state(True, now=100.0)
    loot_mod._was_attacking = False
    assert loot_mod.recently_attacking(now=104.0) is True
    assert note_kill("battle rows 3->2", now=104.0) is True
    assert kill_loot_pending() is True


def test_signature_kill_row_count_drop():
    assert signature_kill([10, 140, 140], [140, 140]) is not None


def test_signature_kill_similar_first_row_but_total_jumps():
    # Next mob similar HP in row 0, another entered: count same,
    # total bar length jumps -- the case that used to be missed.
    assert signature_kill([20, 30], [45, 140]) is not None


def test_signature_kill_any_row_jump():
    assert signature_kill([140, 10], [135, 140]) is not None


def test_signature_kill_damage_only_is_not_a_kill():
    assert signature_kill([140, 140], [100, 140]) is None
    assert signature_kill([140], [138]) is None
    assert signature_kill(None, [140]) is None
    assert signature_kill([140], []) is None


def test_signature_kill_similar_hp_replacement():
    # Replacement within 24px of the dead mob: missed at the old
    # 25px threshold, caught at 8px.
    assert signature_kill([60, 140], [72, 138]) is not None
    assert signature_kill([60], [68]) is not None


def test_signature_kill_jitter_is_not_a_kill():
    assert signature_kill([60, 140], [62, 141]) is None
    assert signature_kill([60], [67]) is None
