from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from datetime import date

from beads_orch import beads
from beads_orch.beads import bd_create, flaky_note
from beads_orch.config import C

DB = "csaf-toolkit"
TITLE = f"Flaky tests in the {DB} gate"


def _load(ws):
    C.__init__()
    C.load(ws.sys / "orch.toml")


def _notes(ws, nid):
    return ws.issues(DB)[nid].get("notes", "")


def test_flaky_note_creates_the_ticket(workspace):
    ws = workspace()
    _load(ws)
    nid = flaky_note(DB, "x-1", "pytest -q", "boom")
    x = ws.issues(DB)[nid]
    assert x["title"] == TITLE
    assert x["priority"] == 3
    assert "backlog" in x["labels"]
    assert "bug" in (x.get("issue_type"), x.get("type"))
    assert x["description"].startswith("orch appends one entry per gate that failed")
    assert _notes(ws, nid).startswith(f"{date.today().isoformat()} x-1 pytest -q\n```\nboom\n```")


def test_flaky_note_names_tests_as_one_first_line(workspace, tmp_path, monkeypatch):
    ws = workspace()
    _load(ws)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    nid = flaky_note(DB, "x-1", "pytest", "boom", tests=["a", "b"])
    calls = [
        json.loads(x)["argv"]
        for x in log.read_text(encoding="utf-8").splitlines()
        if "--append-notes" in x
    ]
    (argv,) = calls
    assert argv[argv.index("--append-notes") + 1 :][0].startswith("a, b\n")
    assert len(argv) - argv.index("--append-notes") == 2  # exactly one element after the flag
    assert _notes(ws, nid) == f"a, b\n{date.today().isoformat()} x-1 pytest\n```\nboom\n```"
    nid2 = flaky_note(DB, "x-2", "pytest", "c")
    assert nid2 == nid and _notes(ws, nid).endswith(
        f"{date.today().isoformat()} x-2 pytest\n```\nc\n```"
    )


def test_flaky_note_reuses_the_ticket(workspace):
    ws = workspace()
    _load(ws)
    first = flaky_note(DB, "x-1", "pytest", "a")
    assert flaky_note(DB, "x-2", "pytest", "b") == first
    assert " x-1 " in _notes(ws, first) and " x-2 " in _notes(ws, first)
    assert len(beads.find_backlog(DB, TITLE)) == 1


def test_flaky_note_ignores_unlabelled_and_closed(workspace):
    ws = workspace()
    _load(ws)
    plain = bd_create(DB, TITLE, "d", [])
    closed = bd_create(DB, TITLE, "d", ["backlog"])
    beads.bd(DB, "close", closed)
    nid = flaky_note(DB, "x-1", "pytest", "a")
    assert nid not in (plain, closed)
    assert _notes(ws, plain) == "" and _notes(ws, closed) == ""


def test_flaky_note_uses_the_lowest_id(workspace, monkeypatch):
    ws = workspace()
    _load(ws)
    a = bd_create(DB, TITLE, "d", ["backlog"])
    b = bd_create(DB, TITLE, "d", ["backlog"])
    low = sorted([a, b])[0]
    assert flaky_note(DB, "x-1", "pytest", "a") == low
    assert _notes(ws, low) and not _notes(ws, max(a, b))


def _creates(log):
    rows = [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]
    return [a for a in rows if a[:1] == ["create"]]


def test_req247_refused_parent_falls_back(workspace, monkeypatch, capsys, tmp_path):
    ws = workspace()
    _load(ws)
    parent = bd_create(DB, "parent", "d", [], itype="epic")
    fallback = bd_create(DB, "fallback", "d", [], itype="epic")
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    monkeypatch.setenv("FAKE_BD_FAIL", f"--parent {parent}")
    child, below = beads.create_child(DB, "child title", "d", [], 2, parent, "task", fallback)
    first, second = _creates(log)
    assert first[first.index("--parent") + 1] == parent and "--no-inherit-labels" in first
    assert second[second.index("--parent") + 1] == fallback
    assert "--no-inherit-labels" not in second
    assert not below
    assert child.startswith(fallback + ".")
    assert any(
        dep.get("id") == parent and dep.get("dependency_type") == "related"
        for dep in beads.issue(DB, child).get("dependencies", [])
    )
    assert f'{parent}: child "child title" not created below {parent}:' in capsys.readouterr().out


