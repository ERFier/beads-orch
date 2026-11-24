from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from datetime import date
from types import SimpleNamespace

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.adapters.beads.bd import bd_create, flaky_note
from beads_orch.platform.config import C
from tests.conftest import install_blocked_close_refuser

pytestmark = pytest.mark.component("ops")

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
    assert x["description"].startswith("orch rewrites the notes as a per-test summary")
    today = date.today().isoformat()
    assert f"- pytest -q: 1x, first {today} x-1, last {today} x-1" in _notes(ws, nid)
    assert _notes(ws, nid).endswith(f"Newest output ({today} x-1):\n```\nboom\n```")


def test_flaky_note_names_tests_as_one_first_line(workspace, tmp_path, monkeypatch):
    ws = workspace()
    _load(ws)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    nid = flaky_note(DB, "x-1", "pytest", "boom", tests=["a", "b"])
    calls = [
        json.loads(x)["argv"]
        for x in log.read_text(encoding="utf-8").splitlines()
        if "--notes" in x and '"update"' in x
    ]
    (argv,) = calls
    assert len(argv) - argv.index("--notes") == 2  # exactly one element after the flag
    today = date.today().isoformat()
    assert argv[argv.index("--notes") + 1] == _notes(ws, nid)
    assert f"- a: 1x, first {today} x-1, last {today} x-1\n- b: 1x" in _notes(ws, nid)
    assert _notes(ws, nid).endswith(f"Newest output ({today} x-1):\n```\nboom\n```")
    nid2 = flaky_note(DB, "x-2", "pytest", "c")
    assert nid2 == nid and _notes(ws, nid).endswith(f"Newest output ({today} x-2):\n```\nc\n```")
    assert f"- pytest: 1x, first {today} x-2, last {today} x-2" in _notes(ws, nid)


def test_flaky_note_reuses_the_ticket(workspace):
    ws = workspace()
    _load(ws)
    first = flaky_note(DB, "x-1", "pytest", "a")
    assert flaky_note(DB, "x-2", "pytest", "b") == first
    assert " x-1" in _notes(ws, first) and " x-2" in _notes(ws, first)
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
    assert "- pytest: 1x" in _notes(ws, nid)


def test_flaky_note_stores_hostile_tails_verbatim(workspace, tmp_path, monkeypatch):
    ws = workspace()
    _load(ws)
    monkeypatch.chdir(tmp_path)
    tail = "--db=/tmp/x\n$(touch pwned)\n-rf\n```"
    nid = flaky_note(DB, "x-1", "pytest", tail)
    assert _notes(ws, nid).endswith(f"\n````\n{tail}\n````")  # fence longer than the tail's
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


def _next_call_proceeds(*args):
    done = []
    t = threading.Thread(target=lambda: done.append(beads.bd(DB, *args)))
    t.start()
    t.join(10)
    assert not t.is_alive(), "the database lock was not released"
    return done[0]


def test_req270_failed_bd_call_releases_the_database_lock(workspace, monkeypatch):
    ws = workspace()
    _load(ws)
    tid = ws.bd(DB, "create", "Task")["id"]
    with monkeypatch.context() as m:  # non-zero exit with check=True
        m.setenv("FAKE_BD_FAIL", "show")
        try:
            beads.bd(DB, "show", tid)
        except subprocess.CalledProcessError:
            pass
        else:
            raise AssertionError("the failing call did not raise")
    assert tid in _next_call_proceeds("show", tid)
    real = beads.sh

    def timeout(*args, **kw):
        raise subprocess.TimeoutExpired(args[0], 1)

    monkeypatch.setattr(beads, "sh", timeout)
    try:
        beads.bd(DB, "show", tid)
    except subprocess.TimeoutExpired:
        pass
    else:
        raise AssertionError("the timed-out call did not raise")
    monkeypatch.setattr(beads, "sh", real)
    assert tid in _next_call_proceeds("show", tid)


def _ask_args(tid, **kw):
    return SimpleNamespace(
        db=DB, blocks=tid, question="Which one?", context="", option=[], suggest=None,
        answerer="human", **kw,
    )  # fmt: skip


