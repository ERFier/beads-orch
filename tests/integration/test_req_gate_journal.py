"""Gate journal and console lines never decide a gate (REQ-111 c, REQ-112 b, REQ-113 d; ADR-0022 D5)."""

from __future__ import annotations

import json

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.platform import journal, schedule
from tests.integration.test_gate import cfg, jr, repo  # noqa: F401 - fixtures

pytestmark = pytest.mark.component("gate")

GATE_KEYS = {
    "v",
    "type",
    "ticket",
    "repo",
    "stage",
    "rerun_of",
    "command",
    "start",
    "end",
    "duration_s",
    "outcome",
    "flaky",
    "scope",
    "gate_workers",
    "nice",
    "host",
    "cpus",
    "cpu_model",
    "mem_mb",
}
RUN_KEYS = GATE_KEYS | {"peak_rss_mb", "cpu_s"}


def _issue(cmd="CMD"):
    return {"id": "t-1", "description": f"TEST: {cmd}"}


def _forge(path, **kw):
    line = {
        "v": 1,
        "type": "gate",
        "ticket": "t-1",
        "repo": "db",
        "stage": "attempt",
        "rerun_of": None,
        "command": "x",
        "start": "2026-10-17T00:00:00+00:00",
        "end": "2026-10-17T00:00:00+00:00",
        "duration_s": None,
        "outcome": "passed",
        "flaky": False,
        **kw,
    }
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")


def test_req112_b_forged_passed_line_does_not_skip_the_gate(repo, cfg, jr, tmp_path):  # noqa: F811
    counter = tmp_path / "counter"
    cmd = f"echo run >> {counter}"
    gitops.C.data.mkdir(parents=True, exist_ok=True)
    for stage in ("attempt", "merge"):
        _forge(journal.path(), stage=stage, command=cmd, outcome="passed")
        _forge(journal.path(), stage=stage, command=cmd, outcome="reused")
    st: dict = {}
    assert gates.run_gate("db", _issue(cmd), str(repo), st=st) == (True, "", "code")
    assert counter.read_text().count("run") == 1
    # a red gate with forged "passed" lines in the journal stays red
    bad = "false"
    _forge(journal.path(), command=bad, outcome="passed")
    ok, _, kind = gates.run_gate("db", _issue(bad), str(repo), st={})
    assert (ok, kind) == (False, "code")
    # merge gate too
    assert gates.run_gate("db", _issue(cmd), str(repo), merge=True, st={})[0] is True
    assert counter.read_text().count("run") == 2


def test_req112_b_journal_never_read_by_run_gate(repo, cfg, jr, monkeypatch):  # noqa: F811
    def boom(*a, **k):
        raise AssertionError("journal read by the gate")

    monkeypatch.setattr(journal, "read", boom)
    jr.script([(0, "", False)], seconds=(1,))
    assert gates.run_gate("db", _issue(), str(repo), st={}) == (True, "", "code")


def test_req113_d_raising_report_matches_no_report(jr, cfg):  # noqa: F811
    cfg["gate_rerun"] = "RERUN"
    scenarios = [
        [(0, "", False)],
        [(1, "FAILED tests/a.py::t\n", False), (0, "", False)],
        [(1, "FAILED tests/a.py::t\n", False), (1, "", False)],
        [(1, "", True)],
        [(None, "", False)],
    ]

    def boom(run):
        raise RuntimeError("nope")

    for replies in scenarios:
        n = len(replies)
        jr.script(list(replies), seconds=(1,) * n)
        plain = gate_adapter.execute("db", "CMD", "/x")
        jr.script(list(replies), seconds=(1,) * n)
        assert gate_adapter.execute("db", "CMD", "/x", boom) == plain


def test_req113_d_run_gate_survives_journal_failure(jr, cfg, monkeypatch):  # noqa: F811
    jr.script([(1, "", False)], seconds=(1,))
    expected = gates.run_gate("db", _issue(), "/x")
    monkeypatch.setattr(journal, "append", lambda e: (_ for _ in ()).throw(OSError("full")))
    jr.script([(1, "", False)], seconds=(1,))
    assert gates.run_gate("db", _issue(), "/x") == expected


def test_req111_c_gate_line_keys_are_the_gate_set(jr, cfg):  # noqa: F811
    cfg["gate_rerun"] = "RERUN"
    jr.script([(1, "SECRET=hunter2 FAILED\n", False), (0, "SECRET=hunter2\n", False)], (1, 1))
    gates.run_gate("db", _issue(), "/x")
    raw = journal.path().read_text()
    assert "hunter2" not in raw
    lines = [json.loads(x) for x in raw.splitlines()]
    assert len(lines) == 2
    for ln in lines:
        assert set(ln) == RUN_KEYS and ln["type"] == "gate" and ln["v"] == 1
        assert ln["stage"] in {"attempt", "merge", "rerun"}
        assert ln["outcome"] in {"passed", "failed", "timeout", "env", "reused"}


