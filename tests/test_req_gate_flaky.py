"""REQ-51, REQ-52: flaky gate reporting cannot change the verdict and is data in an orch ticket.

Flow cases run the real `orch` against the fakes with a gate that fails on its first call only
(`<tmp>/once` lives outside the worktree) and `gate_rerun = "true"`; plugin hooks are loaded from
`orch.toml`. The fake `bd` call log (`FAKE_BD_LOG`) and forced failure (`FAKE_BD_FAIL`) are
inherited by the `orch` subprocess through the environment.

REQ-52 (e), the `orch backlog` deduplication, needs no new test: the unchanged tests of
`orch backlog` in tests/test_agentcli.py and tests/test_flow.py cover it.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date

import pytest

from beads_orch import beads
from beads_orch.beads import bd_create, flaky_note
from beads_orch.config import C

e2e = pytest.mark.e2e
POSIX = pytest.mark.skipif(sys.platform == "win32", reason="POSIX only")

DB = "csaf-toolkit"
TITLE = f"Flaky tests in the {DB} gate"

HOOKS = """
import json
from pathlib import Path
from beads_orch.hooks import on

OUT = Path(__file__).with_name("seen.jsonl")

@on("gate_flaky")
def raises(db, ticket, command, output, **kw):
    raise RuntimeError("handler boom")

@on("gate_flaky")
def returns_false(**kw):
    return False

@on("gate_flaky")
def returns_fail(**kw):
    return "fail"

@on("gate_flaky")
def records(**kw):
    with open(OUT, "a", encoding="utf-8") as f:
        f.write(json.dumps({"keys": sorted(kw), "db": kw["db"], "id": kw["ticket"]["id"],
                            "command": kw["command"], "output": kw["output"], "tests": kw["tests"]}) + "\\n")
