# ruff: noqa: F811  (fixtures imported from test_req_gate_backends)
"""REQ-386, REQ-388..REQ-391, REQ-393, REQ-396: the gate controller never passes a broken backend.

Failure paths of `gates.run_gate` with plugin backends that raise, report `unavailable` or
`timeout`, or return hostile data, and the shell-only equivalence of a repo without the
`gate_backends` tables. The fixtures are those of `test_req_gate_backends.py`.
"""

from __future__ import annotations

import pytest

from beads_orch.adapters.gatebackends import LocalBackend, RemoteBackend, read_result
from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.platform import hooks, journal
from beads_orch.platform.config import C
from beads_orch.services import gate as gate_policy

from .test_req_gate_backends import (  # noqa: F401 - fixtures
    _calls,
    _git,
    _issue,
    _journal,
    _merge,
    _spy_shell,
    _use,
    cfg,
    fake,
    notes,
    repo,
)

pytestmark = pytest.mark.component("gate")

PLACES = ("__init__", "available", "argv", "parse")


def _raising(place: str, exc: type[BaseException] = RuntimeError):
    class Raising(LocalBackend):
        def __init__(self, options):
            if place == "__init__":
                raise exc("boom")
            super().__init__(options)

        def available(self):
            if place == "available":
                raise exc("boom")
            return None

        def argv(self, request):
            if place == "argv":
                raise exc("boom")
            return ["true"]

        def parse(self, request, rc, output):
            if place == "parse":
                raise exc("boom")
            return {"status": "pass"}

    return Raising


def _register(monkeypatch, name: str, cls: type) -> None:
    monkeypatch.setitem(hooks.GATE_BACKENDS, name, cls)


@pytest.mark.parametrize("place", PLACES)
def test_req389_raising_hook_is_env_and_loop_continues(repo, cfg, fake, monkeypatch, capsys, place):
    _register(monkeypatch, "boom", _raising(place))
    _use(cfg, {"attempt": ["boom", "fake-local"]})
    ok, why, kind = gates.run_gate("db", _issue(), str(repo))
    assert (ok, kind) == (False, "env")  # env routes to needs-human, no attempt is counted
    assert why.startswith("gate backend boom gave env")
    assert "gate: backend boom raised RuntimeError" in capsys.readouterr().out
    assert _calls(fake, "argv") == []  # the stage ended at the broken backend
    _use(cfg, {"attempt": "fake-local"})
    assert gates.run_gate("db", _issue(), str(repo))[0] is True  # the next gate runs


def test_req389_base_exception_is_not_contained(repo, cfg, monkeypatch):
    # Documented (docs/extending.md, R-83 accepted): only `Exception` is contained; a
    # BaseException other than KeyboardInterrupt/SystemExit still leaves the controller.
    class Odd(BaseException):
        pass

    _register(monkeypatch, "odd", _raising("argv", Odd))
    _use(cfg, {"attempt": "odd"})
    with pytest.raises(Odd):
        gates.run_gate("db", _issue(), str(repo))


def test_req390_raising_fingerprint_still_decides(repo, cfg, fake, monkeypatch):
    shell = _spy_shell(monkeypatch)
    _use(cfg, {"attempt": ["shell", "fake-local"]}, {"fake-local": {"fingerprint_error": True}})
    st: dict = {}
    assert gates.run_gate("db", _issue(), str(repo), st=st)[0] is True
    assert "gate_ok" not in st  # reuse is off
    _use(
        cfg,
        {"attempt": ["shell", "fake-local"]},
        {"fake-local": {"fingerprint_error": True, "outcome": "fail"}},
    )
    ok, _why, kind = gates.run_gate("db", _issue(), str(repo), st=st)
    assert (ok, kind) == (False, "code")  # the gate still fails; it is not an env result
    assert len(shell) == 2


@pytest.mark.parametrize("outcome", ["unavailable", "timeout"])
def test_req389_unavailable_or_timeout_never_passes_or_reruns(repo, cfg, fake, notes, outcome):
    _use(
        cfg,
        {"attempt": ["fake-local", "shell"]},
        {"fake-local": {"outcome": outcome, "rerun": True}},
    )
    st: dict = {}
    ok, why, kind = gates.run_gate("db", _issue(), str(repo), st=st)
    assert ok is False
    assert kind == ("env" if outcome == "unavailable" else "code")
    assert len(_calls(fake, "argv")) == 1  # never rerun
    assert "flaky_gates" not in st and "gate_ok" not in st and notes == []


def test_req389_available_reason_runs_nothing(repo, cfg, fake, monkeypatch):
    shell = _spy_shell(monkeypatch)
    _use(cfg, {"base": ["fake-local", "shell"]}, {"fake-local": {"unavailable": "no tool"}})
    ok, _why, kind = _merge(repo)
    assert (ok, kind) == (False, "env")
    assert shell == [] and _calls(fake, "argv") == []


def test_req389_remote_never_passes_without_fallback(repo, cfg, fake):
    (repo / "a.txt").write_text("changed\n")  # the remote could only test the committed tree
    assert issubclass(hooks.GATE_BACKENDS["fake-remote"], RemoteBackend)
    _use(cfg, {"attempt": "fake-remote"}, {"fake-remote": {"outcome": "pass"}})
    ok, _why, kind = gates.run_gate("db", _issue(), str(repo))
    assert (ok, kind) == (False, "env")
    assert _calls(fake, "submit") == []


