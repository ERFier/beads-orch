from __future__ import annotations

import os
import subprocess
import types

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.adapters.gate import gate_script
from beads_orch.app import gate as gates
from beads_orch.services import gate as gate_policy
from tests.unit.test_gate import _gate_env, _git, _issue


def test_setup_with_comment_and_env(tmp_path):
    code, status = run(tmp_path, "export A=1 # comment", 'false || true; test "$A" = 1')
    assert code == 0
    assert status == ""


def test_failed_setup_skips_command(tmp_path):
    code, status = run(tmp_path, "false", "touch marker")
    assert code == 1
    assert status == "setup"
    assert not (tmp_path / "marker").exists()


def test_setup_function_status(tmp_path):
    code, status = run(tmp_path, "exit_with() { return 3; }; exit_with", "true")
    assert code == 3
    assert status == "setup"


@pytest.mark.parametrize("command", ["|| true", "&& true", "}"])
def test_hostile_command_fails(tmp_path, command):
    code, _ = run(tmp_path, "true", command)
    assert code != 0


def test_trailing_backslash_setup(tmp_path):
    code, _ = run(tmp_path, "true \\", "touch marker")
    assert code != 0
    assert not (tmp_path / "marker").exists()


# --- run_gate / status file ---

import tempfile  # noqa: E402

from beads_orch.app import gitops  # noqa: E402
from beads_orch.platform import util  # noqa: E402


def test_run_gate_setup_composes_and_passes(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "export A=1")
    seen = []
    real = util.sh

    def spy(argv, **kw):
        seen.append(argv)
        return real(argv, **kw)

    monkeypatch.setattr(util, "sh", spy)
    cmd = 'test "$A" = 1'
    assert gates.run_gate("r", _issue(cmd), tmp_path) == (True, "", "code")
    assert seen[0][-1] == gate_script("export A=1", cmd)


def test_run_gate_setup_failure_is_env_and_file_removed(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "false")
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    ok, why, kind = gates.run_gate("r", _issue("true"), tmp_path)
    assert (ok, kind) == (False, "env")
    assert why.startswith("gate setup failed (exit 1)")
    assert list(tmp_path.iterdir()) == []  # status file and its run dir gone (ADR-0042)


def test_run_gate_command_failure_after_setup_is_code(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "true")
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    ok, why, kind = gates.run_gate("r", _issue("false"), tmp_path)
    assert (ok, kind) == (False, "code")
    assert why.startswith("Acceptance gate failed")
    assert list(tmp_path.iterdir()) == []  # status file and its run dir gone (ADR-0042)


# --- gate shell ---

import shutil  # noqa: E402


def test_run_gate_uses_configured_gate_shell(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "export A=1")
    bash = shutil.which("bash")
    monkeypatch.setattr(gitops.C, "gate_shell", [bash, "-lc"], raising=False)
    seen = []
    real = util.sh

    def spy(argv, **kw):
        seen.append(argv)
        return real(argv, **kw)

    monkeypatch.setattr(util, "sh", spy)
    assert gates.run_gate("r", _issue('test "$A" = 1'), tmp_path) == (True, "", "code")
    assert seen == [[bash, "-lc", gate_script("export A=1", 'test "$A" = 1')]]


# ---- gate reuse (ADR-0013 Decisions 2 and 6)

from beads_orch.platform.config import C  # noqa: E402


@pytest.fixture
def repo(tmp_path):
    p = tmp_path / "wt"
    p.mkdir()
    _git(p, "init", "-q")
    (p / "a.txt").write_text("a\n")
    _git(p, "add", "a.txt")
    _git(p, "commit", "-qm", "init")
    return p


@pytest.fixture
def cfg(monkeypatch):
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    return C.repos["db"]


def test_gate_tree_matches_write_tree_and_keeps_index(repo):
    (repo / "new.txt").write_text("n\n")
    (repo / "a.txt").write_text("changed\n")
    before = _git(repo, "diff", "--cached", "--name-only")
    tree = gate_adapter.gate_tree(str(repo))
    assert _git(repo, "diff", "--cached", "--name-only") == before == ""
    _git(repo, "add", "-A")
    assert tree == _git(repo, "write-tree")


def test_gate_tree_none_outside_git(tmp_path):
    d = tmp_path / "plain"
    d.mkdir()
    assert gate_adapter.gate_tree(str(d)) is None


