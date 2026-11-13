"""Offline coverage for the ADR-0007 agent callback command."""

from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.app.cli import agent as agentcli
from beads_orch.app.cli import main, parser
from tests.cli_modules import patch_cli


def test_tty_requires_status(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ORCH_AGENT_CONFIG", "unused")
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    with pytest.raises(SystemExit) as e:
        agentcli.main(["result"])
    assert e.value.code == 2
    assert capsys.readouterr().err.strip() == (
        "orch-agent result: --status is required, or pipe a JSON object on stdin"
    )
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("error", [FileNotFoundError("git"), OSError("unavailable")])
def test_git_failure_falls_back_to_cwd(tmp_path, monkeypatch, error):
    def fail(*args, **kwargs):
        assert args == ("rev-parse", "--show-toplevel")
        assert kwargs == {"cwd": tmp_path, "check": False}
        raise error

    monkeypatch.setattr(agentcli.util, "git", fail)
    assert agentcli.result_target(tmp_path, {}) == tmp_path / ".orch-result.json"


@pytest.mark.parametrize("failure", ["serialize", "write", "replace"])
def test_atomic_write_failure_cleans_temp(tmp_path, monkeypatch, failure):
    target = tmp_path / ".orch-result.json"
    target.write_bytes(b"previous")
    obj = {"status": "done"}

    def fail(*args, **kwargs):
        raise OSError("failed")

    if failure == "serialize":
        obj["bad"] = object()
    elif failure == "write":

        class BrokenFile(io.StringIO):
            def write(self, value):
                raise OSError("failed")

        original = os.fdopen

        def broken_fdopen(fd, *args, **kwargs):
            original(fd, *args, **kwargs).close()
            return BrokenFile()

        monkeypatch.setattr(agentcli.os, "fdopen", broken_fdopen)
    else:
        monkeypatch.setattr(agentcli.os, "replace", fail)
    with pytest.raises((TypeError, OSError)):
        agentcli.write_result(obj, target)
    assert target.read_bytes() == b"previous"
    assert not list(tmp_path.glob("*.tmp"))


def test_delegation_load_order_and_shared_arguments(monkeypatch):
    monkeypatch.setenv("ORCH_AGENT_CONFIG", "explicit.toml")
    events = []
    monkeypatch.setattr(
        agentcli.C, "load", lambda path, machine=True: events.append(("config", path))
    )
    monkeypatch.setattr(agentcli.hooks, "load_plugins", lambda: events.append("plugins"))
    for sub, flags in [
        ("ask", ["--blocks", "id", "--question", "question"]),
        ("backlog", ["--title", "finding"]),
    ]:
        patch_cli(monkeypatch, f"cmd_{sub}", lambda a: events.append(a))
        agentcli.main([sub, *flags])
        assert events[:2] == [("config", Path("explicit.toml")), "plugins"]
        agent_args = vars(events[2])
        orch_args = vars(parser.build_parser().parse_args([sub, *flags]))
        orch_args.pop("f")
        orch_args.pop("config")
        assert agent_args == orch_args
        events.clear()


def test_json_error_excerpt_is_bounded():
    doc = " " * 100 + "!" + " " * 100
    with pytest.raises(json.JSONDecodeError) as exc:
        json.loads(doc)
    assert agentcli.json_error(exc.value) == (
        "Expecting value (line 1 column 101): " + repr(doc[80:120])
    )


# ---- ADR-0008: free text on stdin -------------------------------------------------------------


def test_unknown_keys_are_sorted_and_cut(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ORCH_AGENT_CONFIG", "unused")
    big = "k" * 100
    data = json.dumps({"question": "q", big: 1, "a": 2}).encode()
    monkeypatch.setattr(
        sys, "stdin", SimpleNamespace(isatty=lambda: False, buffer=io.BytesIO(data))
    )
    with pytest.raises(SystemExit):
        agentcli.main(["ask", "--blocks", "x"])
    err = capsys.readouterr().err
    assert f"unknown key(s) on stdin: 'a', {repr(big)[:40]}; allowed:" in err
    assert big not in err


@pytest.mark.parametrize("sub", [["ask", "--blocks", "x"], ["backlog"]])
def test_tty_without_required_option(tmp_path, monkeypatch, capsys, sub):
    monkeypatch.setenv("ORCH_AGENT_CONFIG", "unused")
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    with pytest.raises(SystemExit) as e:
        agentcli.main(sub)
    flag = "--question" if sub[0] == "ask" else "--title"
    assert e.value.code == 2
    assert capsys.readouterr().err.strip() == (
        f"orch-agent {sub[0]}: {flag} is required, or pipe a JSON object on stdin"
    )


def test_missing_stdin_is_refused(monkeypatch, capsys):
    monkeypatch.setenv("ORCH_AGENT_CONFIG", "unused")
    monkeypatch.setattr(sys, "stdin", None)
    with pytest.raises(SystemExit) as e:
        agentcli.main(["backlog"])
    assert e.value.code == 2
    assert "--title is required" in capsys.readouterr().err


@pytest.mark.parametrize(("sub", "flag"), [("ask", "--question"), ("backlog", "--title")])
def test_orch_commands_still_require_free_text(monkeypatch, capsys, sub, flag):
    class Boom:
        def isatty(self):
            raise AssertionError("stdin touched")

    monkeypatch.setattr(sys, "stdin", Boom())
    args = [sub, "--blocks", "x"] if sub == "ask" else [sub]
    with pytest.raises(SystemExit) as e:
        main.main(args)
    assert e.value.code == 2
    assert flag in capsys.readouterr().err


@pytest.mark.parametrize("bad", ['"a"', "1", '["a", 2]'])
def test_req17_h_depends_on(tmp_path, monkeypatch, capsys, bad):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ORCH_AGENT_CONFIG", "unused")
    monkeypatch.setattr(agentcli, "result_target", lambda cwd, *a: tmp_path / ".orch-result.json")

    def run(text):
        data = text.encode()
        monkeypatch.setattr(
            sys, "stdin", SimpleNamespace(isatty=lambda: False, buffer=io.BytesIO(data))
        )
        agentcli.main(["result"])

    target = tmp_path / ".orch-result.json"
    run('{"status":"done","depends_on":["a","b"]}')
    assert json.loads(target.read_text()) == {"status": "done", "depends_on": ["a", "b"]}
    target.write_bytes(b"previous")
    with pytest.raises(SystemExit) as e:
        run('{"status":"done","depends_on":' + bad + "}")
    assert e.value.code == 2
    assert '"depends_on" must be a list of strings' in capsys.readouterr().err
    assert target.read_bytes() == b"previous"


def test_write_result_crash_before_replace_keeps_old_file_valid(tmp_path, monkeypatch):
    target = tmp_path / ".orch-result.json"
    target.write_text(json.dumps({"status": "old"}))

    def crash(src, dst):
        raise KeyboardInterrupt

    monkeypatch.setattr(agentcli.os, "replace", crash)
    with pytest.raises(KeyboardInterrupt):
        agentcli.write_result({"status": "done"}, target)
    assert json.loads(target.read_text()) == {"status": "old"}
    assert [e.name for e in tmp_path.iterdir()] == [".orch-result.json"]


@pytest.mark.skipif(os.name == "nt", reason="symlinks")
def test_write_result_does_not_follow_symlink_at_target_or_temp_names(tmp_path):
    outside = tmp_path / "outside"
    outside.write_text("secret")
    d = tmp_path / "d"
    d.mkdir()
    (d / ".orch-result.json.tmp").symlink_to(outside)
    (d / ".orch-result.json").symlink_to(outside)
    agentcli.write_result({"status": "done"}, d / ".orch-result.json")
    assert outside.read_text() == "secret"
    assert json.loads((d / ".orch-result.json").read_text()) == {"status": "done"}
