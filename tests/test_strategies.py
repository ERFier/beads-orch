from __future__ import annotations

import dataclasses

import pytest

from beads_orch import hooks
from beads_orch.strategies import Failure, Generic, Strategy


def test_generic_registered():
    assert isinstance(hooks.STRATEGIES["generic"], Generic)


def test_generic_command():
    g = Generic()
    cmd = ["agent", "-p", "{prompt}", "--x", "--p={prompt}"]
    want = ["agent", "-p", "hi", "--x", "--p=hi"]
    assert g.command(cmd, "hi", "S", False) == want
    assert g.command(cmd, "hi", "S", True) == want


def test_generic_env_and_classify():
    assert Generic().env() == {}
    msg = "You've hit your session limit · resets 4:20pm (Europe/Berlin)"
    assert Generic().classify(msg, "") is None


def test_registration_replaces(monkeypatch):
    monkeypatch.setattr(hooks, "STRATEGIES", dict(hooks.STRATEGIES))

    class Other(Strategy):
        pass

    assert hooks.strategy("generic")(Other) is Other
    assert isinstance(hooks.STRATEGIES["generic"], Other)


def test_failure_frozen():
    f = Failure("quota", "x")
    assert f.until is None
    with pytest.raises(dataclasses.FrozenInstanceError):
        f.cls = "y"
