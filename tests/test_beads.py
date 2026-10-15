from __future__ import annotations

import json
from datetime import date

from beads_orch import beads
from beads_orch.beads import bd_create, flaky_note, is_epic, open_descendants
from beads_orch.config import C


def test_prefix_is_exact_and_closed_ignored():
    issues = [
        {"id": "x.2.1", "status": "open"},
        {"id": "x.20", "status": "open"},
        {"id": "x.2.2", "status": "closed"},
    ]
    assert open_descendants("x.2", issues) == ["x.2.1"]


def test_grandchildren_count_and_result_sorted():
    issues = [
        {"id": "x.2.2.1", "status": "in_progress"},
        {"id": "x.2.1", "status": "blocked"},
    ]
    assert open_descendants("x.2", issues) == ["x.2.1", "x.2.2.1"]


def test_ticket_is_not_its_own_descendant():
    assert open_descendants("x.2", [{"id": "x.2", "status": "open"}]) == []


def test_no_hierarchy_empty_and_missing_id():
    assert open_descendants("x", [{"id": "abc", "status": "open"}]) == []
    assert open_descendants("x", []) == []
    assert open_descendants("x", [{"status": "open"}]) == []


def test_is_epic():
    assert is_epic({"issue_type": "epic"})
    assert is_epic({"type": "epic"})
    assert not is_epic({"issue_type": "task"})
    assert not is_epic({})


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
