"""Unit tests for state.py — merge, lock and atomic save (beads-orch-782.28)."""

from __future__ import annotations

import json
import os
import time

import pytest

from beads_orch import state as state_mod
from beads_orch.config import C
from beads_orch.state import load_state, save_state


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    return tmp_path


# ------------------------------------------------------------------ merge tests


def test_two_concurrent_saves_both_tickets_remain(st):
    """One load adds ticket A, another adds ticket B; sequential saves keep both."""
    s1 = load_state()
    s2 = load_state()
    s1["tickets"]["k1"] = {"v": 1}
    s2["tickets"]["k2"] = {"v": 2}
    save_state(s1)
    save_state(s2)
    result = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert result["tickets"]["k1"] == {"v": 1}
    assert result["tickets"]["k2"] == {"v": 2}


def test_removed_entry_is_removed(st):
    """An entry deleted from s since the base is absent after save."""
    (st / "state.json").write_text(
        json.dumps({"tickets": {"t1": {"v": 1}}, "notified": []}), encoding="utf-8"
    )
    s = load_state()
    del s["tickets"]["t1"]
    save_state(s)
    result = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert "t1" not in result["tickets"]


def test_notified_is_union(st):
    """notified on disk is the set union of both saved states."""
    s1 = load_state()
    s2 = load_state()
    s1["notified"].append("a")
    s2["notified"].append("b")
    save_state(s1)
    save_state(s2)
    result = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert set(result["notified"]) == {"a", "b"}


def test_same_entry_concurrent_change_later_wins_and_logged(st, capsys):
    """Two saves writing the same entry: the later save wins and the conflict is logged."""
    s1 = load_state()
    s2 = load_state()
    s1["tickets"]["t1"] = {"v": "first"}
    s2["tickets"]["t1"] = {"v": "second"}
    save_state(s1)
    save_state(s2)
    result = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert result["tickets"]["t1"] == {"v": "second"}
    assert "concurrent" in capsys.readouterr().out.lower()


# ------------------------------------------------------------------ lock tests


def test_stale_lock_is_stolen(st):
    """A state.lock with mtime > 30 s ago is removed and save_state succeeds."""
    lock = st / "state.lock"
    lock.write_text("stale", encoding="utf-8")
    old = time.time() - 60
    os.utime(lock, (old, old))
    s = load_state()
    s["tickets"]["t1"] = {"v": 1}
    save_state(s)
    result = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert result["tickets"]["t1"] == {"v": 1}
    assert not lock.exists()


# ------------------------------------------------------------------ atomic write test


def test_crash_between_tmp_and_replace_leaves_original_intact(st):
    """A leftover state.json.tmp does not corrupt state.json."""
    original = {"tickets": {"t_old": {"v": 0}}, "notified": []}
    (st / "state.json").write_text(json.dumps(original), encoding="utf-8")
    # Simulate a .tmp left behind by a crashed previous save.
    (st / "state.json.tmp").write_text('{"crashed": true}', encoding="utf-8")
    # load_state must read state.json, ignoring the stale .tmp.
    s = load_state()
    assert "t_old" in s["tickets"]
    assert "crashed" not in s
    # state.json itself is intact and parseable.
    on_disk = json.loads((st / "state.json").read_text(encoding="utf-8"))
    assert "t_old" in on_disk["tickets"]


# ------------------------------------------------------------------ registry growth test


def test_no_global_registry_growth(st):
    """_State carries its own base; no module-level registry accumulates over many cycles."""
    assert not hasattr(state_mod, "_BASE")
    for i in range(5):
        s = load_state()
        s["tickets"][f"t{i}"] = {"v": i}
        save_state(s)
    # Still no global registry after repeated cycles.
    assert not hasattr(state_mod, "_BASE")


def test_state_instance_carries_independent_base(st):
    """Each load_state call produces a _State with its own ._base; they are independent."""
    s1 = load_state()
    s2 = load_state()
    assert hasattr(s1, "_base")
    assert hasattr(s2, "_base")
    assert s1._base is not s2._base
    # Mutating s1 does not affect s2's base.
    s1["tickets"]["x"] = {"v": 1}
    assert "x" not in s2._base.get("tickets", {})


def test_stale_lock_steal_is_atomic(st, monkeypatch):
    """os.rename is used for the steal so only one concurrent caller can win."""
    lock = st / "state.lock"
    lock.write_text("stale", encoding="utf-8")
    old = time.time() - 60
    os.utime(lock, (old, old))

    rename_calls = []
    real_rename = os.rename

    def tracking_rename(src, dst):
        rename_calls.append((src, dst))
        return real_rename(src, dst)

    monkeypatch.setattr(os, "rename", tracking_rename)

    s = load_state()
    save_state(s)
    # rename was used for the steal (src is the lock path).
    assert any(str(lock) == str(src) for src, _ in rename_calls)
