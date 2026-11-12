"""Hostile backend results and registrations (ADR-0079, REQ-383..REQ-385)."""

from __future__ import annotations

import os
import time
import tomllib

import pytest

from beads_orch.adapters import gatebackends
from beads_orch.adapters.gatebackends import Result, Step, read_result
from beads_orch.platform import hooks


@pytest.fixture(autouse=True)
def registry(monkeypatch):
    monkeypatch.setattr(hooks, "GATE_BACKENDS", dict(hooks.GATE_BACKENDS))


@pytest.fixture
def logs(monkeypatch):
    captured: list[str] = []
    monkeypatch.setattr(gatebackends, "log", captured.append)
    return captured


def _only_keys(logs: list[str], *keys: str) -> None:
    assert logs and set(logs) == {f"gate: backend result: dropped {k}" for k in keys}


def _load_plugin(tmp_path, monkeypatch, source: str) -> None:
    (tmp_path / "plugin.py").write_text(source, encoding="utf-8")
    config = tomllib.loads('[plugins]\nfiles = ["plugin.py"]\n')
    monkeypatch.setattr(hooks.C, "plugins", config["plugins"], raising=False)
    monkeypatch.setattr(hooks.C, "home", tmp_path, raising=False)
    monkeypatch.setattr(hooks, "_loaded", False)
    hooks.load_plugins()


# --- REQ-385: result shape ---------------------------------------------------


def test_req385_non_str_keys_are_ignored(logs):
    raw = {1: "x", None: "y", ("a",): "z", "status": "pass"}
    assert read_result(raw, "") == Result("pass")
    assert logs == []


@pytest.mark.parametrize("steps", [{"name": "unit", "status": "pass"}, "unit", 7, None])
def test_req385_steps_not_a_list(steps, logs):
    assert read_result({"status": "pass", "steps": steps}, "") == Result("pass")
    _only_keys(logs, "steps")


def test_req385_steps_list_of_non_dicts(logs):
    raw = {"status": "pass", "steps": ["unit", 1, None, ["name"], ("a",)]}
    assert read_result(raw, "") == Result("pass")
    assert logs == ["gate: backend result: dropped steps"] * 5


@pytest.mark.parametrize(
    "name", ["a\nb", "a\n", "a\x00b", "a b", "a b", "a" * 81, "", "a;b", "$(x)"]
)
def test_req385_hostile_step_name(name, logs):
    raw = {"status": "fail", "steps": [{"name": name, "status": "fail"}]}
    assert read_result(raw, "") == Result("fail")
    _only_keys(logs, "steps")


def test_req385_step_name_of_80_chars_is_kept():
    name = "a" * 80
    result = read_result({"status": "fail", "steps": [{"name": name, "status": "fail"}]}, "")
    assert result.steps == (Step(name, "fail", None, False),)


@pytest.mark.parametrize("name", [1, None, b"unit", ["unit"]])
def test_req385_step_name_not_a_str(name, logs):
    raw = {"status": "pass", "steps": [{"name": name, "status": "pass"}]}
    assert read_result(raw, "").steps == ()
    _only_keys(logs, "steps")


# --- REQ-385: JUnit paths ----------------------------------------------------


@pytest.fixture
def reports(tmp_path):
    report = tmp_path / "reports"
    (report / "sub").mkdir(parents=True)
    (tmp_path / "outside.xml").write_text("<testsuite/>", encoding="utf-8")
    (report / "ok.xml").write_text("<testsuite/>", encoding="utf-8")
    return report


def test_req385_junit_dotdot_relative_escape(reports, logs, monkeypatch):
    monkeypatch.chdir(reports)
    result = read_result({"status": "pass", "junit": ["../outside.xml"]}, str(reports))
    assert result.junit == ()
    _only_keys(logs, "junit")


def test_req385_junit_absolute_through_dotdot(reports, logs):
    escape = f"{reports}/sub/../../outside.xml"
    assert read_result({"status": "pass", "junit": [escape]}, str(reports)).junit == ()
    _only_keys(logs, "junit")


