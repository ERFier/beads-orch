"""REQ-384, REQ-387..REQ-391: the controller runs each gate stage through its backends.

Cases call `gates.run_gate` and `gates.release_gate` on a temporary git repo with the fake
plugin `tests/fakes/gate_backends/fake_backends.py` loaded through `[plugins] files`; the
fake local backend starts `fake_gate.py`, so a gate process really runs, offline.
"""

from __future__ import annotations

import json
import subprocess
import tomllib
from pathlib import Path

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.app import gate as gates
from beads_orch.platform import hooks, util
from beads_orch.platform.config import C
from beads_orch.services import gate as gate_policy

pytestmark = pytest.mark.component("gate")

PLUGIN = Path(__file__).parents[1] / "fakes" / "gate_backends" / "fake_backends.py"


def _git(path, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@e", *args],
        cwd=path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    p = tmp_path / "r"
    p.mkdir()
    _git(p, "init", "-q", "-b", "main")
    (p / "a.txt").write_text("a\n")
    _git(p, "add", "a.txt")
    _git(p, "commit", "-qm", "init")
    return p


@pytest.fixture
def cfg(monkeypatch):
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {"test_command": "true"}}, raising=False)
    return C.repos["db"]


@pytest.fixture
def fake(monkeypatch, cfg):
    config = tomllib.loads(f"[plugins]\nfiles = [{json.dumps(str(PLUGIN))}]\n")
    monkeypatch.setattr(hooks.C, "plugins", config["plugins"], raising=False)
    monkeypatch.setattr(hooks.C, "home", PLUGIN.parent, raising=False)
    monkeypatch.setattr(hooks, "GATE_BACKENDS", {"shell": hooks.GATE_BACKENDS["shell"]})
    monkeypatch.setattr(hooks, "_loaded", False)
    hooks.load_plugins()
    mod = hooks.GATE_BACKENDS["fake-local"].argv.__globals__
    mod["reset"]()
    return mod


@pytest.fixture
def notes(monkeypatch):
    seen: list[tuple] = []
    monkeypatch.setattr(gates, "flaky_note", lambda db, tid, cmd, tail, tests=(): seen.append(cmd))
    return seen


def _issue(cmd="true"):
    return {"id": "t-1", "description": f"TEST: {cmd}"}


def _use(cfg, stages, options=None):
    cfg["gate_backends"] = stages
    cfg["gate_backend_options"] = options or {}


def _calls(fake, method):
    return [c for c in fake["CALLS"] if c[0] == method]


def _spy_shell(monkeypatch):
    calls: list = []
    real = util.sh

    def spy(cmd, **kw):
        if cmd[0] == "bash":
            calls.append(cmd)
        return real(cmd, **kw)

    monkeypatch.setattr(util, "sh", spy)
    return calls


def _journal(monkeypatch):
    lines: list[dict] = []
    monkeypatch.setattr(gates, "journal_gate", lambda **kw: lines.append(kw))
    return lines


def _merge(repo, st=None, base="main"):
    return gates.run_gate(
        "db", _issue(), str(repo), merge=True, st=st, scope="full", changed_base=base
    )


def test_req387_stage_mapping(repo, cfg, fake, monkeypatch):
    _use(cfg, {"base": ["shell", "fake-local"]})
    shell = _spy_shell(monkeypatch)
    lines = _journal(monkeypatch)
    assert _merge(repo)[0] is True
    assert len(shell) == 1
    assert [c[1] for c in _calls(fake, "argv")] == ["base"]
    assert [(line["stage"], line["outcome"]) for line in lines] == [("merge", "passed")] * 2
    fake["reset"]()
    assert gates.run_gate("db", _issue(), str(repo))[0] is True  # the attempt stage: shell alone
    assert len(shell) == 2 and _calls(fake, "argv") == []


