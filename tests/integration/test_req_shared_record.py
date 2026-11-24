"""REQ-409, REQ-410: the shared ticket record goes to Beads after a save (ADR-0081 Decisions 2, 4)."""

from __future__ import annotations

import json

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import shared as app_shared
from beads_orch.platform.config import C
from beads_orch.store import shared, state
from beads_orch.store.tickets import tickets

pytestmark = pytest.mark.component("tracker")

DB = "csaf-toolkit"
LOCAL = ("session", "last_gate", "gate_ok", "dispatch_pause", "paused", "runs")


def _ticket(ws, name="record"):
    return ws.bd(
        DB,
        "create",
        name,
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        json.dumps({"test": "true"}),
        "-p",
        "1",
    )["id"]


def _record(ws, tid) -> dict:
    raw = ws.issues(DB)[tid]["metadata"]["orch"]
    return json.loads(raw) if isinstance(raw, str) else raw


def _load(ws):
    C.__init__()
    C.load(ws.sys / "orch.toml")
    shared._last_written.clear()
    shared._retry.clear()
    shared._review_of.clear()
    shared._unsupported.clear()


def _argv(log):
    return [json.loads(x)["argv"] for x in log.read_text().splitlines()]


def _set_metadata_calls(log, tid):
    return [a for a in _argv(log) if a[:2] == ["update", tid] and "--set-metadata" in a]


@pytest.mark.parametrize("case", ["attempt recorded", "write fails", "unchanged record"])
def test_req410_write(workspace, tmp_path, monkeypatch, capfd, case):
    ws = workspace()
    tid = _ticket(ws)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    _load(ws)
    s = {"tickets": {f"{DB}:{tid}": {"attempts": 1, "history": [], "findings": None}}}
    if case == "attempt recorded":
        shared.write([f"{DB}:{tid}"], s)
        record = _record(ws, tid)
        assert record["v"] == 1 and record["attempts"] == 1
        assert set(ws.issues(DB)[tid]["metadata"]) == {"orch", "test"}
    elif case == "write fails":
        monkeypatch.setenv("FAKE_BD_FAIL", "--set-metadata")
        shared.write([f"{DB}:{tid}"], s)
        assert f"state: {tid} not written to Beads" in capfd.readouterr().out
        assert "orch" not in ws.issues(DB)[tid]["metadata"]
        monkeypatch.delenv("FAKE_BD_FAIL")
        shared.write([], s)  # the next save retries the key
        assert _record(ws, tid)["attempts"] == 1
    else:
        shared.write([f"{DB}:{tid}"], s)
        shared.write([f"{DB}:{tid}"], s)
        assert len(_set_metadata_calls(log, tid)) == 1
        s["tickets"][f"{DB}:{tid}"]["attempts"] = 2
        shared.write([f"{DB}:{tid}"], s)
        assert len(_set_metadata_calls(log, tid)) == 2


def test_req410_write_failure_does_not_stop_the_loop(workspace, monkeypatch):
    ws = workspace()
    tid = _ticket(ws)
    monkeypatch.setenv("FAKE_BD_FAIL", "--set-metadata")
    out = ws.orch("run", "--once")
    assert f"state: {tid} not written to Beads" in out
    assert "ready-to-merge" in ws.issues(DB)[tid]["labels"]
    assert "orch" not in ws.issues(DB)[tid]["metadata"]


def test_req410_unsupported_flag_is_logged_once(workspace, tmp_path, monkeypatch, capfd):
    ws = workspace()
    tid = _ticket(ws)
    _load(ws)

    def refuse(db, t, k, v):
        import subprocess

        raise subprocess.CalledProcessError(1, ["bd"], "", "Error: unknown flag: --set-metadata")

    monkeypatch.setattr(beads, "set_metadata", refuse)
    s = {"tickets": {f"{DB}:{tid}": {"attempts": 1}}}
    shared.write([f"{DB}:{tid}"], s)
    s["tickets"][f"{DB}:{tid}"]["attempts"] = 2
    shared.write([f"{DB}:{tid}"], s)
    out = capfd.readouterr().out
    assert out.count(f"state: bd in {DB} has no --set-metadata; shared state stays local") == 1
    assert "not written to Beads" not in out


def test_req410_save_state_writes_after_the_lock(workspace, monkeypatch):
    ws = workspace()
    tid = _ticket(ws)
    _load(ws)
    s = state.load_state()
    repo = tickets(s)
    repo.put(repo.ticket(DB, tid).evolve(attempts=3))
    held = []
    real = shared.write

    def spy(changed, st):
        held.append((C.data / "state.lock").exists())
        real(changed, st)

    monkeypatch.setattr("beads_orch.store.shared.write", spy)
    monkeypatch.setattr("beads_orch.app.shared.write", spy)
    state.save_state(s)
    assert held == [False]
    assert _record(ws, tid)["attempts"] == 3