def test_gate_tree_none_when_add_fails(repo, monkeypatch):
    real = gate_adapter.sh

    def fake(cmd, **kw):
        if cmd[:2] == ["git", "add"]:
            return subprocess.CompletedProcess(cmd, 1, "", "boom")
        return real(cmd, **kw)

    monkeypatch.setattr(gate_adapter, "sh", fake)
    assert gate_adapter.gate_tree(str(repo)) is None


def test_gate_tree_none_when_write_tree_fails(repo, monkeypatch):
    real = gate_adapter.sh

    def fake(cmd, **kw):
        if cmd[:2] == ["git", "write-tree"]:
            return subprocess.CompletedProcess(cmd, 1, "", "boom")
        return real(cmd, **kw)

    monkeypatch.setattr(gate_adapter, "sh", fake)
    assert gate_adapter.gate_tree(str(repo)) is None


def test_green_run_writes_record_then_skips(repo, cfg, monkeypatch):
    calls = _gate_calls(monkeypatch)
    st: dict = {}
    assert gates.run_gate("db", _issue(), str(repo), st=st) == (True, "", "code")
    assert len(calls) == 1
    rec = st["gate_ok"]
    assert rec["commit"] == "" and rec["rerun"] is False and rec["command"] == "true"
    gates.note_gate_commit(st, str(repo))
    head = _git(repo, "rev-parse", "HEAD")
    assert rec["commit"] == head
    gates.note_gate_commit(st, str(repo))  # a filled record is not rewritten
    assert rec["commit"] == head
    assert gates.run_gate("db", _issue(), str(repo), st=st) == (True, "", "code")
    assert len(calls) == 1


def test_skip_logs_commit(repo, cfg, monkeypatch):
    logged = []
    monkeypatch.setattr(gates, "log", logged.append)
    st = {}
    gates.run_gate("db", _issue(), str(repo), st=st)
    st["gate_ok"]["commit"] = "abc123"
    gates.run_gate("db", _issue(), str(repo), st=st)
    assert [m for m in logged if "skipped" in m] == [
        "t-1: gate skipped, passed on abc123 with the same tree and command"
    ]


def test_without_st_neither_skips_nor_records(repo, cfg, monkeypatch):
    calls = _gate_calls(monkeypatch)
    gates.run_gate("db", _issue(), str(repo))
    gates.run_gate("db", _issue(), str(repo))
    assert len(calls) == 2


@pytest.mark.parametrize(
    "bad",
    [None, "x", {"tree": "t"}, {"fingerprint": "f"}, {"tree": 7, "fingerprint": 7}],
)
def test_unusable_record_runs_gate(repo, cfg, monkeypatch, bad):
    calls = _gate_calls(monkeypatch)
    st = {} if bad is None else {"gate_ok": bad}
    assert gates.run_gate("db", _issue(), str(repo), st=st)[0] is True
    assert len(calls) == 1
    assert st["gate_ok"]["tree"]


def test_switch_off_runs_but_records(repo, cfg, monkeypatch):
    cfg["reuse_gate_results"] = False
    calls = _gate_calls(monkeypatch)
    st: dict = {}
    gates.run_gate("db", _issue(), str(repo), st=st)
    gates.run_gate("db", _issue(), str(repo), st=st)
    assert len(calls) == 2 and st["gate_ok"]["tree"]


def test_tree_failure_runs_gate_without_record(repo, cfg, monkeypatch):
    monkeypatch.setattr(gate_adapter, "gate_tree", lambda path: None)
    calls = _gate_calls(monkeypatch)
    st: dict = {}
    assert gates.run_gate("db", _issue(), str(repo), st=st)[0] is True
    assert len(calls) == 1 and "gate_ok" not in st


def test_failed_run_keeps_older_record(repo, cfg):
    st: dict = {}
    gates.run_gate("db", _issue(), str(repo), st=st)
    before = dict(st["gate_ok"])
    (repo / "b.txt").write_text("b\n")
    assert gates.run_gate("db", _issue("false"), str(repo), st=st)[0] is False
    assert st["gate_ok"] == before


def test_gate_artefact_at_attempt_writes_no_record(repo, cfg):
    st: dict = {}
    assert gates.run_gate("db", _issue("touch artefact.txt"), str(repo), st=st)[0] is True
    assert "gate_ok" not in st