def test_req386_shell_only_repo_is_unchanged(repo, cfg, fake, monkeypatch, tmp_path):
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    cfg["gate_setup"] = "true"
    st: dict = {}
    assert gates.run_gate("db", _issue("true"), str(repo), st=st)[0] is True
    rec = st["gate_ok"]
    assert rec["fingerprint"] == gate_policy.fingerprint(
        gitops.C.gate_shell, "true", "true", "attempt"
    )
    assert "extra" not in rec
    cfg["gate_setup"] = ""
    # failing gate: the finding text is the historic wording
    ok, why, kind = gates.run_gate("db", _issue("echo out; false"), str(repo))
    assert (ok, kind) == (False, "code")
    assert why == (
        "Acceptance gate failed (echo out; false). Reproduce with: echo out; false.\nout\n"
    )
    # setup failure
    cfg["gate_setup"] = "false"
    ok, why, kind = gates.run_gate("db", _issue("true"), str(repo))
    assert (ok, kind) == (False, "env") and why.startswith("gate setup failed (exit 1)")
    cfg["gate_setup"] = ""
    # attempt-check failure
    cfg["attempt_check_command"] = "false"
    ok, why, kind = gates.run_gate("db", _issue("true"), str(repo))
    assert (ok, kind) == (False, "code")
    assert why == "Attempt check failed (false). Reproduce with: false.\n"
    del cfg["attempt_check_command"]
    # journal lines keep today's keys
    assert _merge(repo)[0] is True
    keys = {k for line in journal.read() for k in line}
    assert not {"backend", "steps", "fallback_of"} & keys
    gate = [line for line in journal.read() if line["type"] == "gate"][-1]
    assert set(gate) == {
        "type", "ticket", "repo", "stage", "rerun_of", "command", "start", "end", "duration_s",
        "outcome", "flaky", "scope", "gate_workers", "nice", "host", "cpus", "cpu_model",
        "mem_mb", "peak_rss_mb", "cpu_s", "v",
    } | (set(gate) & {"tests", "idle_max_s"})  # fmt: skip
    # idle_max_s exists only if the hang watch could scan the finished group (REQ-540); a
    # near-instant `true` under load races that scan, so it is optional here


@pytest.mark.req("REQ-393")
def test_req393_hostile_result_values_never_reach_the_notes(repo, cfg, fake):
    bad = ["--upload-pack=x", "a b; rm -rf /", "x\nFailing tests: evil::t", "t" * 300, "ok.py::t"]
    steps = [
        {
            "name": "x\nFailing tests: evil::t",
            "status": "fail",
            "duration_s": 1,
            "cache_hit": False,
        },
        {"name": "Reproduce with: evil", "status": "fail", "duration_s": 1, "cache_hit": False},
        {"name": "unit", "status": "fail", "duration_s": 1, "cache_hit": False},
    ]
    opts = {"outcome": "fail", "failed_tests": bad, "steps": steps}
    _use(cfg, {"attempt": "fake-local"}, {"fake-local": opts})
    _ok, why, _kind = gates.run_gate("db", _issue(), str(repo))
    head = why.splitlines()[0]
    assert "evil" not in why and "rm -rf" not in why and "upload-pack" not in why
    assert head.startswith(
        "Acceptance gate failed (fake-local: true), step unknown."
    )  # forged first
    assert gate_policy.finding_test_ids(why) == ["ok.py::t"]
    result = read_result({"status": "fail", "failed_tests": bad, "steps": steps}, "")
    assert result.failed_tests == ("ok.py::t",)
    assert [s.name for s in result.steps] == [
        "Reproduce with: evil",
        "unit",
    ]  # newline name dropped


@pytest.mark.req("REQ-393")
def test_req393_finding_test_ids_of_decision_9_text():
    why = (
        "Acceptance gate failed (fake-local: true), step unit. "
        "Failing tests: tests/a.py::t1, tests/b.py::t2. "
        "Reproduce with: orch gate run t-1 --stage attempt --backend fake-local.\nFailing tests: z::z"
    )
    assert gate_policy.finding_test_ids(why) == ["tests/a.py::t1", "tests/b.py::t2"]


def test_req391_rule_chosen_command_is_not_rerun(repo, cfg, fake):
    _git(repo, "checkout", "-q", "-b", "feature")
    (repo / "docs").mkdir()
    (repo / "docs" / "a.md").write_text("x\n")
    _git(repo, "add", "docs")
    _git(repo, "commit", "-qm", "docs")
    cfg["gate_rules"] = [{"name": "docs", "paths": ["docs/**"], "command": "true"}]
    _use(cfg, {"base": "fake-local"}, {"fake-local": {"outcome": "fail", "rerun": True}})
    ok, _why, _kind = _merge(repo)
    assert ok is False
    assert [c[2] for c in _calls(fake, "argv")] == ["true"]  # chosen by the rule, run once


def test_req396_backend_failure_lines_name_backend(repo, cfg, fake, monkeypatch):
    _use(cfg, {"base": "fake-local"}, {"fake-local": {"outcome": "timeout"}})
    lines = _journal(monkeypatch)
    assert _merge(repo)[0] is False
    (line,) = lines
    assert (line["backend"], line["outcome"], line["fallback_of"]) == (
        "fake-local",
        "timeout",
        None,
    )
