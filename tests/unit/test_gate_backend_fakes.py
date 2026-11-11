"""Exercise the offline gate plugins without starting processes."""

from __future__ import annotations

import json
import sys
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest

from beads_orch.adapters.gatebackends import LocalBackend, RemoteBackend, Request
from beads_orch.platform import hooks

PLUGIN = Path(__file__).parents[1] / "fakes" / "gate_backends" / "fake_backends.py"


@pytest.fixture
def fake(monkeypatch):
    config = tomllib.loads(f"[plugins]\nfiles = [{json.dumps(str(PLUGIN))}]\n")
    monkeypatch.setattr(hooks.C, "plugins", config["plugins"], raising=False)
    monkeypatch.setattr(hooks.C, "home", PLUGIN.parent, raising=False)
    monkeypatch.setattr(hooks.C, "repos", {}, raising=False)
    monkeypatch.setattr(hooks, "GATE_BACKENDS", {})
    monkeypatch.setattr(hooks, "_loaded", False)
    hooks.load_plugins()
    return hooks.GATE_BACKENDS["fake-local"].argv.__globals__


@pytest.fixture
def request_data(tmp_path):
    return Request(
        repo="app",
        worktree=str(tmp_path),
        tree="tree-a",
        commit="commit-a",
        stage="base",
        selector="pytest tests/unit/test_x.py",
        check="",
        setup="",
        changed=("src/a.py",),
        report_dir=str(tmp_path / "reports"),
        env={},
        timeout_s=60,
        resources={},
        run_dir=str(tmp_path),
        options={},
        rerun_tests=("tests/x.py::t",),
    )


def recorded(method, request):
    return (
        method,
        request.stage,
        request.selector,
        request.changed,
        request.rerun_tests,
        request.report_dir,
    )


def test_plugin_loads_both_backend_names(fake):
    assert set(hooks.GATE_BACKENDS) == {"fake-local", "fake-remote"}
    assert issubclass(hooks.GATE_BACKENDS["fake-local"], LocalBackend)
    assert issubclass(hooks.GATE_BACKENDS["fake-remote"], RemoteBackend)
    assert fake["CALLS"] == []


@pytest.mark.parametrize("bad_argv", [False, True])
def test_local_argv(fake, request_data, bad_argv):
    options = {"bad_argv": bad_argv, "outcome": "fail"}
    backend = fake["FakeLocal"](options)
    argv = backend.argv(replace(request_data, options=options))
    if bad_argv:
        assert argv == "make test"
    else:
        assert isinstance(argv, list)
        assert argv[0] == sys.executable
        assert Path(argv[1]).is_absolute()
        assert Path(argv[1]) == PLUGIN.with_name("fake_gate.py")
        assert json.loads(argv[2]) == options
    assert fake["CALLS"] == [recorded("argv", request_data)]
    assert backend.definition == ()


@pytest.mark.parametrize("parse_error", [False, True])
def test_local_parse(fake, request_data, parse_error):
    backend = fake["FakeLocal"]({"parse_error": parse_error})
    result = {"status": "fail", "steps": [], "failed_tests": ["tests/x.py::t"]}
    output = '{"status": "pass"}\nprogress\n' + json.dumps(result) + "\n[]\nfinished\n"
    if parse_error:
        with pytest.raises(RuntimeError, match="fake parse error"):
            backend.parse(request_data, 1, output)
    else:
        assert backend.parse(request_data, 1, output) == result
    assert fake["CALLS"] == [recorded("parse", request_data)]


@pytest.mark.parametrize("name", ["FakeLocal", "FakeRemote"])
@pytest.mark.parametrize("reason", [None, "fake tool not found"])
def test_backend_availability(fake, name, reason):
    options = {} if reason is None else {"unavailable": reason}
    assert fake[name](options).available() == reason
    assert fake["CALLS"] == [("available", None, None, None, None, None)]


@pytest.mark.parametrize("name", ["FakeLocal", "FakeRemote"])
@pytest.mark.parametrize("options", [{}, {"fp": "definition-v2"}, {"fingerprint_error": True}])
def test_backend_fingerprint(fake, request_data, name, options):
    backend = fake[name](options)
    if options.get("fingerprint_error"):
        with pytest.raises(RuntimeError, match="fake fingerprint error"):
            backend.fingerprint(request_data)
    else:
        assert backend.fingerprint(request_data) == options.get("fp", "")
    assert fake["CALLS"] == [recorded("fingerprint", request_data)]


@pytest.mark.parametrize("options", [{}, {"outcome": "fail", "steps": [{"name": "unit"}]}])
def test_remote_submit_and_poll(fake, request_data, options):
    backend = fake["FakeRemote"](options)
    first = backend.submit(request_data)
    other_request = replace(request_data, commit="commit-b", stage="attempt")
    second = backend.submit(other_request)
    assert first != second
    assert fake["QUEUE"][first].commit == "commit-a"
    assert fake["QUEUE"][second].commit == "commit-b"
    assert backend.poll(first) == {
        "status": options.get("outcome", "pass"),
        "steps": options.get("steps", []),
    }
    assert backend.poll(second) is not None
    assert fake["CALLS"] == [
        recorded("submit", request_data),
        recorded("submit", other_request),
        recorded("poll", request_data),
        recorded("poll", other_request),
    ]


def test_remote_queued(fake, request_data):
    options = {"queued": True}
    backend = fake["FakeRemote"](options)
    handle = backend.submit(request_data)
    assert backend.poll(handle) is None
    options["queued"] = False
    assert backend.poll(handle) == {"status": "pass", "steps": []}
    assert fake["CALLS"] == [
        recorded("submit", request_data),
        recorded("poll", request_data),
        recorded("poll", request_data),
    ]


def test_remote_submit_error(fake, request_data):
    backend = fake["FakeRemote"]({"submit_error": True})
    with pytest.raises(RuntimeError, match="fake submit error"):
        backend.submit(request_data)
    assert fake["CALLS"] == [recorded("submit", request_data)]
    assert fake["QUEUE"] == {}


def test_reset_clears_calls_and_queue(fake, request_data):
    backend = fake["FakeRemote"]({})
    backend.poll(backend.submit(request_data))
    assert fake["CALLS"] and fake["QUEUE"]
    fake["reset"]()
    assert fake["CALLS"] == []
    assert fake["QUEUE"] == {}