def test_merge_requires_tree_equal_head_tree(repo, cfg, monkeypatch):
    calls = _gate_calls(monkeypatch)
    st: dict = {}
    (repo / "dirty.txt").write_text("d\n")  # tree differs from HEAD^{tree}
    assert gates.run_gate("db", _issue(), str(repo), merge=True, st=st)[0] is True
    assert "gate_ok" not in st
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "c")
    assert gates.run_gate("db", _issue(), str(repo), merge=True, st=st)[0] is True
    assert st["gate_ok"]["commit"] == _git(repo, "rev-parse", "HEAD")
    assert gates.run_gate("db", _issue(), str(repo), merge=True, st=st)[0] is True
    assert len(calls) == 2


def test_head_empty_without_repo(tmp_path):
    d = tmp_path / "plain"
    d.mkdir()
    st = {"gate_ok": {"commit": ""}}
    gates.note_gate_commit(st, str(d))
    assert st["gate_ok"]["commit"] == ""
    gates.note_gate_commit({"gate_ok": "x"}, str(d))  # malformed: no exception


# --- rerun (ADR-0013 Decision 3) ---


def test_timeout_real_process_keeps_output(monkeypatch):
    import time

    monkeypatch.setattr(gitops.C, "repos", {"r": {}}, raising=False)
    monkeypatch.setattr(gitops.C, "general", {"timeout_s": 3}, raising=False)
    monkeypatch.setattr(gitops.C, "gate_shell", ["bash", "-c"], raising=False)
    t0 = time.monotonic()
    ok, why, kind = gate_adapter.execute("r", "echo MARK; sleep 60", ".")[:3]
    assert time.monotonic() - t0 < 30
    assert (ok, kind) == (False, "code") and "MARK" in why and "after 3 s" in why


# --- flaky recording (ADR-0013 Decision 4, REQ-51) ---


def run(tmp_path, setup, command):
    status = tmp_path / "status"
    status.write_text("")
    env = {**os.environ, "ORCH_GATE_STATUS": str(status)}
    r = subprocess.run(
        ["bash", "-lc", gate_script(setup, command)], cwd=tmp_path, env=env, capture_output=True
    )
    return r.returncode, status.read_text()


def _gate_calls(monkeypatch):
    """Spy on gate-shell runs only."""
    calls = []
    real = util.sh

    def spy(cmd, **kw):
        if cmd[0] == "bash":
            calls.append(cmd)
        return real(cmd, **kw)

    monkeypatch.setattr(util, "sh", spy)
    return calls


# --- gate log lines and journal lines (ADR-0022 Decision 5) ---

from beads_orch.platform import journal  # noqa: E402

pytestmark = pytest.mark.component("gate")


@pytest.fixture
def jr(cfg, monkeypatch, tmp_path):
    """Scripted `_gate_once` replies, a patched monotonic clock, a temporary journal."""
    monkeypatch.setattr(gitops.C, "data", tmp_path / "data", raising=False)
    logged: list[str] = []
    monkeypatch.setattr(gates, "log", logged.append)
    monkeypatch.setattr(gate_adapter, "log", logged.append)

    class Rig:
        lines = logged
        replies: list = []
        ticks: list = []
        commands: list = []

        def script(self, replies, seconds=(0, 0)):
            ticks = []
            for n in seconds:
                ticks += [1000.0, 1000.0 + n]
            self.replies, self.ticks = list(replies), ticks
            clock = types.SimpleNamespace(monotonic=lambda: self.ticks.pop(0))
            monkeypatch.setattr(gate_adapter, "time", clock)  # only the adapter sees the fake clock

            def once(db, path, setup, command, timeout, *, env=None, check="", **kw):
                self.commands.append(command)
                reply = self.replies.pop(0)
                return reply if len(reply) == 4 else (*reply, False)

            monkeypatch.setattr(gate_adapter, "stage_run", once)

        def journal(self):
            return [r for r in journal.read() if r["type"] == "gate"]

    return Rig()


@pytest.mark.parametrize(
    ("reply", "outcome", "text"),
    [
        ((0, "", False), "passed", "passed in 4 s"),
        ((1, "", False), "failed", "failed in 4 s"),
        ((None, "", False), "timeout", "timed out in 4 s"),
        ((1, "", True), "env", "failed (env) in 4 s"),
    ],
)
def test_attempt_gate_logs_and_journals(jr, reply, outcome, text):
    jr.script([reply], seconds=(4,))
    gates.run_gate("db", _issue(), "/x")
    assert jr.lines[0] == "t-1: attempt gate started (gate command from field)"
    assert jr.lines[1] == f"t-1: attempt gate {text}"
    (line,) = jr.journal()
    assert (line["stage"], line["outcome"], line["flaky"]) == ("attempt", outcome, False)
    assert line["duration_s"] == 4.0 and line["rerun_of"] is None and line["ticket"] == "t-1"
    assert line["scope"] == "attempt"