def test_req111_c_long_command_is_cut_to_2000(jr, cfg):  # noqa: F811
    cmd = "echo " + "a" * 2995
    assert len(cmd) == 3000
    jr.script([(0, "", False)], seconds=(1,))
    gates.run_gate("db", _issue(cmd), "/x")
    (line,) = jr.journal()
    assert line["command"] == cmd[:2000] and len(line["command"]) == 2000
    # the gate still ran the whole command
    assert jr.commands == [cmd]


def test_req111_c_command_cut_on_reuse_line(repo, cfg, jr):  # noqa: F811
    cmd = "true # " + "b" * 2993
    st: dict = {}
    jr.script([(0, "", False)], seconds=(1,))
    gates.run_gate("db", _issue(cmd), str(repo), st=st)
    gates.run_gate("db", _issue(cmd), str(repo), st=st)
    first, reused = jr.journal()
    assert reused["outcome"] == "reused"
    assert len(first["command"]) == len(reused["command"]) == 2000
    assert set(reused) == GATE_KEYS


def test_gate_scenario_merge_gate(jr, cfg):  # noqa: F811
    jr.script([(0, "", False)], seconds=(312,))
    assert gates.run_gate("db", _issue(), "/x", merge=True) == (True, "", "code")
    assert jr.lines == [
        "t-1: merge gate started",
        "t-1: gate report: no JUnit files",
        "t-1: merge gate passed in 312 s",
    ]
    (line,) = jr.journal()
    assert (line["stage"], line["outcome"], line["duration_s"]) == ("merge", "passed", 312.0)


def test_gate_scenario_flaky_gate(jr, cfg):  # noqa: F811
    cfg["gate_rerun"] = "RERUN"
    jr.script([(1, "FAILED tests/a.py::t\n", False), (0, "", False)], seconds=(5, 7))
    assert gates.run_gate("db", _issue(), "/x")[0] is True
    first, second = jr.journal()
    assert (first["outcome"], first["flaky"], first["stage"]) == ("failed", False, "attempt")
    assert (second["stage"], second["outcome"], second["flaky"]) == ("rerun", "passed", True)
    assert second["rerun_of"] == "attempt"


def test_gate_scenario_reused_gate(repo, cfg, jr):  # noqa: F811
    st: dict = {}
    jr.script([(0, "", False)], seconds=(1,))
    gates.run_gate("db", _issue(), str(repo), st=st)
    gates.run_gate("db", _issue(), str(repo), st=st)
    assert len(jr.commands) == 1
    assert [r["outcome"] for r in jr.journal()] == ["passed", "reused"]


def test_gate_scenario_journal_off(jr, cfg):  # noqa: F811
    gitops.C.general["journal"] = False
    jr.script([(0, "", False)], seconds=(312,))
    gates.run_gate("db", _issue(), "/x", merge=True)
    assert jr.lines == [
        "t-1: merge gate started",
        "t-1: gate report: no JUnit files",
        "t-1: merge gate passed in 312 s",
    ]
    assert not journal.path().exists()


def test_req273_reused_gate_has_no_resource_fields(repo, cfg, jr):  # noqa: F811
    st: dict = {}
    jr.script([(0, "", False)], seconds=(1,))
    gates.run_gate("db", _issue(), str(repo), st=st)
    gates.run_gate("db", _issue(), str(repo), st=st)
    ran, reused = jr.journal()
    assert reused["outcome"] == "reused"
    assert "peak_rss_mb" not in reused and "cpu_s" not in reused
    assert "peak_rss_mb" in ran and "cpu_s" in ran


# ------------------------------------------------------------------ REQ-283


_REAL_ONCE = gate_adapter.stage_run


def _profile_lines(monkeypatch, acts, run):
    """Gate lines of `run()` with the real `_gate_once`; each of its runs sees the next `acts`."""
    seen: list = []
    monkeypatch.setattr(gates, "journal_gate", lambda **f: seen.append(f))
    calls = iter(acts)
    real = _REAL_ONCE

    def once(*a, **k):
        act = next(calls)
        monkeypatch.setattr(schedule, "current", lambda: act)
        return real(*a, **k)

    monkeypatch.setattr(gate_adapter, "stage_run", once)
    run()
    return seen


@pytest.mark.parametrize(
    ("act", "workers", "nice"),
    [
        (schedule.Active(gate_workers=4, nice=10), 4, 10),
        (schedule.Active(), None, 0),
    ],
)
def test_req283_gate_line_profile(repo, cfg, monkeypatch, act, workers, nice):  # noqa: F811
    def run():
        gates.run_gate("db", _issue("true"), str(repo))

    (line,) = _profile_lines(monkeypatch, [act], run)
    (plain,) = _profile_lines(monkeypatch, [schedule.Active()], run)
    assert (line["gate_workers"], line["nice"]) == (workers, nice)
    assert line["command"] == plain["command"]


def test_req283_reused_gate_line_profile(repo, cfg, jr, monkeypatch):  # noqa: F811
    monkeypatch.setattr(schedule, "current", lambda: schedule.Active(gate_workers=4))
    st: dict = {}
    jr.script([(0, "", False)], seconds=(1,))
    gates.run_gate("db", _issue(), str(repo), st=st)
    gates.run_gate("db", _issue(), str(repo), st=st)
    ran, reused = jr.journal()
    assert reused["outcome"] == "reused"
    assert (reused["gate_workers"], reused["nice"]) == (4, 0)
    assert "peak_rss_mb" not in reused and "cpu_s" not in reused