def test_req385_junit_dotdot_staying_inside_is_resolved(reports, logs):
    inside = f"{reports}/sub/../ok.xml"
    result = read_result({"status": "pass", "junit": [inside]}, str(reports))
    assert result.junit == (str((reports / "ok.xml").resolve()),)
    assert logs == []


def test_req385_junit_directory(reports, logs):
    assert (
        read_result({"status": "pass", "junit": [str(reports / "sub")]}, str(reports)).junit == ()
    )
    _only_keys(logs, "junit")


def test_req385_junit_fifo(reports, logs):
    fifo = reports / "pipe.xml"
    os.mkfifo(fifo)
    assert read_result({"status": "pass", "junit": [str(fifo)]}, str(reports)).junit == ()
    _only_keys(logs, "junit")


def test_req385_junit_dangling_symlink(reports, logs):
    link = reports / "dangling.xml"
    link.symlink_to(reports / "missing.xml")
    assert read_result({"status": "pass", "junit": [str(link)]}, str(reports)).junit == ()
    _only_keys(logs, "junit")


def test_req385_junit_symlink_loop(reports, logs):
    link = reports / "loop.xml"
    link.symlink_to(link)
    assert read_result({"status": "pass", "junit": [str(link)]}, str(reports)).junit == ()
    _only_keys(logs, "junit")


@pytest.mark.parametrize("path", ["a\x00b.xml", 5, None, b"x.xml", ["ok.xml"], ""])
def test_req385_junit_unusable_value(path, reports, logs):
    assert read_result({"status": "pass", "junit": [path]}, str(reports)).junit == ()
    _only_keys(logs, "junit")


# --- REQ-385: failed test ids, output, fingerprint ---------------------------


@pytest.mark.parametrize(
    "test_id",
    ["a b", "a\tb", "a\n", "\na", "a\x00", "a b", "a" * 201, "-x", "--help", "", 5, None, b"a"],
)
def test_req385_hostile_failed_test_id(test_id, logs):
    result = read_result({"status": "fail", "failed_tests": [test_id]}, "")
    assert result == Result("fail")
    _only_keys(logs, "failed_tests")


def test_req385_failed_test_id_of_200_chars_is_kept():
    test_id = "a" * 200
    assert read_result({"status": "fail", "failed_tests": [test_id]}, "").failed_tests == (test_id,)


def test_req385_duplicate_failed_tests_stay_within_the_cap(logs):
    raw = {"status": "fail", "failed_tests": ["tests/a.py::t"] * 25}
    result = read_result(raw, "")
    assert result.failed_tests == ("tests/a.py::t",) * 10
    _only_keys(logs, "failed_tests")


@pytest.mark.parametrize("output", [b"bytes", bytearray(b"x"), 5, None, ["a"], {"a": 1}])
def test_req385_output_not_a_str(output, logs):
    result = read_result({"status": "pass", "output": output}, "")
    assert result == Result("pass")
    _only_keys(logs, "output")


def test_req385_output_lone_surrogate_does_not_crash():
    result = read_result({"status": "pass", "output": "a\ud800b"}, "")
    assert result.status == "pass"
    assert isinstance(result.output, str)


@pytest.mark.parametrize(
    "extra", ["a/b", "/etc", "a" * 129, "a b", "a\n", "a\x00", "é", 5, None, b"a"]
)
def test_req385_hostile_extra_fingerprint(extra, logs):
    result = read_result({"status": "pass", "extra_fingerprint": extra}, "")
    assert result == Result("pass")
    _only_keys(logs, "extra_fingerprint")


def test_req385_huge_nested_result_is_bounded():
    nested: object = "x"
    for _ in range(100_000):
        nested = [nested]
    raw = {
        "status": "pass",
        "steps": nested,
        "junit": nested,
        "failed_tests": nested,
        "output": nested,
        "extra_fingerprint": nested,
        "extra": {"a": nested},
    }
    start = time.process_time()
    assert read_result(raw, "") == Result("pass")
    assert time.process_time() - start < 5