def test_merge_gate_stage(jr):
    jr.script([(0, "", False)], seconds=(312,))
    gates.run_gate("db", _issue(), "/x", merge=True)
    assert jr.lines == [
        "t-1: merge gate started",
        "t-1: gate report: no JUnit files",
        "t-1: merge gate passed in 312 s",
    ]
    (line,) = jr.journal()
    assert line["stage"] == "merge" and line["scope"] == "full"


def test_discarded_merge_gate_is_journaled(jr):
    journal.append_gate_discarded(
        ticket="t-1",
        repo="db",
        target="develop",
        commit="0356d05711aa1234",
        reason="target moved: develop changed",
    )
    (event,) = [r for r in journal.read() if r["type"] == "gate_discarded"]
    assert event["ticket"] == "t-1"
    assert event["target"] == "develop"
    assert event["commit"] == "0356d05711aa1234"
    assert event["reason"] == "target moved: develop changed"


def test_rerun_is_logged_and_journaled(jr, cfg):
    cfg["gate_rerun"] = "RERUN"
    jr.script([(1, "FAILED tests/a.py::t\n", False), (0, "", False)], seconds=(2, 3))
    assert gates.run_gate("db", _issue(), "/x")[0] is True
    assert "t-1: attempt gate failed in 2 s, rerun started" in jr.lines
    assert "t-1: attempt gate rerun passed in 3 s" in jr.lines
    first, second = jr.journal()
    assert (first["stage"], first["flaky"]) == ("attempt", False)
    assert (second["stage"], second["rerun_of"], second["command"]) == ("rerun", "attempt", "RERUN")
    assert second["flaky"] is True


def test_rerun_failing_is_not_flaky(jr, cfg):
    cfg["gate_rerun"] = "RERUN"
    jr.script([(1, "", False), (1, "", False)], seconds=(1, 1))
    assert gates.run_gate("db", _issue(), "/x")[0] is False
    assert "t-1: attempt gate rerun failed in 1 s" in jr.lines
    assert [r["flaky"] for r in jr.journal()] == [False, False]


def test_reused_gate_line(repo, cfg, jr):
    st: dict = {}
    jr.script([(0, "", False)], seconds=(1,))
    gates.run_gate("db", _issue(), str(repo), st=st)
    st["gate_ok"]["commit"] = "abc123"
    jr.lines.clear()
    gates.run_gate("db", _issue(), str(repo), st=st)
    assert jr.lines == ["t-1: gate skipped, passed on abc123 with the same tree and command"]
    first, reused = jr.journal()
    assert first["outcome"] == "passed"
    assert reused["outcome"] == "reused" and reused["duration_s"] is None
    assert reused["start"] == reused["end"] and reused["flaky"] is False
    assert reused["stage"] == "attempt"


def test_no_command_logs_and_journals_nothing(jr):
    assert gates.run_gate("db", {"id": "t-1", "description": ""}, "/x") == (True, "", "code")
    assert jr.lines == [] and not journal.path().exists()


def test_journal_off_keeps_console_lines(jr, cfg):
    gitops.C.general["journal"] = False
    jr.script([(0, "", False)], seconds=(2,))
    gates.run_gate("db", _issue(), "/x")
    assert jr.lines == [
        "t-1: attempt gate started (gate command from field)",
        "t-1: attempt gate passed in 2 s",
    ]
    assert not journal.path().exists()


def test_failing_report_does_not_change_the_result(jr, cfg):
    cfg["gate_rerun"] = "RERUN"
    replies = [(1, "FAILED tests/a.py::t\n", False), (0, "", False)]

    def boom(run):
        raise RuntimeError("nope")

    jr.script(list(replies), seconds=(1, 1))
    plain = gate_adapter.execute("db", "CMD", "/x")
    jr.script(list(replies), seconds=(1, 1))
    assert gate_adapter.execute("db", "CMD", "/x", boom) == plain
    assert "gate: report failed: RuntimeError" in jr.lines


def test_journal_write_failure_is_contained(jr, monkeypatch):
    def boom(**kw):
        raise RuntimeError("x")

    monkeypatch.setattr(journal, "append_gate", boom)
    jr.script([(0, "", False)], seconds=(1,))
    assert gates.run_gate("db", _issue(), "/x") == (True, "", "code")
    assert "journal: gate line failed: RuntimeError" in jr.lines