def _ask_with_loop_release(ws, monkeypatch, *, loop_before_claim: bool):
    """Run `cmd_ask` with the loop's release between the flag set and the claim."""
    from beads_orch.app import questions as app_questions
    from beads_orch.app.cli import questions
    from beads_orch.services.questions import QuestionRouter
    from beads_orch.store.questions import question_from

    sent: list[str] = []
    monkeypatch.setattr(
        "beads_orch.app.cli.approve.notify_event", lambda name, text, **k: sent.append(text)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.notify_event", lambda name, text, **k: sent.append(text)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.notify_event", lambda name, text, **k: sent.append(text)
    )
    tid = ws.bd(DB, "create", "Worker task")["id"]
    real = QuestionRouter.complete

    def complete(self, q, blocked=None):
        done = real(self, q, blocked)
        if loop_before_claim:  # the loop reads the flag the ask set and releases it
            app_questions.router().release([question_from({**q.stored(), "notify_deferred": True})])
        return done

    monkeypatch.setattr(QuestionRouter, "complete", complete)
    questions.cmd_ask(_ask_args(tid))
    if not loop_before_claim:  # the loop's next pass holds a copy read before the ask claimed
        (path,) = C.qdir.glob("*.json")
        q = json.loads(path.read_text(encoding="utf-8"))
        app_questions.router().release([question_from({**q, "notify_deferred": True})])
    (path,) = C.qdir.glob("*.json")
    return sent, json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("loop_first", [True, False])
def test_req270_ask_and_loop_notify_a_question_once(workspace, monkeypatch, loop_first):
    ws = workspace()
    _load(ws)
    sent, q = _ask_with_loop_release(ws, monkeypatch, loop_before_claim=loop_first)
    assert len(sent) == 1 and "Which one?" in sent[0]
    assert q["notify_deferred"] is False


def test_req270_question_answered_before_the_claim_is_not_notified(workspace, monkeypatch):
    from beads_orch.app import questions as app_questions
    from beads_orch.store.questions import FileQuestions, question_from

    ws = workspace()
    _load(ws)
    sent: list[str] = []
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.notify_event", lambda name, text, **k: sent.append(text)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.notify_event", lambda name, text, **k: sent.append(text)
    )
    q = {"id": "q-1", "db": DB, "blocks": "t-1", "question": "Why?", "answer": None}
    stale = FileQuestions().put(question_from({**q, "notify_deferred": True}))
    # the loop read this copy before the answer arrived
    (path,) = C.qdir.glob("*.json")
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**on_disk, "answer": "A"}), encoding="utf-8")
    app_questions.router().release([stale])
    assert sent == []
    assert json.loads(path.read_text(encoding="utf-8"))["notify_deferred"] is True


@pytest.fixture
def fresh_support():
    beads._metadata_support.clear()
    yield
    beads._metadata_support.clear()


def _gate_ticket(ws):
    _load(ws)
    return bd_create(DB, "t", "body", [])


def test_write_gate_command_stores_the_field(workspace, fresh_support):
    ws = workspace()
    tid = _gate_ticket(ws)
    assert beads.write_gate_command(DB, tid, "pytest -q") == "field"
    i = beads.issue(DB, tid)
    assert i["metadata"]["test"] == "pytest -q" and i["description"] == "body"


def test_write_gate_command_reads_back_awkward_values(workspace, fresh_support):
    ws = workspace()
    tid = _gate_ticket(ws)
    cmd = """python -c "print('a=b')" && echo 'x"y'"""
    assert beads.write_gate_command(DB, tid, cmd) == "field"
    assert beads.issue(DB, tid)["metadata"]["test"] == cmd


def test_write_gate_command_typed_value_is_unset_and_reported(
    workspace, fresh_support, monkeypatch, capsys
):
    ws = workspace()
    tid = _gate_ticket(ws)
    assert beads.write_gate_command(DB, tid, "true") == "value did not read back"
    i = beads.issue(DB, tid)
    assert "test" not in (i.get("metadata") or {})  # its own write is unset
    assert i["description"] == "body"  # ADR-0181: never a description line


def test_write_gate_command_failing_bd_does_not_raise(
    workspace, fresh_support, monkeypatch, capsys
):
    ws = workspace()
    tid = _gate_ticket(ws)
    monkeypatch.setenv("FAKE_BD_FAIL", "update")
    assert beads.write_gate_command(DB, tid, "secret-cmd") == "write failed"
    assert "secret-cmd" not in capsys.readouterr().out
    assert beads.issue(DB, tid)["description"] == "body"


def test_non_merge_close_stays_non_forced_when_blocked(workspace, monkeypatch, tmp_path):
    ws = workspace()
    _load(ws)
    install_blocked_close_refuser(tmp_path, monkeypatch)
    blocker = bd_create(DB, "blocker", "d", [])
    tid = bd_create(DB, "work", "d", [])
    assert beads.dep_add(DB, tid, blocker)
    monkeypatch.setenv("FAKE_BD_REFUSE_BLOCKED_CLOSE", tid)
    monkeypatch.setenv("FAKE_BD_BLOCKER", blocker)
    with pytest.raises(subprocess.CalledProcessError):
        beads.bd_close(DB, tid, "Rejected")
    assert ws.issues(DB)[tid]["status"] != "closed"