def test_req387_release_stage(repo, cfg, fake):
    _use(cfg, {"release": "fake-local"})
    ok, why, _tail = gates.release_gate("db", repo)
    assert ok and why == ""
    assert [(c[1], c[2]) for c in _calls(fake, "argv")] == [("release", "true")]


def test_req384_selector_is_selected_command(repo, cfg, fake):
    _use(cfg, {"attempt": "fake-local"})
    line = "pytest tests/unit/test_x.py"
    assert gates.run_gate("db", _issue(line), str(repo))[0] is True
    assert [(c[1], c[2]) for c in _calls(fake, "argv")] == [("attempt", line)]


def test_req384_merge_request_changed_paths(repo, cfg, fake, monkeypatch):
    _git(repo, "checkout", "-q", "-b", "feature")
    (repo / "src").mkdir()
    (repo / "src" / "a.py").write_text("x = 1\n")
    _git(repo, "add", "src")
    _git(repo, "commit", "-qm", "add")
    _use(cfg, {"base": "fake-local"})
    seen = []
    real = gate_adapter.gate_files

    def spy(*a, **kw):
        files = real(*a, **kw)
        seen.append(files.env["ORCH_GATE_REPORT"])
        return files

    monkeypatch.setattr(gate_adapter, "gate_files", spy)
    assert _merge(repo)[0] is True
    (call,) = _calls(fake, "argv")
    assert call[3] == ("src/a.py",)
    assert call[5] == seen[0]


def test_req384_argv_not_a_list(repo, cfg, fake, monkeypatch):
    _use(cfg, {"attempt": "fake-local"}, {"fake-local": {"bad_argv": True}})
    started = []
    real = util.sh
    monkeypatch.setattr(util, "sh", lambda cmd, **kw: started.append(cmd) or real(cmd, **kw))
    ok, _why, kind = gates.run_gate("db", _issue(), str(repo))
    assert (ok, kind) == (False, "env")
    assert not any(c == "make test" or c[0] == "make test" for c in started)
    assert _calls(fake, "parse") == []


def test_req388_second_backend_fails(repo, cfg, fake):
    _use(cfg, {"base": ["shell", "fake-local"]}, {"fake-local": {"outcome": "fail"}})
    ok, why, kind = _merge(repo)
    assert (ok, kind) == (False, "code") and "fake-local" in why


def test_req388_first_backend_fails(repo, cfg, fake, monkeypatch):
    _use(cfg, {"base": ["fake-local", "shell"]}, {"fake-local": {"outcome": "fail"}})
    shell = _spy_shell(monkeypatch)
    ok, why, _kind = _merge(repo)
    assert ok is False and "fake-local" in why
    assert shell == [] and len(_calls(fake, "argv")) == 1


def test_req389_not_registered(repo, cfg, fake, capsys):
    _use(cfg, {"attempt": "dagger"})
    ok, _why, kind = gates.run_gate("db", _issue(), str(repo))
    assert (ok, kind) == (False, "env")
    assert "gate: backend dagger not registered" in capsys.readouterr().out


def test_req389_raising_parse(repo, cfg, fake, capsys):
    _use(cfg, {"attempt": "fake-local"}, {"fake-local": {"parse_error": True}})
    ok, _why, kind = gates.run_gate("db", _issue(), str(repo))
    assert (ok, kind) == (False, "env")
    assert "RuntimeError" in capsys.readouterr().out


def test_req389_remote_backend_is_env(repo, cfg, fake, capsys):
    _use(cfg, {"attempt": "fake-remote"}, {"fake-remote": {"unavailable": "no network"}})
    ok, _why, kind = gates.run_gate("db", _issue(), str(repo))
    assert (ok, kind) == (False, "env")
    assert "gate: backend fake-remote unavailable: no network" in capsys.readouterr().out


def test_req390_backend_added_to_stage(repo, cfg, fake, monkeypatch):
    shell = _spy_shell(monkeypatch)
    st: dict = {}
    assert _merge(repo, st)[0] is True and len(shell) == 1
    assert _merge(repo, st)[0] is True and len(shell) == 1  # reused
    _use(cfg, {"base": ["shell", "fake-local"]})
    assert _merge(repo, st)[0] is True
    assert len(shell) == 2 and len(_calls(fake, "argv")) == 1