# --- probe_gate (ADR-0023 D5) ---


def test_probe_gate_without_setup(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "")
    assert gate_adapter.probe_gate("r", str(tmp_path), "true", 30) == (0, False)
    assert gate_adapter.probe_gate("r", str(tmp_path), "false", 30) == (1, False)


def test_probe_gate_failed_setup(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "fail3() { return 3; }; fail3")
    assert gate_adapter.probe_gate("r", str(tmp_path), "true", 30) == (3, True)


def test_probe_gate_returns_no_output(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "echo SECRET-MARK")
    result = gate_adapter.probe_gate("r", str(tmp_path), "echo SECRET-MARK", 30)
    assert result == (0, False)
    assert "SECRET-MARK" not in repr(result)


def test_probe_gate_timeout(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "")
    assert gate_adapter.probe_gate("r", str(tmp_path), "sleep 5", 1) == (None, False)


# --- pool admission of gates (ADR-0046 D3, REQ-265) ---


def _gate_script(tmp_path, name):
    events = tmp_path / "events"
    return (
        f'echo "start {name}" >> {events}; '
        f"while [ ! -e {tmp_path}/go-{name} ]; do sleep 0.05; done; "
        f'echo "end {name}" >> {events}'
    )


def test_req265_gate_outside_orch_run_starts_without_waiting(monkeypatch, tmp_path):
    from beads_orch.app import pool

    _gate_env(monkeypatch, "")
    pool.uninstall()
    (tmp_path / "go-a").write_text("")
    rc, *_ = gate_adapter.stage_run(
        "r", str(tmp_path), "", _gate_script(tmp_path, "a"), 60, stage="attempt", ticket="r-1"
    )
    assert rc == 0
    assert (tmp_path / "events").read_text().split("\n")[:-1] == ["start a", "end a"]


def test_req265_second_gate_waits_for_the_first(monkeypatch, tmp_path):
    import threading
    import time

    from beads_orch.app import pool
    from beads_orch.platform import schedule

    _gate_env(monkeypatch, "")
    monkeypatch.setattr(pool.journal, "path", lambda: tmp_path / "journal.jsonl")
    monkeypatch.setattr(pool.util, "log", lambda *a, **k: None)
    adm = pool.Admission(limits=lambda: schedule.Active(max_parallel=2, max_gates=1))
    pool.install(adm)
    events = tmp_path / "events"

    def gate(name, stage):
        gate_adapter.stage_run(
            "r", str(tmp_path), "", _gate_script(tmp_path, name), 60, stage=stage, ticket=name
        )

    threads = [
        threading.Thread(target=gate, args=("a", "attempt")),
        threading.Thread(target=gate, args=("b", "merge")),
    ]
    try:
        threads[0].start()
        deadline = time.monotonic() + 30
        while not events.exists():
            assert time.monotonic() < deadline
            time.sleep(0.02)
        threads[1].start()
        with adm.condition:
            while not adm._waiting:
                adm.condition.wait(0.05)
        assert events.read_text().split("\n")[:-1] == ["start a"]
        (tmp_path / "go-a").write_text("")
        (tmp_path / "go-b").write_text("")
        for t in threads:
            t.join(30)
        assert events.read_text().split("\n")[:-1] == ["start a", "end a", "start b", "end b"]
    finally:
        (tmp_path / "go-a").write_text("")
        (tmp_path / "go-b").write_text("")
        pool.uninstall()
        for t in threads:
            if t.is_alive():
                t.join(30)


def test_req267_waiting_gate_duration_excludes_the_wait(monkeypatch, tmp_path):
    import threading
    import time

    from beads_orch.app import pool
    from beads_orch.platform import schedule

    _gate_env(monkeypatch, "")
    monkeypatch.setattr(pool.journal, "path", lambda: tmp_path / "journal.jsonl")
    monkeypatch.setattr(pool.util, "log", lambda *a, **k: None)
    adm = pool.Admission(limits=lambda: schedule.Active(max_parallel=2, max_gates=1))
    pool.install(adm)
    events = tmp_path / "events"
    runs = []

    def gate(name):
        gate_adapter.execute("r", _gate_script(tmp_path, name), str(tmp_path), runs.append)

    threads = [threading.Thread(target=gate, args=(n,)) for n in "ab"]
    try:
        threads[0].start()
        deadline = time.monotonic() + 30
        while not events.exists():
            assert time.monotonic() < deadline
            time.sleep(0.02)
        threads[1].start()
        with adm.condition:
            while not adm._waiting:
                adm.condition.wait(0.05)
        released = journal.now()  # before the first gate ends, so before the second starts
        (tmp_path / "go-a").write_text("")
        (tmp_path / "go-b").write_text("")
        for t in threads:
            t.join(30)
    finally:
        (tmp_path / "go-a").write_text("")
        (tmp_path / "go-b").write_text("")
        pool.uninstall()
        for t in threads:
            if t.is_alive():
                t.join(30)
    second = [r for r in runs if "go-b" in r.command]
    assert len(second) == 1
    assert second[0].start >= released