"""


def _once_fail(tmp_path, name="once", prefix=""):
    return f"{prefix}test -f {tmp_path}/{name} || {{ touch {tmp_path}/{name}; exit 1; }}"


def _set_toolkit_keys(ws, keys):
    path = ws.root / "sys" / "orch.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            'require_approval = true\ntest_command = "true"',
            "require_approval = true\n" + keys,
        ),
        encoding="utf-8",
    )


def _docs_ticket(ws, test_line):
    """A docs ticket titled like the one the fake agent knows how to implement."""
    return ws.bd(
        DB,
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "-d",
        f"TEST: {test_line}",
        "-p",
        "1",
    )["id"]


def _flaky_workspace(workspace, plugin=False):
    ws = workspace(plugin_files=["plugins/hooks.py"] if plugin else [])
    if plugin:
        (ws.sys / "plugins").mkdir()
        (ws.sys / "plugins" / "hooks.py").write_text(HOOKS)
    _set_toolkit_keys(ws, 'test_command = "true"\ngate_rerun = "true"')
    return ws


def _passed(ws, tid):
    i = ws.issues(DB)[tid]
    return "ready-to-merge" in i["labels"] and i["status"] != "closed"


def _committed(ws, tid):
    branch = subprocess.run(
        ["git", "branch", "--list", f"*{tid}*"],
        cwd=ws.root / DB,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()[-1]
    log = subprocess.run(
        ["git", "log", "--oneline", "develop.." + branch],
        cwd=ws.root / DB,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return bool(log.strip())


def _flaky_tickets(ws):
    return [x for x in ws.issues(DB).values() if x["title"] == TITLE]


def _bd_log(path):
    return [json.loads(line)["argv"] for line in path.read_text(encoding="utf-8").splitlines()]


def _note_calls(path):
    return [a for a in _bd_log(path) if a[:1] == ["update"] and "--append-notes" in a]


# ------------------------------------------------------------------ REQ-51


@e2e
def test_req51_a_raising_handler_is_logged_and_ticket_passes(workspace, tmp_path):
    ws = _flaky_workspace(workspace, plugin=True)
    tid = _docs_ticket(ws, _once_fail(tmp_path))
    out = ws.orch("run", "--once")
    assert "hook raises for gate_flaky failed" in out and "handler boom" in out
    assert "gate flaky: names not found (" in out
    assert _passed(ws, tid) and _committed(ws, tid)
    assert len(_flaky_tickets(ws)) == 1  # the note is still recorded after the raise


@e2e
def test_req51_b_handlers_returning_false_or_fail_do_not_change_the_verdict(workspace, tmp_path):
    ws = _flaky_workspace(workspace, plugin=True)
    tid = _docs_ticket(ws, _once_fail(tmp_path))
    ws.orch("run", "--once")
    assert _passed(ws, tid) and _committed(ws, tid)
    st = json.loads((ws.sys / ".orchestra" / "state.json").read_text())["tickets"][f"{DB}:{tid}"]
    assert st["attempts"] == 0
    assert (ws.sys / "plugins" / "seen.jsonl").exists()  # later handlers still ran


@e2e
def test_req51_c_failing_note_update_is_logged_and_ticket_passes(workspace, tmp_path, monkeypatch):
    ws = _flaky_workspace(workspace)
    monkeypatch.setenv("FAKE_BD_FAIL", "--append-notes")
    tid = _docs_ticket(ws, _once_fail(tmp_path))
    out = ws.orch("run", "--once")
    assert f"{tid}: could not record flaky gate:" in out
    assert _passed(ws, tid) and _committed(ws, tid)
    assert all(not x.get("notes") for x in _flaky_tickets(ws))


@e2e
def test_req51_d_handler_receives_exactly_five_keywords(workspace, tmp_path):
    ws = _flaky_workspace(workspace, plugin=True)
    tid = _docs_ticket(ws, _once_fail(tmp_path, prefix="echo first-run-output; "))
    ws.orch("run", "--once")
    seen = [json.loads(x) for x in (ws.sys / "plugins" / "seen.jsonl").read_text().splitlines()]
    assert len(seen) == 1
    assert seen[0]["keys"] == ["command", "db", "output", "tests", "ticket"]
    assert seen[0]["tests"] == []
    assert seen[0]["db"] == DB and seen[0]["id"] == tid
    assert seen[0]["command"] == _once_fail(tmp_path, prefix="echo first-run-output; ")
    assert "first-run-output" in seen[0]["output"]


@e2e
def test_req51_e_flaky_test_named_in_the_log_and_the_note(workspace, tmp_path, monkeypatch):
    ws = _flaky_workspace(workspace, plugin=True)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    named = "tests/test_strategies.py::test_claude_code_req66_fast"
    prefix = f"echo 'FAILED {named} - boom'; "
    tid = _docs_ticket(ws, _once_fail(tmp_path, prefix=prefix))
    out = ws.orch("run", "--once")
    assert f"{tid}: gate flaky: {named} (" in out
    assert _passed(ws, tid)
    (call,) = _note_calls(log)
    assert call[3].split("\n", 1)[0] == named
    seen = [json.loads(x) for x in (ws.sys / "plugins" / "seen.jsonl").read_text().splitlines()]
    assert seen[0]["tests"] == [named]


@e2e
def test_req51_f_no_summary_lines_log_names_not_found_and_empty_tests(workspace, tmp_path):
    ws = _flaky_workspace(workspace, plugin=True)
    cmd = _once_fail(tmp_path, prefix="echo plain output without summary; ")
    tid = _docs_ticket(ws, cmd)
    out = ws.orch("run", "--once")
    assert f"{tid}: gate flaky: names not found ({cmd})" in out
    assert _passed(ws, tid)
    seen = [json.loads(x) for x in (ws.sys / "plugins" / "seen.jsonl").read_text().splitlines()]
    assert seen[0]["tests"] == []


OLD_STYLE_HOOK = """
from beads_orch.hooks import on

@on("gate_flaky")
def old_style(db, ticket, command, output):
    pass