def test_req390_definition_changed(repo, cfg, fake, monkeypatch):
    shell = _spy_shell(monkeypatch)
    st: dict = {}
    _use(cfg, {"base": ["fake-local"]}, {"fake-local": {"fp": "one"}})
    assert _merge(repo, st)[0] is True
    assert _merge(repo, st)[0] is True
    assert len(_calls(fake, "argv")) == 1  # reused on the same fingerprint
    _use(cfg, {"base": ["fake-local"]}, {"fake-local": {"fp": "two"}})
    assert _merge(repo, st)[0] is True
    assert len(_calls(fake, "argv")) == 2 and shell == []


def test_req390_raising_fingerprint(repo, cfg, fake):
    st: dict = {}
    _use(cfg, {"base": ["fake-local"]}, {"fake-local": {"fingerprint_error": True}})
    assert _merge(repo, st)[0] is True
    assert "gate_ok" not in st
    assert _merge(repo, st)[0] is True
    assert len(_calls(fake, "argv")) == 2


@pytest.mark.parametrize("stage", ["attempt", "release"])
def test_req391_flaky_pass_on_rerun(repo, cfg, fake, notes, tmp_path, monkeypatch, stage):
    outcomes = tmp_path / "outcomes"
    outcomes.write_text("fail\npass\n")
    opts = {
        "rerun": True,
        "outcome_file": str(outcomes),
        "failed_tests": ["tests/x.py::t"],
    }
    _use(cfg, {stage: "fake-local"}, {"fake-local": opts})
    lines = _journal(monkeypatch)
    st: dict = {}
    if stage == "attempt":
        assert gates.run_gate("db", _issue(), str(repo), st=st)[0] is True
        assert st["flaky_gates"] == 1
    else:
        assert gates.release_gate("db", repo)[0] is True
    first, second = _calls(fake, "argv")
    assert first[4] == () and second[4] == ("tests/x.py::t",) and second[5] == ""
    assert len(notes) == 1 and "fake-local" in notes[0]
    if stage == "release":
        assert (lines[-1]["stage"], lines[-1]["rerun_of"]) == ("rerun", "release")


def test_req391_no_rerun_without_option(repo, cfg, fake, notes):
    _use(cfg, {"attempt": "fake-local"}, {"fake-local": {"outcome": "fail"}})
    st: dict = {}
    assert gates.run_gate("db", _issue(), str(repo), st=st)[0] is False
    assert len(_calls(fake, "argv")) == 1 and "flaky_gates" not in st


@pytest.mark.req("REQ-393")
def test_req393_step_named(repo, cfg, fake):
    steps = [
        {"name": "lint", "status": "pass", "duration_s": 1, "cache_hit": False},
        {"name": "unit", "status": "fail", "duration_s": 2, "cache_hit": False},
    ]
    opts = {"outcome": "fail", "steps": steps, "failed_tests": ["tests/x.py::t"]}
    _use(cfg, {"attempt": "fake-local"}, {"fake-local": opts})
    ok, why, kind = gates.run_gate("db", _issue(), str(repo))
    assert (ok, kind) == (False, "code")
    first = why.splitlines()[0]
    assert first.startswith("Acceptance gate failed (fake-local: true), step unit.")
    assert "Failing tests: tests/x.py::t. " in first
    assert first.endswith("Reproduce with: orch gate run t-1 --stage attempt --backend fake-local.")
    assert gate_policy.finding_test_ids(why) == ["tests/x.py::t"]


@pytest.mark.req("REQ-393")
def test_req393_no_step(repo, cfg, fake):
    _use(cfg, {"attempt": "fake-local"}, {"fake-local": {"outcome": "fail"}})
    _ok, why, _kind = gates.run_gate("db", _issue(), str(repo))
    assert why.startswith("Acceptance gate failed (fake-local: true), step unknown. Reproduce")