# --- pool admission edge cases (ADR-0046 D3, D6; REQ-265, REQ-267) ---


def _install_pool(monkeypatch, tmp_path, max_gates=1):
    from beads_orch.app import pool
    from beads_orch.platform import schedule

    _gate_env(monkeypatch, "")
    monkeypatch.setattr(pool.journal, "path", lambda: tmp_path / "journal.jsonl")
    monkeypatch.setattr(pool.util, "log", lambda *a, **k: None)
    adm = pool.Admission(limits=lambda: schedule.Active(max_parallel=4, max_gates=max_gates))
    pool.install(adm)
    return adm


def _in_thread(fn, *args):
    import threading

    box = {}

    def run():
        try:
            box["value"] = fn(*args)
        except BaseException as e:  # noqa: BLE001 - re-checked by the test
            box["error"] = e

    t = threading.Thread(target=run)
    t.start()
    return t, box


def _wait_events(tmp_path, count):
    import time

    events = tmp_path / "events"
    deadline = time.monotonic() + 30
    while not events.exists() or len(events.read_text().split("\n")[:-1]) < count:
        assert time.monotonic() < deadline
        time.sleep(0.02)


def _wait_queued(adm):
    with adm.condition:
        while not adm._waiting:
            adm.condition.wait(0.05)


def _release(tmp_path, *names):
    for n in names:
        (tmp_path / f"go-{n}").write_text("")


def _hold_first_gate(adm, tmp_path):
    """Start gate `a` (attempt) and wait until it runs and holds the only gate slot."""
    t, box = _in_thread(
        lambda: gate_adapter.stage_run(
            "r", str(tmp_path), "", _gate_script(tmp_path, "a"), 60, stage="attempt", ticket="a"
        )
    )
    _wait_events(tmp_path, 1)
    return t


def _events(tmp_path):
    return (tmp_path / "events").read_text().split("\n")[:-1]


def test_req265_probe_gate_never_waits_at_max_gates(monkeypatch, tmp_path):
    from beads_orch.app import pool

    adm = _install_pool(monkeypatch, tmp_path)
    first = _hold_first_gate(adm, tmp_path)
    try:
        rc, setup_failed = gate_adapter.probe_gate("r", str(tmp_path), "echo probe >> events", 60)
        assert (rc, setup_failed) == (0, False)
        assert _events(tmp_path) == ["start a", "probe"]
        assert not adm._waiting
    finally:
        _release(tmp_path, "a")
        first.join(30)
        pool.uninstall()


def _second_gate(kind, tmp_path):
    script = _gate_script(tmp_path, "b")
    if kind == "pipeline":
        return lambda: gate_adapter.run_command("r", tmp_path, script, 60, ticket="b")
    return lambda: gate_adapter.stage_run(
        "r", str(tmp_path), "", script, 60, stage=kind, ticket="b"
    )


@pytest.mark.parametrize("kind", ["attempt", "rerun", "merge", "release", "pipeline"])
def test_req265_every_gate_kind_counts_against_max_gates(monkeypatch, tmp_path, kind):
    from beads_orch.app import pool

    adm = _install_pool(monkeypatch, tmp_path)
    first = _hold_first_gate(adm, tmp_path)
    second, _ = _in_thread(_second_gate(kind, tmp_path))
    try:
        _wait_queued(adm)
        assert _events(tmp_path) == ["start a"]
        _release(tmp_path, "a", "b")
        first.join(30)
        second.join(30)
        assert _events(tmp_path) == ["start a", "end a", "start b", "end b"]
    finally:
        _release(tmp_path, "a", "b")
        pool.uninstall()
        first.join(30)
        second.join(30)