"""


@e2e
def test_req51_g_handler_without_tests_keyword_raises_typeerror_loop_goes_on(workspace, tmp_path):
    ws = workspace(plugin_files=["plugins/hooks.py"])
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "hooks.py").write_text(OLD_STYLE_HOOK)
    _set_toolkit_keys(ws, 'test_command = "true"\ngate_rerun = "true"')
    t1 = _docs_ticket(ws, _once_fail(tmp_path, "one"))
    t2 = _docs_ticket(ws, _once_fail(tmp_path, "two"))
    out = ws.orch("run", "--once")
    assert "hook old_style for gate_flaky failed" in out and "TypeError" in out
    ws.orch("run", "--once")
    assert _passed(ws, t1) and _committed(ws, t1)
    assert _passed(ws, t2) and _committed(ws, t2)  # the next ticket was dispatched


# ------------------------------------------------------------------ REQ-52


@POSIX
@e2e
def test_req52_a_hostile_output_is_one_argv_element(workspace, tmp_path, monkeypatch):
    ws = _flaky_workspace(workspace)
    hostile = tmp_path / "hostile.txt"
    lines = ["--db=/tmp/x", "$(touch pwned)", "-rf", "```"]
    hostile.write_text("\n".join(lines) + "\n")
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    tid = _docs_ticket(ws, _once_fail(tmp_path, prefix=f"cat {hostile}; "))
    ws.orch("run", "--once")
    assert _passed(ws, tid)
    calls = _note_calls(log)
    assert len(calls) == 1
    argv = calls[0]
    assert len(argv) == 4 and argv[2] == "--append-notes"
    assert argv[1] in ws.issues(DB) and ws.issues(DB)[argv[1]]["title"] == TITLE
    assert tid in argv[3] and "\n".join(lines) in argv[3]
    assert ws.issues(DB)[argv[1]]["notes"] == argv[3]
    assert not list(tmp_path.rglob("pwned"))


def test_req52_b_flaky_note_keeps_the_last_2000(workspace, tmp_path, monkeypatch):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    tail = "a" * 3000 + "".join(str(n % 10) for n in range(2000))
    assert len(tail) == 5000
    nid = flaky_note(DB, "x-1", "pytest", tail)
    (call,) = _note_calls(log)
    assert call[3].endswith("\n```\n" + tail[-2000:] + "\n```")
    assert "a" not in call[3].split("```\n", 1)[1]
    assert ws.issues(DB)[nid]["notes"] == call[3]


@POSIX
@e2e
def test_req52_b_flow_five_thousand_characters_keep_the_last_2000(workspace, tmp_path, monkeypatch):
    ws = _flaky_workspace(workspace)
    long = tmp_path / "long.txt"
    text = "a" * 3000 + "".join(str(n % 10) for n in range(2000))
    long.write_text(text)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    tid = _docs_ticket(ws, _once_fail(tmp_path, prefix=f"cat {long}; "))
    ws.orch("run", "--once")
    assert _passed(ws, tid)
    (call,) = _note_calls(log)
    fenced = call[3].split("```\n", 1)[1].rsplit("\n```", 1)[0]
    assert fenced == text[-2000:]


@e2e
def test_req52_c_two_tickets_share_one_open_flaky_ticket(workspace, tmp_path):
    ws = _flaky_workspace(workspace)
    t1 = _docs_ticket(ws, _once_fail(tmp_path, "one"))
    t2 = _docs_ticket(ws, _once_fail(tmp_path, "two"))
    ws.orch("run", "--once")
    ws.orch("run", "--once")
    assert _passed(ws, t1) and _passed(ws, t2)
    flaky = _flaky_tickets(ws)
    assert len(flaky) == 1 and flaky[0]["status"] != "closed"
    assert t1 in flaky[0]["notes"] and t2 in flaky[0]["notes"]


def test_req52_d_unlabelled_and_closed_tickets_are_not_used(workspace):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    plain = bd_create(DB, TITLE, "d", [])
    closed = bd_create(DB, TITLE, "d", ["backlog"])
    beads.bd(DB, "close", closed)
    assert beads.find_backlog(DB, TITLE) == []
    nid = flaky_note(DB, "x-1", "pytest", "a")
    assert nid not in (plain, closed)
    issues = ws.issues(DB)
    assert "backlog" in issues[nid]["labels"] and issues[nid]["status"] != "closed"
    assert not issues[plain].get("notes") and not issues[closed].get("notes")


@POSIX
@e2e
def test_req52_f_option_like_ids_never_lead_the_note_or_reach_argv(
    workspace, tmp_path, monkeypatch
):
    ws = _flaky_workspace(workspace)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    prefix = "printf 'FAILED --help\\nFAILED -x\\nFAILED tests/a.py::t\\n'; "
    tid = _docs_ticket(ws, _once_fail(tmp_path, prefix=prefix))
    ws.orch("run", "--once")
    assert _passed(ws, tid)
    (call,) = _note_calls(log)
    note = call[3]
    first = note.split("\n", 1)[0]
    assert note.startswith("tests/a.py::t")
    assert "--help" not in first and "-x" not in first
    assert not any(a.startswith("--help") for a in _bd_log(log) for a in a)


@e2e
def test_req52_g_no_summary_lines_note_starts_with_the_iso_date(workspace, tmp_path, monkeypatch):
    ws = _flaky_workspace(workspace)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    tid = _docs_ticket(ws, _once_fail(tmp_path, prefix="echo no summary here; "))
    ws.orch("run", "--once")
    assert _passed(ws, tid)
    (call,) = _note_calls(log)
    assert call[3].startswith(date.today().isoformat() + f" {tid} ")
