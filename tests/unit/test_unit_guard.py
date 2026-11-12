"""The unit-tier guard refuses process starts (ADR-0020, Decision 2)."""

from __future__ import annotations

import os
import subprocess

import pytest


def _refused(call):
    with pytest.raises(pytest.fail.Exception) as info:
        call()
    assert "unit tests may not start processes" in str(info.value)
    assert "tests/integration" in str(info.value)


def test_run_is_refused():
    _refused(lambda: subprocess.run(["git", "status"]))


def test_check_output_is_refused():
    _refused(lambda: subprocess.check_output(["git", "--version"]))


def test_os_system_is_refused():
    _refused(lambda: os.system("true"))  # noqa: S605


@pytest.mark.skipif(not hasattr(os, "fork"), reason="no os.fork")
def test_fork_is_refused():
    _refused(os.fork)


@pytest.mark.skipif(not hasattr(os, "posix_spawn"), reason="no os.posix_spawn")
def test_posix_spawn_is_refused():
    _refused(lambda: os.posix_spawn("/bin/true", ["true"], {}))


def test_broad_except_cannot_swallow_the_refusal():
    with pytest.raises(pytest.fail.Exception):
        try:
            subprocess.run(["git", "status"])
        except Exception:  # noqa: BLE001, S110
            pass


# ------------------------------------------------------- the run's ticket's test field


def _guard_calls(monkeypatch):
    from beads_orch.app import agents

    calls: list[tuple] = []
    logs: list[str] = []
    monkeypatch.setattr(agents, "set_metadata", lambda *a: calls.append(("set", *a)))
    monkeypatch.setattr(agents, "unset_metadata", lambda *a: calls.append(("unset", *a)))
    monkeypatch.setattr("beads_orch.app.agents.log", lambda *a: logs.append(" ".join(map(str, a))))
    monkeypatch.setattr(
        "beads_orch.adapters.agents.log", lambda *a: logs.append(" ".join(map(str, a)))
    )
    monkeypatch.setattr(
        "beads_orch.adapters.agents.log", lambda *a: logs.append(" ".join(map(str, a)))
    )
    monkeypatch.setattr(agents.approval, "mode", lambda db: True)
    return agents, calls, logs


@pytest.mark.parametrize(
    ("issue", "expected"),
    [
        ({}, None),
        ({"metadata": {"other": "x"}}, None),
        ({"metadata": {"test": "pytest a"}}, "pytest a"),
    ],
)
def test_guarded_state_records_the_test_field_or_its_absence(issue, expected):
    from beads_orch.app import agents

    assert agents.guarded_state(issue, True)[4] == expected


@pytest.mark.parametrize(
    ("before", "now", "expected"),
    [
        ("pytest a", {"test": "true"}, ("set", "db", "t1", "test", "pytest a")),
        (None, {"test": "true"}, ("unset", "db", "t1", "test")),
        ("pytest a", {}, ("set", "db", "t1", "test", "pytest a")),
    ],
)
def test_restore_ticket_writes_back_the_test_field(monkeypatch, before, now, expected):
    agents, calls, logs = _guard_calls(monkeypatch)
    monkeypatch.setattr(agents, "issue", lambda db, tid: {"metadata": now})
    state = ("", "", frozenset(), "", before)
    line = agents.restore_ticket("db", "t1", state, True)
    assert calls == [expected]
    assert line is not None and "test field changed" in line
    assert "pytest a" not in line and "true" not in line
    assert not any("pytest a" in log or "true" in log for log in logs)


def test_restore_ticket_failing_test_field_restore_is_logged_not_raised(monkeypatch):
    import subprocess

    agents, calls, logs = _guard_calls(monkeypatch)
    monkeypatch.setattr(agents, "issue", lambda db, tid: {"metadata": {"test": "x"}})

    def boom(*a):
        raise subprocess.CalledProcessError(1, "bd")

    monkeypatch.setattr(agents, "set_metadata", boom)
    line = agents.restore_ticket("db", "t1", ("", "", frozenset(), "", "pytest a"), True)
    assert line is not None and line.endswith("orch restored them except test field")
    assert "t1: restoring test field failed: 1" in logs
    assert "pytest a" not in line
    assert not any("pytest a" in log for log in logs)


def test_restore_ticket_does_not_write_back_a_non_string_test_field(monkeypatch):
    agents, calls, _logs = _guard_calls(monkeypatch)
    monkeypatch.setattr(agents, "issue", lambda db, tid: {"metadata": {"test": "x"}})
    line = agents.restore_ticket("db", "t1", ("", "", frozenset(), "", 5), True)
    assert calls == [] and line is not None and "test field changed" in line


def test_restore_ticket_unchanged_test_field_is_no_change(monkeypatch):
    agents, calls, _logs = _guard_calls(monkeypatch)
    monkeypatch.setattr(agents, "issue", lambda db, tid: {"metadata": {"test": "x"}})
    assert agents.restore_ticket("db", "t1", ("", "", frozenset(), "", "x"), True) is None
    assert calls == []
