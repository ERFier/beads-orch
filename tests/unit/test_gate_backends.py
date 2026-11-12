"""Backend registration and the untrusted result boundary (ADR-0079)."""

from __future__ import annotations

import tomllib
from dataclasses import replace

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.adapters import gatebackends
from beads_orch.adapters.gatebackends import Result, Step, check_argv, read_result
from beads_orch.platform import hooks


@pytest.fixture(autouse=True)
def registry(monkeypatch):
    monkeypatch.setattr(hooks, "GATE_BACKENDS", dict(hooks.GATE_BACKENDS))


def test_req383_plugin_registers_backend(tmp_path, monkeypatch):
    (tmp_path / "plugin.py").write_text(
        "from beads_orch.platform.hooks import gate_backend\n"
        '@gate_backend("fake-local")\nclass FakeLocal: pass\n',
        encoding="utf-8",
    )
    config = tomllib.loads('[plugins]\nfiles = ["plugin.py"]\n')
    monkeypatch.setattr(hooks.C, "plugins", config["plugins"], raising=False)
    monkeypatch.setattr(hooks.C, "home", tmp_path, raising=False)
    monkeypatch.setattr(hooks.C, "repos", {}, raising=False)
    monkeypatch.setattr(hooks, "_loaded", False)
    hooks.load_plugins()
    assert hooks.GATE_BACKENDS["fake-local"].__name__ == "FakeLocal"


def test_req383_reserved_name():
    with pytest.raises(ValueError, match="gate backend shell is built in"):
        hooks.gate_backend("shell")


def test_req383_bad_name():
    with pytest.raises(ValueError, match="bad gate backend name 'Dagger!'"):
        hooks.gate_backend("Dagger!")


def test_req383_replaced_registration(monkeypatch):
    logs = []
    monkeypatch.setattr(hooks, "log", logs.append)

    @hooks.gate_backend("fake-local")
    class First:
        pass

    @hooks.gate_backend("fake-local")
    class Second:
        pass

    assert hooks.GATE_BACKENDS["fake-local"] is Second
    assert logs == ["gate: backend fake-local replaced"]


@pytest.mark.parametrize("value", ["make test", ("a",), [], ["a", 1], ["a"]])
def test_req384_argv_must_be_a_list(value):
    if value == ["a"]:
        assert check_argv(value) == ["a"]
    else:
        with pytest.raises(ValueError):
            check_argv(value)


@pytest.mark.parametrize("raw", [{"status": "green"}, None])
def test_req385_unknown_status(raw):
    assert read_result(raw, "") == Result("env")


def test_req385_unsafe_values_dropped(tmp_path, monkeypatch):
    logs = []
    monkeypatch.setattr(gatebackends, "log", logs.append)
    result = read_result(
        {
            "status": "fail",
            "steps": [{"name": "$(rm -rf /)", "status": "fail"}],
            "failed_tests": ["--help"],
            "junit": ["/etc/passwd"],
        },
        str(tmp_path),
    )
    assert result == Result("fail")
    assert logs == [
        f"gate: backend result: dropped {key}" for key in ("steps", "junit", "failed_tests")
    ]


def test_req385_unknown_keys_ignored():
    assert read_result({"status": "pass", "merge_now": True}, "") == Result("pass")


@pytest.mark.parametrize(
    "case",
    [
        "steps-count",
        "step-name",
        "step-status",
        "duration-negative",
        "duration-inf",
        "duration-nan",
        "duration-large",
        "cache-hit",
        "junit-count",
        "junit-symlink",
        "junit-no-report",
        "test-count",
        "test-id",
        "output",
        "fingerprint-chars",
        "fingerprint-length",
    ],
)
def test_req385_bounds(case, tmp_path, monkeypatch):
    logs = []
    monkeypatch.setattr(gatebackends, "log", logs.append)
    report = tmp_path / "reports"
    report.mkdir()
    xml = report / "junit.xml"
    xml.write_text("<testsuite/>", encoding="utf-8")
    step = {"name": "unit", "status": "pass", "duration_s": 10**6, "cache_hit": True}
    raw = {
        "status": "pass",
        "steps": [step],
        "junit": [str(xml)],
        "failed_tests": ["tests/a.py::test_a[x]"],
        "output": "ok",
        "extra_fingerprint": "a" * 128,
    }
    expected = Result(
        "pass",
        (Step("unit", "pass", 10**6, True),),
        (str(xml),),
        ("tests/a.py::test_a[x]",),
        "ok",
        "a" * 128,
    )
    report_dir = str(report)
    if case == "steps-count":
        raw["steps"] = [step] * 51
        expected = replace(expected, steps=expected.steps * 50)
        key = "steps"
    elif case in ("step-name", "step-status", "cache-hit"):
        field, value = {
            "step-name": ("name", "a" * 81),
            "step-status": ("status", "green"),
            "cache-hit": ("cache_hit", 1),
        }[case]
        step[field] = value
        expected = replace(expected, steps=())
        key = "steps"
    elif case.startswith("duration-"):
        step["duration_s"] = {
            "duration-negative": -1,
            "duration-inf": float("inf"),
            "duration-nan": float("nan"),
            "duration-large": 10**7,
        }[case]
        expected = replace(expected, steps=(Step("unit", "pass", None, True),))
        key = "steps"
    elif case == "junit-count":
        raw["junit"] = [str(xml)] * 17
        expected = replace(expected, junit=(str(xml),) * 16)
        key = "junit"
    elif case == "junit-symlink":
        outside = tmp_path / "outside.xml"
        outside.write_text("<testsuite/>", encoding="utf-8")
        link = report / "link.xml"
        link.symlink_to(outside)
        raw["junit"] = [str(link)]
        expected = replace(expected, junit=())
        key = "junit"
    elif case == "junit-no-report":
        report_dir = ""
        expected = replace(expected, junit=())
        key = "junit"
    elif case == "test-count":
        raw["failed_tests"] = [f"tests/a.py::test_{i}" for i in range(11)]
        expected = replace(expected, failed_tests=tuple(raw["failed_tests"][:10]))
        key = "failed_tests"
    elif case == "test-id":
        raw["failed_tests"] = ["a" * 201, "$(bad)"]
        expected = replace(expected, failed_tests=())
        key = "failed_tests"
    elif case == "output":
        raw["output"] = "prefix" + "x" * (70 * 1024)
        expected = replace(expected, output="x" * (64 * 1024))
        key = "output"
    else:
        raw["extra_fingerprint"] = "$(bad)" if case == "fingerprint-chars" else "a" * 129
        expected = replace(expected, extra_fingerprint="")
        key = "extra_fingerprint"
    assert read_result(raw, report_dir) == expected
    assert logs and set(logs) == {f"gate: backend result: dropped {key}"}