def test_req247_child_below_parent(workspace):
    ws = workspace()
    _load(ws)
    parent = bd_create(DB, "parent", "d", [], itype="epic")
    child, below = beads.create_child(DB, "child title", "d", [], 2, parent, "task", None)
    assert below
    assert child.startswith(parent + ".")


def test_req247_top_level_fallback_is_related(workspace, monkeypatch, tmp_path):
    ws = workspace()
    _load(ws)
    parent = bd_create(DB, "parent", "d", [], itype="epic")
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    monkeypatch.setenv("FAKE_BD_FAIL", f"--parent {parent}")
    child, below = beads.create_child(DB, "child title", "d", [], 2, parent, "task", None)
    assert not below and "." not in child
    (_, second) = _creates(log)
    assert "--parent" not in second and "--no-inherit-labels" not in second
    assert any(
        dep.get("id") == parent and dep.get("dependency_type") == "related"
        for dep in beads.issue(DB, child).get("dependencies", [])
    )


def test_create_child_fallback_create_failure_raises(workspace, monkeypatch):
    _load(workspace())
    parent = bd_create(DB, "parent", "d", [], itype="epic")
    monkeypatch.setenv("FAKE_BD_FAIL", "child title")
    import pytest

    with pytest.raises(subprocess.SubprocessError):
        beads.create_child(DB, "child title", "d", [], 2, parent, "task", None)


def test_flaky_note_keeps_the_last_2000_characters(workspace):
    ws = workspace()
    _load(ws)
    tail = "a" * 3000 + "b" * 2000
    nid = flaky_note(DB, "x-1", "pytest", tail)
    assert _notes(ws, nid).endswith("\n```\n" + "b" * 2000 + "\n```")
    assert "a" not in _notes(ws, nid).split("```\n", 1)[1]


def test_flaky_note_stores_hostile_tails_verbatim(workspace, tmp_path, monkeypatch):
    ws = workspace()
    _load(ws)
    monkeypatch.chdir(tmp_path)
    tail = "--db=/tmp/x\n$(touch pwned)\n-rf\n```"
    nid = flaky_note(DB, "x-1", "pytest", tail)
    assert _notes(ws, nid).endswith(f"\n```\n{tail}\n```")
    assert not (tmp_path / "pwned").exists()
    assert not (ws.root / DB / "pwned").exists()


WRAPPER = """#!{python}
import os, sys, time
log = os.environ["BD_LOG"]
with open(log, "a") as f:
    f.write("start " + os.environ["BEADS_DIR"] + "\\n")
first = not os.path.exists(log + ".first")
if first:
    open(log + ".first", "w").close()
    deadline = time.time() + 5  # a second start shows an overlap; the bound only ends the wait
    while time.time() < deadline and open(log).read().count("start") < 2:
        time.sleep(0.02)
with open(log, "a") as f:
    f.write("end " + os.environ["BEADS_DIR"] + "\\n")
"""


def _wrapper_events(tmp_path, monkeypatch, dbs):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True)
    wrapper = bin_dir / "bd"
    wrapper.write_text(WRAPPER.format(python=sys.executable))
    wrapper.chmod(0o755)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("BD_LOG", str(log))
    threads = [threading.Thread(target=beads.bd, args=(db, "list")) for db in dbs]
    for t in threads:
        t.start()
        while not log.exists():  # the first call is open before the second thread starts
            time.sleep(0.01)
    for t in threads:
        t.join()
    return [line.split()[0] for line in log.read_text().splitlines()]


def test_req270_two_jobs_write_one_database(workspace, tmp_path, monkeypatch):
    _load(workspace())
    one_db = _wrapper_events(tmp_path / "same", monkeypatch, [DB, DB])
    assert one_db == ["start", "end", "start", "end"]
    two_dbs = _wrapper_events(tmp_path / "other", monkeypatch, [DB, "csaf-pipeline"])
    assert two_dbs == ["start", "start", "end", "end"]