def test_req410_review_of_on_a_new_review(workspace):
    ws = workspace()
    tid = _ticket(ws)
    ws.orch("run", "--once")
    review = next(i for i in ws.issues(DB) if i.startswith(f"{tid}."))
    assert _record(ws, review)["review_of"] == tid
    assert "review_of" not in _record(ws, tid)


def test_req409_local_stays_local(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid = _ticket(ws)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws.drive()
    assert ws.issues(DB)[tid]["status"] == "closed"
    writes = [a for a in _argv(log) if "--set-metadata" in a]
    assert writes
    for argv in _argv(log):
        for word in argv:
            if word.startswith("orch="):
                assert set(json.loads(word[5:])) <= {"v", "review_of", *shared.SHARED_FIELDS}
        text = " ".join(argv)
        for name in LOCAL:
            assert f'"{name}"' not in text, (name, argv)


def _migration_setup(ws):
    a, b, c = (_ticket(ws, n) for n in "abc")
    ws.bd(DB, "label", "add", b, "ready-to-merge")
    ws.bd(DB, "close", b)
    ws.bd(DB, "close", c)
    entry = {"attempts": 1, "history": ["x"], "findings": None}
    s = {"tickets": {f"{DB}:{t}": dict(entry) for t in (a, b, c)}}
    return a, b, c, s


@pytest.mark.parametrize("case", ["First start", "Retry after a failure", "Downgrade"])
def test_req414_migration(workspace, tmp_path, monkeypatch, capfd, case):
    ws = workspace()
    a, b, c, s = _migration_setup(ws)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    _load(ws)
    if case == "Retry after a failure":
        monkeypatch.setenv("FAKE_BD_FAIL", f"update {a} ")
        app_shared.migrate(s)
        assert DB not in s.get("beads_migrated", {})
        assert "orch" not in ws.issues(DB)[a]["metadata"]
        monkeypatch.delenv("FAKE_BD_FAIL")
        _load(ws)  # the next start
        app_shared.migrate(s)
        assert DB in s["beads_migrated"]
        assert _record(ws, a)["attempts"] == 1
        assert len(_set_metadata_calls(log, b)) == 1
        return
    app_shared.migrate(s)
    if case == "First start":
        assert _record(ws, a)["attempts"] == 1 and _record(ws, b)["attempts"] == 1
        assert "orch" not in ws.issues(DB)[c]["metadata"]
        assert DB in s["beads_migrated"]
        assert f"state: 2 ticket records of {DB} written to Beads" in capfd.readouterr().out
    else:
        before = json.loads(json.dumps(s["tickets"]))
        state.save_state(state.load_state() | s)
        disk = json.loads(C.state_file.read_text(encoding="utf-8"))
        assert disk["tickets"] == before
        assert DB in disk["beads_migrated"]


def test_req414_migration_reads_more_than_fifty_hold_labelled_tickets(workspace, monkeypatch):
    monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")  # models bd's default limit of 50 rows
    ws = workspace()
    ids = [_ticket(ws, f"t{n}") for n in range(52)]
    for t in ids:
        ws.bd(DB, "label", "add", t, "ready-to-merge")
        ws.bd(DB, "close", t)
    s = {"tickets": {f"{DB}:{t}": {"attempts": 1} for t in ids}}
    _load(ws)
    app_shared.migrate(s)
    assert DB in s["beads_migrated"]
    assert all(_record(ws, t)["attempts"] == 1 for t in ids)


def test_req588_attempt_recorded_in_beads(workspace):
    ws = workspace()
    tid = _ticket(ws)
    _load(ws)
    s = state.load_state()
    repo = tickets(s)
    repo.put(repo.ticket(DB, tid).evolve(attempts=4))
    state.save_state(s)
    record = _record(ws, tid)
    assert record["v"] == 1
    assert record["attempts"] == 4


def test_req590_beads_record_unchanged(workspace):
    ws = workspace()
    tid = _ticket(ws)
    _load(ws)
    s = state.load_state()
    repo = tickets(s)
    repo.put(repo.ticket(DB, tid).noted("a note"))
    state.save_state(s)
    record = _record(ws, tid)
    assert set(record) == {
        "v",
        "attempts",
        "review_rounds",
        "sendbacks",
        "conflict_sendbacks",
        "replans",
        "history",
        "findings",
        "branch",
    }
    assert record["history"] == ["a note"]
    assert "version" not in record and "schema" not in record


def test_req588_sent_back_record_is_written_and_does_not_stop_later_keys(workspace):
    ws = workspace()
    a = _ticket(ws, "a")
    b = _ticket(ws, "b")
    _load(ws)
    s = state.load_state()
    repo = tickets(s)
    repo.put(repo.ticket(DB, a).evolve(sent_back={"tree": "t1", "base": "b1"}))
    repo.put(repo.ticket(DB, b).evolve(attempts=2))
    shared.write([f"{DB}:{a}", f"{DB}:{b}"], s)
    assert _record(ws, a)["sent_back"] == {"tree": "t1", "base": "b1"}
    assert _record(ws, b)["attempts"] == 2