def _request(tmp_path, **kw):
    base = dict(
        repo="r", worktree=str(tmp_path), tree="", commit="", stage="attempt", selector="pytest",
        check="", setup="", changed=None, report_dir="", env={}, timeout_s=60.0, resources={},
        run_dir=str(tmp_path), options={},
    )  # fmt: skip
    return gatebackends.Request(**(base | kw))


def test_req386_shell_registered():
    from beads_orch.app import gitops  # noqa: F401

    assert hooks.GATE_BACKENDS["shell"] is gatebackends.ShellBackend


def test_req386_shell_argv(tmp_path, monkeypatch):
    from beads_orch.app import gitops

    monkeypatch.setattr(
        gitops.C,
        "gate_shell",
        ["bash", "-lc"],
        raising=False,
    )
    backend = gatebackends.ShellBackend({})
    assert backend.argv(_request(tmp_path)) == ["bash", "-lc", "pytest"]
    env: dict[str, str] = {}
    req = _request(tmp_path, setup="make dev", check="ruff check .", env=env)
    argv = backend.argv(req)
    assert argv == ["bash", "-lc", gate_adapter.gate_script("make dev", "pytest", "ruff check .")]
    assert "ORCH_GATE_STATUS" in env and env["ORCH_GATE_STATUS"].startswith(str(tmp_path))


def test_run_local_marks_an_expedited_gate(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from beads_orch import pool
    from beads_orch.app import gitops
    from beads_orch.platform import util

    monkeypatch.setattr(gitops.C, "gate_shell", ["bash", "-lc"], raising=False)
    mark = {"db": "app", "kind": "ticket", "id": "app-1", "since": "2026-11-06T11:30:00Z"}
    monkeypatch.setattr("beads_orch.store.state.load_state", lambda: {"expedited": [mark]})
    monkeypatch.setattr("beads_orch.app.state_text.load_state", lambda: {"expedited": [mark]})
    calls: list[tuple[str, bool]] = []
    real_need = pool.pool_need

    def recording_need(*args, **kw):
        calls.append((kw["ticket"], kw["expedited"]))
        return real_need(*args, **kw)

    monkeypatch.setattr(pool, "pool_need", recording_need)
    # no process starts in the unit tier: the gate command is stubbed, its argv is checked
    argvs: list[list[str]] = []

    def fake_sh(cmd, **kw):
        argvs.append(cmd)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(util, "sh", fake_sh)
    backend = gatebackends.ShellBackend({})
    for ticket in ("app-1.2", "app-2"):
        gatebackends.run_local(
            backend, _request(tmp_path), db="app", stage="attempt", ticket=ticket
        )
    assert calls == [("app-1.2", True), ("app-2", False)]
    assert len(argvs) == 2 and all(argv[:2] == ["bash", "-lc"] for argv in argvs)


@pytest.mark.parametrize(
    ("rc", "word", "output", "status", "step", "step_status"),
    [
        (0, "", "ok", "pass", "command", "pass"),
        (1, "setup", "boom", "env", "setup", "env"),
        (1, "check", "lint", "fail", "check", "fail"),
        (1, "", "FAILED tests/test_a.py::test_x - assert", "fail", "command", "fail"),
        (127, "", "nope", "env", "command", "env"),
    ],
)
def test_req386_shell_parse(tmp_path, monkeypatch, rc, word, output, status, step, step_status):
    from beads_orch.app import gitops

    monkeypatch.setattr(gitops.C, "gate_shell", ["bash", "-lc"], raising=False)
    flag = tmp_path / "status"
    flag.write_text(word)
    req = _request(tmp_path, setup="s", check="c", env={"ORCH_GATE_STATUS": str(flag)})
    raw = gatebackends.ShellBackend({}).parse(req, rc, output)
    result = read_result(raw, "")
    assert result.status == status
    assert [(s.name, s.status) for s in result.steps] == [(step, step_status)]
    if "FAILED" in output:
        assert result.failed_tests == ("tests/test_a.py::test_x",)