def _assert_next_gate_runs(adm, tmp_path):
    assert not adm._running and not adm._waiting
    _release(tmp_path, "n")
    t, box = _in_thread(
        lambda: gate_adapter.stage_run(
            "r", str(tmp_path), "", _gate_script(tmp_path, "n"), 60, stage="merge", ticket="n"
        )
    )
    t.join(30)
    assert not t.is_alive()
    assert box["value"][0] == 0
    assert _events(tmp_path) == ["start n", "end n"]


def test_req265_timed_out_gate_releases_its_admission(monkeypatch, tmp_path):
    from beads_orch.app import pool

    adm = _install_pool(monkeypatch, tmp_path)
    try:
        rc, *_ = gate_adapter.stage_run(
            "r", str(tmp_path), "", "sleep 60", 1, stage="attempt", ticket="slow"
        )
        assert rc is None
        _assert_next_gate_runs(adm, tmp_path)
    finally:
        pool.uninstall()


def test_req265_raising_gate_releases_its_admission(monkeypatch, tmp_path):
    from beads_orch.app import pool

    adm = _install_pool(monkeypatch, tmp_path)
    real = util.sh

    def boom(*a, **k):
        monkeypatch.setattr(util, "sh", real)
        raise OSError("no shell")

    monkeypatch.setattr(util, "sh", boom)
    try:
        with pytest.raises(OSError, match="no shell"):
            gate_adapter.stage_run("r", str(tmp_path), "", "true", 60, stage="attempt", ticket="x")
        _assert_next_gate_runs(adm, tmp_path)
    finally:
        pool.uninstall()


def test_req265_recorded_command_and_fingerprint_do_not_depend_on_admission(monkeypatch, tmp_path):
    from beads_orch.app import pool

    real = util.sh

    def run_once(with_pool):
        seen, runs = [], []

        def spy(argv, **kw):
            seen.append(argv)
            return real(argv, **kw)

        monkeypatch.setattr(util, "sh", spy)
        if with_pool:
            _install_pool(monkeypatch, tmp_path)
        else:
            _gate_env(monkeypatch, "")
            pool.uninstall()
        try:
            ok, *_ = gate_adapter.execute("r", "echo hi", str(tmp_path), runs.append)
        finally:
            pool.uninstall()
        assert ok
        return (
            seen,
            [r.command for r in runs],
            gate_policy.fingerprint(gitops.C.gate_shell, "", "echo hi"),
        )

    assert run_once(False) == run_once(True)


@pytest.mark.parametrize(
    "out",
    [
        "Different tests were collected between gw0 and gw1\n",
        "_____ ERROR collecting tests/unit/test_x.py _____\n",
        "=== short test summary info ===\nERROR tests/x.py\n"
        "!!! Interrupted: 1 error during collection !!!\n",
        "==== ERRORS ====\n... ERRORS during collection\n",
        "[gw1] node down: Not properly terminated\n",
        "worker 'gw2' crashed while running 'tests/x.py::t'\n",
    ],
)
def test_collection_failure_is_not_rerun(jr, cfg, out):
    cfg["gate_rerun"] = "RERUN"
    jr.script([(1, out, False), (0, "", False)], seconds=(1, 1))
    ok, why, _kind = gates.run_gate("db", _issue(), "/x")
    assert ok is False
    assert "Collection problem" in why
    assert [r["flaky"] for r in jr.journal()] == [False]


def test_plain_test_failure_is_still_rerun(jr, cfg):
    cfg["gate_rerun"] = "RERUN"
    jr.script(
        [(1, "FAILED tests/x.py::test_a - assert 0\n", False), (0, "", False)], seconds=(1, 1)
    )
    ok, _why, _kind = gates.run_gate("db", _issue(), "/x")
    assert ok is True
    assert [r["flaky"] for r in jr.journal()][-1] is True


_CASES = {
    "workers": '<testcase classname="" name="::gw{n}"><error message="{m}"/></testcase>',
    "plain": '<testcase classname="t" name="a"><error message="collection failure"/></testcase>',
}


@pytest.mark.parametrize("kind", ["workers", "plain"])
def test_merge_gate_report_of_collection_failures_is_not_rerun(jr, cfg, monkeypatch, kind):
    cfg["gate_rerun"] = "RERUN"
    cases = "".join(_CASES[kind].format(n=n, m="boom") for n in (1, 2))
    seen = []

    def once(db, path, setup, command, timeout, *, env=None, **kw):
        seen.append(command)
        report = env["ORCH_GATE_REPORT"]
        with open(os.path.join(report, "r.xml"), "w") as f:
            f.write(f"<testsuite>{cases}</testsuite>")
        return 1, "FAILED nothing readable\n", False, False

    monkeypatch.setattr(gate_adapter, "stage_run", once)
    ok, why, _kind = gates.run_gate("db", _issue(), "/x", merge=True)
    assert ok is False and seen == [seen[0]] and "RERUN" not in seen
    assert "Collection problem" in why and "collection failure" in why
    assert [r["flaky"] for r in jr.journal()] == [False]


