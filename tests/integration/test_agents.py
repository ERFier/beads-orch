"""Prompt rendering: $ORCH is the orch-agent wrapper name, nothing of orch's Python (ADR-0007)."""

from __future__ import annotations

import pytest

from beads_orch.adapters import agents as adapters_agents
from beads_orch.app import agents

pytestmark = pytest.mark.component("runner")

# --- result_path and $RESULT_PATH (ADR-0017) -------------------------------------------------


# --- worktree_changed (REQ-73) -------------------------------------------------------------


def test_worktree_changed_untracked_and_clean(tmp_path):
    repo = _repo(tmp_path / "repo")
    assert adapters_agents.worktree_changed(repo) is False
    (repo / "f.txt").write_text("x")
    assert adapters_agents.worktree_changed(repo) is True


def test_worktree_changed_subdir_and_plain_dir_are_not_changed(tmp_path):
    repo = _repo(tmp_path / "repo")
    (repo / "sub").mkdir()
    (repo / "sub" / "f.txt").write_text("x")
    assert adapters_agents.worktree_changed(repo / "sub") is False
    plain = tmp_path / "plain"
    plain.mkdir()
    assert adapters_agents.worktree_changed(plain) is False


def _repo(path):
    import subprocess

    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


# --- pool admission of agent runs (ADR-0046 D6, REQ-265) ---


def _tool_script(tmp_path, name):
    """A tool wrapper: appends start, waits for a `go-<name>` marker, appends end."""
    events = tmp_path / "events"
    script = tmp_path / f"tool-{name}.sh"
    script.write_text(
        f'echo "start {name}" >> {events}\n'
        f"while [ ! -e {tmp_path}/go-{name} ]; do sleep 0.05; done\n"
        f'echo "end {name}" >> {events}\n'
    )
    return script, events


