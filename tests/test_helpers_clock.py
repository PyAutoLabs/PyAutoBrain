"""`hold_clock` holds every loaded module, however the test loaded it."""

from __future__ import annotations

import datetime as _dt

import pytest

from _helpers import hold_clock, load_module

CONDUCTOR = "agents/conductors/cortex/_cortex.py"


@pytest.mark.parametrize("register", [True, False])
def test_the_clock_is_held_in_a_module_loaded_either_way(monkeypatch, register):
    module = load_module(f"_clock_under_test_{register}", CONDUCTOR, register=register)
    with monkeypatch.context() as patch:
        held = hold_clock(patch)
        assert module._now() == held                 # to the microsecond: no luck needed
    assert module._dt is _dt                         # and let go afterwards