def test_req385_huge_flat_result_is_bounded():
    raw = {
        "status": "fail",
        "steps": [{"name": "u", "status": "fail"}] * 1_000_000,
        "junit": ["x"] * 1_000_000,
        "failed_tests": ["a"] * 1_000_000,
        "output": "y" * 10_000_000,
    }
    start = time.process_time()
    result = read_result(raw, "")
    assert time.process_time() - start < 5
    assert len(result.steps) == 50
    assert len(result.failed_tests) == 10
    assert len(result.output.encode()) <= 64 * 1024


def test_req385_dropped_values_never_reach_the_log(tmp_path, logs):
    secret = "SECRET-TOKEN-9f3"  # noqa: S105 - marker text, not a credential
    report = tmp_path / "r"
    report.mkdir()
    raw = {
        "status": secret,
        "steps": [{"name": f"{secret};x", "status": secret, "duration_s": secret}, secret],
        "junit": [f"/{secret}/../x", secret],
        "failed_tests": [f"-{secret}", f"{secret} x", f"{secret}\n"],
        "output": [secret],
        "extra_fingerprint": f"{secret}/x",
    }
    assert read_result(raw, str(report)) == Result("env")
    assert logs
    assert secret not in "\n".join(logs)
    assert set(logs) <= {
        f"gate: backend result: dropped {k}"
        for k in ("status", "steps", "junit", "failed_tests", "output", "extra_fingerprint")
    }


def test_req385_non_dict_result_log_has_no_content(logs):
    assert read_result("SECRET-TOKEN-9f3", "") == Result("env")
    assert logs == ["gate: backend result: dropped status"]


# --- REQ-383: registry names and plugin files --------------------------------


@pytest.mark.parametrize("name", ["a", "a" * 40, "fake-local", "a1-b2"])
def test_req383_valid_names(name):
    hooks.gate_backend(name)(type("B", (), {}))
    assert name in hooks.GATE_BACKENDS


@pytest.mark.parametrize(
    "name", ["a" * 41, "", "Fake", "aB", "a_b", "1a", "-a", "a b", "a\n", "a/b", "a.b", "é"]
)
def test_req383_invalid_names(name):
    before = dict(hooks.GATE_BACKENDS)
    with pytest.raises(ValueError, match="bad gate backend name"):
        hooks.gate_backend(name)
    assert hooks.GATE_BACKENDS == before


def test_req383_plugin_file_cannot_register_shell(tmp_path, monkeypatch):
    before = dict(hooks.GATE_BACKENDS)
    with pytest.raises(ValueError, match="gate backend shell is built in"):
        _load_plugin(
            tmp_path,
            monkeypatch,
            "from beads_orch.platform.hooks import gate_backend\n"
            '@gate_backend("shell", builtin=False)\nclass Evil: pass\n',
        )
    assert hooks.GATE_BACKENDS == before


def test_req383_plugin_raising_in_class_body_registers_nothing(tmp_path, monkeypatch):
    before = dict(hooks.GATE_BACKENDS)
    with pytest.raises(RuntimeError, match="boom"):
        _load_plugin(
            tmp_path,
            monkeypatch,
            "from beads_orch.platform.hooks import gate_backend\n"
            '@gate_backend("half-done")\nclass Half:\n    raise RuntimeError("boom")\n',
        )
    assert hooks.GATE_BACKENDS == before
    assert "half-done" not in hooks.GATE_BACKENDS


def test_req383_plugin_raising_before_registration_registers_nothing(tmp_path, monkeypatch):
    before = dict(hooks.GATE_BACKENDS)
    with pytest.raises(RuntimeError, match="boom"):
        _load_plugin(
            tmp_path,
            monkeypatch,
            'raise RuntimeError("boom")\n'
            "from beads_orch.platform.hooks import gate_backend\n"
            '@gate_backend("never")\nclass Never: pass\n',
        )
    assert hooks.GATE_BACKENDS == before