def test_req283_rerun_line_records_its_own_profile(repo, cfg, monkeypatch):  # noqa: F811
    cfg["gate_rerun"] = "true"
    acts = [schedule.Active(gate_workers=2), schedule.Active(gate_workers=3, nice=5)]

    def run():
        gates.run_gate("db", _issue("false"), str(repo))

    first, second = _profile_lines(monkeypatch, acts, run)
    assert (first["stage"], first["gate_workers"], first["nice"]) == ("attempt", 2, 0)
    assert (second["stage"], second["gate_workers"], second["nice"]) == ("rerun", 3, 5)


def test_req283_release_gate_line_profile(repo, cfg, monkeypatch):  # noqa: F811
    cfg["test_command"] = "true"
    act = schedule.Active(gate_workers=4, nice=10)
    (line,) = _profile_lines(monkeypatch, [act], lambda: gates.release_gate("db", repo, "rel"))
    assert (line["stage"], line["gate_workers"], line["nice"]) == ("release", 4, 10)


@pytest.mark.req("REQ-334")
@pytest.mark.parametrize("named", [True, False])
def test_req334_gate_line_host(repo, cfg, tmp_path, monkeypatch, named):  # noqa: F811
    machine = tmp_path / "machine.toml"
    machine.write_text('[host]\nname = "xeon-vm"\n' if named else "", encoding="utf-8")
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(machine))
    monkeypatch.setattr("socket.gethostname", lambda: "secret-box-7")
    schedule.reset()
    monkeypatch.setattr(gitops.C, "data", tmp_path / "data", raising=False)
    assert gates.run_gate("db", _issue("true"), str(repo))[0] is True
    (line,) = (r for r in journal.read() if r["type"] == "gate")
    assert isinstance(line["cpus"], int) and line["cpus"] >= 1
    if named:
        assert line["host"] == "xeon-vm"
    assert "secret-box-7" not in journal.path().read_text()


# ------------------------------------------------------------------ REQ-535


@pytest.mark.req("REQ-535")
def test_req535_merge_gate_with_phases(repo, cfg, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(gitops.C, "data", tmp_path / "data", raising=False)
    cmd = (
        'echo "begin ruff" >> "$ORCH_GATE_PHASES"; '
        'echo "begin mypy" >> "$ORCH_GATE_PHASES"; '
        'echo "begin pytest" >> "$ORCH_GATE_PHASES"; exit 1'
    )
    ok, _why, _kind = gates.run_gate("db", _issue(cmd), str(repo), merge=True)
    assert ok is False
    (line,) = [x for x in journal.read() if x["type"] == "gate"]
    phases = line["phases"]
    assert [p["name"] for p in phases] == ["ruff", "mypy", "pytest"]
    assert [p["rc"] for p in phases] == [None, None, 1]
    for p in phases:
        assert set(p) == {"name", "start", "end", "duration_s", "rc"}
        assert p["start"] <= p["end"]


@pytest.mark.req("REQ-693")
def test_req693_attempt_gate_reused(repo, cfg, jr, monkeypatch):  # noqa: F811
    st: dict = {}
    jr.script([(0, "", False)], seconds=(1,))
    assert gates.run_gate("db", _issue(), str(repo), st=st) == (True, "", "code")
    commit = st["gate_ok"]["commit"]
    jr.lines.clear()

    def no_process(*a, **k):
        raise AssertionError("a gate process started")

    monkeypatch.setattr(gate_adapter, "stage_run", no_process)
    assert gates.run_gate("db", _issue(), str(repo), st=st) == (True, "", "code")
    assert jr.lines == [f"t-1: gate skipped, passed on {commit} with the same tree and command"]
    assert [r["outcome"] for r in jr.journal()] == ["passed", "reused"]
    assert st["last_gate"]["passed"] is True


@pytest.mark.req("REQ-693")
def test_req693_flaky_pass_recorded(repo, cfg, jr, monkeypatch):  # noqa: F811
    cfg["gate_rerun"] = "RERUN"
    notes: list = []
    monkeypatch.setattr(gates, "flaky_note", lambda *a, **kw: notes.append((a, kw)) or "n-1")
    st: dict = {}
    jr.script([(1, "FAILED tests/a.py::t\n", False), (0, "", False)], seconds=(5, 7))
    assert gates.run_gate("db", _issue(), str(repo), merge=True, st=st) == (True, "", "code")
    first, second = jr.journal()
    assert (first["stage"], first["outcome"], first["flaky"]) == ("merge", "failed", False)
    assert (second["stage"], second["rerun_of"], second["flaky"]) == ("rerun", "merge", True)
    ((args, kw),) = notes
    assert args[:2] == ("db", "t-1") and kw["tests"] == ["tests/a.py::t"]
    assert st["flaky_gates"] == 1 and st["history"] == ["Gate flaky: tests/a.py::t (CMD)"]