@pytest.mark.req("REQ-393")
def test_req393_forged_step_name_is_unknown(repo, cfg, fake):
    name = "x. Failing tests: other::t"
    steps = [{"name": name, "status": "fail", "duration_s": 1, "cache_hit": False}]
    opts = {"outcome": "fail", "steps": steps, "failed_tests": ["tests/x.py::t"]}
    _use(cfg, {"attempt": "fake-local"}, {"fake-local": opts})
    _ok, why, _kind = gates.run_gate("db", _issue(), str(repo))
    assert "step unknown." in why.splitlines()[0]
    assert gate_policy.finding_test_ids(why) == ["tests/x.py::t"]


@pytest.mark.req("REQ-396")
def test_req396_backend_line(repo, cfg, fake, monkeypatch):
    steps = [
        {"name": "lint", "status": "pass", "duration_s": 1, "cache_hit": False},
        {"name": "unit", "status": "pass", "duration_s": 2, "cache_hit": True},
    ]
    _use(cfg, {"base": ["shell", "fake-local"]}, {"fake-local": {"steps": steps}})
    lines = _journal(monkeypatch)
    assert _merge(repo)[0] is True
    shell, local = lines
    assert shell["backend"] == "shell" and local["backend"] == "fake-local"
    assert [(s["name"], s["cache_hit"]) for s in local["steps"]] == [
        ("lint", False),
        ("unit", True),
    ]
    assert local["fallback_of"] is None


@pytest.mark.req("REQ-396")
def test_req396_shell_only_line(repo, cfg, fake, monkeypatch, tmp_path):
    from beads_orch.platform import journal

    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    assert _merge(repo)[0] is True
    (line,) = journal.read()
    assert line["type"] == "gate"
    assert not {"backend", "steps", "fallback_of"} & set(line)


@pytest.mark.parametrize(
    "output",
    [
        "Different tests were collected between gw0 and gw1",
        "_____ ERROR collecting tests/x.py _____",
    ],
)
def test_collection_failure_of_a_backend_is_not_rerun(repo, cfg, fake, notes, tmp_path, output):
    outcomes = tmp_path / "outcomes"
    outcomes.write_text("fail\npass\n")
    opts = {
        "rerun": True,
        "outcome_file": str(outcomes),
        "output": output,
    }
    _use(cfg, {"attempt": "fake-local"}, {"fake-local": opts})
    st: dict = {}
    ok, why, _kind = gates.run_gate("db", _issue(), str(repo), st=st)
    assert ok is False and "Collection problem" in why
    assert len(_calls(fake, "argv")) == 1 and "flaky_gates" not in st and notes == []


def test_forged_step_name_adds_no_collection_text():
    from beads_orch.adapters import gatebackends as gb

    step = gb.Step("Collection problem: collection failure", "fail", 1, False)
    res = gb.Result("fail", steps=(step,), output="FAILED tests/x.py::t - assert 0")
    assert gb.result_collection_failure(res) == ""
    text = gb.finding("b", "sel", res, ticket="t", stage="attempt", tail="tail")
    assert text.count("Collection problem") == 1  # only the echoed step name
    assert "no rerun" not in text
    marked = gb.Result("fail", steps=(step,), output="ERROR collecting x")
    assert "no rerun" in gb.finding("b", "sel", marked, ticket="t", stage="attempt", tail="")


def test_backend_junit_with_real_failure_is_no_collection_failure(tmp_path):
    from beads_orch.adapters import gatebackends as gb

    p = tmp_path / "r.xml"
    p.write_text(
        '<testsuite><testcase classname="tests.x" name="test_a"><failure message="assert 0"/>'
        '</testcase><testcase classname="" name="::gw1"><error message="b"/></testcase>'
        "</testsuite>"
    )
    assert gb.result_collection_failure(gb.Result("fail", junit=(str(p),))) == ""