def _agent_env(tmp_path, monkeypatch, tool):
    from beads_orch.app import pool

    monkeypatch.setattr(agents.C, "tools", {"t": tool}, raising=False)
    monkeypatch.setattr(agents.C, "logs", tmp_path / "logs", raising=False)
    monkeypatch.setattr(agents.C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(agents.C, "general", {"timeout_s": 60}, raising=False)
    monkeypatch.setattr(agents.C, "path", tmp_path / "orch.toml", raising=False)
    monkeypatch.setattr(agents.C, "roles", {}, raising=False)
    monkeypatch.setattr(agents, "bd_env", lambda db: {})
    (tmp_path / "data" / "bin").mkdir(parents=True)
    monkeypatch.setattr(pool.journal, "path", lambda: tmp_path / "journal.jsonl")
    monkeypatch.setattr(pool.util, "log", lambda *a, **k: None)
    return pool


def _run_once(tmp_path, name, script):
    cwd = tmp_path / f"cwd-{name}"
    cwd.mkdir()
    return agents._run_once("r", f"r-{name}", "t", str(cwd), ["bash", str(script)], {}, None,
                            False, "", "starting")  # fmt: skip


def _wait_for(path, timeout=30):
    import time

    deadline = time.monotonic() + timeout
    while not path.exists():
        assert time.monotonic() < deadline, f"{path} not written"
        time.sleep(0.02)


def test_req265_agent_run_outside_orch_run_starts_at_once(tmp_path, monkeypatch):
    pool = _agent_env(tmp_path, monkeypatch, {"cmd": ["x"], "max_parallel": 1})
    pool.uninstall()
    (tmp_path / "go-a").write_text("")
    script, events = _tool_script(tmp_path, "a")
    _run_once(tmp_path, "a", script)
    assert events.read_text().split("\n")[:-1] == ["start a", "end a"]


def test_req265_tool_limit_second_run_starts_after_first_ended(tmp_path, monkeypatch):
    import threading

    from beads_orch.platform import schedule

    pool = _agent_env(tmp_path, monkeypatch, {"cmd": ["x"], "max_parallel": 1})
    pool.install(pool.Admission(limits=lambda: schedule.Active(max_parallel=2, max_gates=2)))
    try:
        (a, events), (b, _) = _tool_script(tmp_path, "a"), _tool_script(tmp_path, "b")
        threads = [
            threading.Thread(target=_run_once, args=(tmp_path, "a", a)),
            threading.Thread(target=_run_once, args=(tmp_path, "b", b)),
        ]
        threads[0].start()
        _wait_for(events)
        threads[1].start()
        # b is waiting in the pool: let it queue, then release a only.
        deadline_adm = pool._admission
        with deadline_adm.condition:
            while not deadline_adm._waiting:
                deadline_adm.condition.wait(0.05)
        assert events.read_text().split("\n")[:-1] == ["start a"]
        (tmp_path / "go-a").write_text("")
        (tmp_path / "go-b").write_text("")
        for t in threads:
            t.join(30)
        assert events.read_text().split("\n")[:-1] == ["start a", "end a", "start b", "end b"]
    finally:
        pool.uninstall()


def _run_tool(tmp_path, name, tool, argv):
    cwd = tmp_path / f"cwd-{name}"
    cwd.mkdir()
    return agents._run_once("r", f"r-{name}", tool, str(cwd), argv, {}, None, False, "", "starting")


def test_req265_tool_limit_applies_per_tool(tmp_path, monkeypatch):
    import threading
    import time

    from beads_orch.platform import schedule

    cfg = {"cmd": ["x"], "max_parallel": 1}
    pool = _agent_env(tmp_path, monkeypatch, cfg)
    monkeypatch.setattr(agents.C, "tools", {"t": cfg, "u": dict(cfg)}, raising=False)
    adm = pool.Admission(limits=lambda: schedule.Active(max_parallel=4, max_gates=1))
    pool.install(adm)
    (a, events), (b, _) = _tool_script(tmp_path, "a"), _tool_script(tmp_path, "b")
    threads = [
        threading.Thread(target=_run_tool, args=(tmp_path, "a", "t", ["bash", str(a)])),
        threading.Thread(target=_run_tool, args=(tmp_path, "b", "u", ["bash", str(b)])),
    ]
    try:
        for t in threads:
            t.start()
        deadline = time.monotonic() + 30
        while not events.exists() or len(events.read_text().split("\n")[:-1]) < 2:
            assert time.monotonic() < deadline
            time.sleep(0.02)
        assert sorted(events.read_text().split("\n")[:-1]) == ["start a", "start b"]
        assert not adm._waiting
    finally:
        (tmp_path / "go-a").write_text("")
        (tmp_path / "go-b").write_text("")
        for t in threads:
            t.join(30)
        pool.uninstall()


def _failing_run(kind, tmp_path, monkeypatch):
    if kind == "exit":
        _run_tool(tmp_path, "bad", "t", ["bash", "-c", "exit 3"])
    elif kind == "timeout":
        monkeypatch.setattr(agents.C, "general", {"timeout_s": 1}, raising=False)
        _run_tool(tmp_path, "bad", "t", ["bash", "-c", "sleep 60"])
        monkeypatch.setattr(agents.C, "general", {"timeout_s": 60}, raising=False)
    else:
        _run_tool(tmp_path, "bad", "t", [str(tmp_path / "no-such-tool")])


@pytest.mark.parametrize("kind", ["exit", "timeout", "missing-binary"])
def test_req265_failed_agent_run_releases_its_tool_slot(tmp_path, monkeypatch, kind):
    import threading

    from beads_orch.platform import schedule

    pool = _agent_env(tmp_path, monkeypatch, {"cmd": ["x"], "max_parallel": 1})
    adm = pool.Admission(limits=lambda: schedule.Active(max_parallel=2, max_gates=1))
    pool.install(adm)
    try:
        _failing_run(kind, tmp_path, monkeypatch)
        assert not adm._running and not adm._waiting
        script, events = _tool_script(tmp_path, "n")
        (tmp_path / "go-n").write_text("")
        t = threading.Thread(target=_run_tool, args=(tmp_path, "n", "t", ["bash", str(script)]))
        t.start()
        t.join(30)
        assert not t.is_alive()
        assert events.read_text().split("\n")[:-1] == ["start n", "end n"]
    finally:
        pool.uninstall()