def _junit(path, cases: str) -> str:
    path.write_text(f"<testsuite>{cases}</testsuite>")
    return str(path)


_GW = '<testcase classname="" name="::gw{n}"><error message="boom"/></testcase>'
_REAL = '<testcase classname="tests.x" name="test_a"><failure message="assert 0"/></testcase>'


def test_report_mixing_a_real_failure_with_worker_errors_is_no_collection_failure(tmp_path):
    cases = _REAL + _GW.format(n=1)
    p = _junit(tmp_path / "r.xml", cases)
    assert gate_adapter.files_collection_failure([p]) == ""
    assert gate_adapter.report_collection_failure(str(tmp_path)) == ""


def test_mixed_report_still_reruns(jr, cfg, monkeypatch):
    cfg["gate_rerun"] = "RERUN"
    seen = []

    def once(db, path, setup, command, timeout, *, env=None, **kw):
        seen.append(command)
        if command != "RERUN":
            with open(os.path.join(env["ORCH_GATE_REPORT"], "r.xml"), "w") as f:
                f.write(f"<testsuite>{_REAL}{_GW.format(n=1)}</testsuite>")
        return (
            (1, "FAILED tests/x.py::test_a\n", False, False)
            if len(seen) == 1
            else (0, "", False, False)
        )

    monkeypatch.setattr(gate_adapter, "stage_run", once)
    ok, _why, _kind = gates.run_gate("db", _issue(), "/x", merge=True)
    assert "RERUN" in seen and ok is True


def test_unreadable_reports_yield_nothing_and_never_raise(tmp_path, monkeypatch):
    good = _junit(tmp_path / "good.xml", _GW.format(n=1))
    empty = _junit(tmp_path / "empty.xml", '<testcase classname="t" name="ok"/>')
    assert gate_adapter.files_collection_failure([empty]) == ""
    bad = tmp_path / "bad.xml"
    bad.write_text("<testsuite><testcase")
    assert gate_adapter.files_collection_failure([str(bad)]) == ""
    link = tmp_path / "link" / "r.xml"
    link.parent.mkdir()
    link.symlink_to(good)
    assert gate_adapter.files_collection_failure([str(link)]) == ""
    assert gate_adapter.report_collection_failure(str(link.parent)) == ""
    txt = tmp_path / "r.txt"
    txt.write_text(f"<testsuite>{_GW.format(n=1)}</testsuite>")
    assert gate_adapter.files_collection_failure([str(txt)]) == ""
    assert gate_adapter.files_collection_failure([str(tmp_path / "missing.xml")]) == ""
    assert gate_adapter.report_collection_failure(str(tmp_path / "nodir")) == ""
    assert gate_adapter.files_collection_failure([good]) == "collection failure"
    monkeypatch.setattr(gate_adapter, "_REPORT_READ_LIMIT", 10)
    assert gate_adapter.files_collection_failure([good]) == ""


def test_passing_gate_with_collection_text_stays_a_pass(jr, cfg):
    cfg["gate_rerun"] = "RERUN"
    jr.script([(0, "Different tests were collected between gw0 and gw1\n", False)], seconds=(1,))
    ok, why, _kind = gates.run_gate("db", _issue(), "/x")
    assert ok is True and why == ""


@pytest.mark.parametrize(
    "out", ["error COLLECTING x\n", "Errors During Collection\n", "ERROR Collecting y\n"]
)
def test_collection_markers_ignore_case(out):
    assert gate_policy.collection_failure(out)


def test_collection_marker_is_the_match_only_and_finding_stays_bounded():
    noise = "x" * 100_000
    assert (
        gate_policy.collection_failure(f"{noise}\nERROR collecting {noise}") == "ERROR collecting"
    )
    assert gate_policy.collection_failure(noise) == ""
    out = noise + "\nerrors during collection\n" + noise
    text = gate_adapter.failed_finding("CMD", out, out[-2500:], gate_policy.collection_failure(out))
    assert len(text) < 2500 + 400
