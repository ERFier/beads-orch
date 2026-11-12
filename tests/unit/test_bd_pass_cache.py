"""The bd pass cache and the single locked subprocess path of beads.py (REQ-567, REQ-568, REQ-565)."""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.platform.config import C


@pytest.fixture
def stub(tmp_path, monkeypatch):
    root = tmp_path / "ws"
    (root / "app" / ".beads").mkdir(parents=True)
    monkeypatch.setattr(C, "root", root, raising=False)
    monkeypatch.setattr(C, "repos", {"app": {"path": "app"}}, raising=False)
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(beads, "_cache", {})
    monkeypatch.setattr(beads, "_cache_owner", None)
    state = SimpleNamespace(calls=[], assignee="", labels=[], rc=0, locked=[])

    def fake(cmd, cwd=None, check=True, extra_env=None, timeout=None, **kw):
        state.calls.append(cmd[1:])
        state.locked.append(beads._db_lock("app").locked())
        if state.rc:
            return SimpleNamespace(returncode=state.rc, stdout="", stderr="boom", args=cmd)
        sub = cmd[1]
        out = ""
        if sub == "show":
            out = json.dumps(
                [{"id": cmd[2], "assignee": state.assignee, "labels": list(state.labels)}]
            )
        elif sub == "list":
            out = json.dumps([{"id": "app-1", "description": "orch-key: k"}])
        elif sub == "label":
            state.labels.append(cmd[-1])
        return SimpleNamespace(returncode=0, stdout=out, stderr="", args=cmd)

    monkeypatch.setattr(beads, "sh", fake)
    return state


def shows(state):
    return [c for c in state.calls if c[0] == "show"]


def test_req567_repeated_show(stub):
    with beads.pass_cache():
        a = beads.issue("app", "app-1")
        b = beads.issue("app", "app-1")
    assert a == b and len(shows(stub)) == 1


def test_req567_write_clears(stub):
    with beads.pass_cache():
        assert "x" not in beads.issue("app", "app-1")["labels"]
        beads.label_add("app", "app-1", "x")
        assert "x" in beads.issue("app", "app-1")["labels"]
    assert len(shows(stub)) == 2


def test_req567_no_sharing_of_objects(stub):
    with beads.pass_cache():
        first = beads.issue("app", "app-1")
        first["labels"].append("mutated")
        assert beads.issue("app", "app-1")["labels"] == []
    assert len(shows(stub)) == 1


def test_req567_next_pass_reads_again(stub):
    for _ in range(2):
        with beads.pass_cache():
            beads.issue("app", "app-1")
            beads.issue("app", "app-1")
    assert len(shows(stub)) == 2


def test_req567_worker_thread(stub):
    with beads.pass_cache():
        beads.issue("app", "app-1")
        t = threading.Thread(
            target=lambda: [beads.issue("app", "app-1"), beads.issue("app", "app-1")]
        )
        t.start()
        t.join()
        beads.issue("app", "app-1")
    assert len(shows(stub)) == 3  # one main read, two worker reads, then a main hit


def test_req567_write_from_worker_clears(stub):
    with beads.pass_cache():
        beads.issue("app", "app-1")
        t = threading.Thread(target=lambda: beads.label_add("app", "app-1", "x"))
        t.start()
        t.join()
        assert "x" in beads.issue("app", "app-1")["labels"]
    assert len(shows(stub)) == 2


def test_req567_failed_read_not_stored(stub):
    with beads.pass_cache():
        stub.rc = 1
        assert beads.bd("app", "show", "app-1", js=True, check=False) is None
        stub.rc = 0
        assert beads.issue("app", "app-1")["id"] == "app-1"
        beads.issue("app", "app-1")
    assert len(shows(stub)) == 2


def test_req567_no_cache_outside_a_pass(stub):
    beads.issue("app", "app-1")
    beads.issue("app", "app-1")
    assert len(shows(stub)) == 2


def test_req567_entry_from_another_thread_raises(stub):
    errors = []

    def other():
        try:
            with beads.pass_cache():
                pass
        except RuntimeError as e:
            errors.append(e)

    with beads.pass_cache(), beads.pass_cache():  # nested entry of the same thread is a no-op
        t = threading.Thread(target=other)
        t.start()
        t.join()
    assert len(errors) == 1


def test_req568_claim_check_after_another_instance_wrote(stub):
    with beads.pass_cache():
        assert beads.issue("app", "app-1")["assignee"] == ""
        stub.assignee = "other"
        assert beads.claim("app", "app-1") is None  # update --claim succeeds in the stub
        stub.calls.clear()
        stub.rc = 0
        # the claim's own holder read is fresh even though the cache holds an older show
        stub.assignee = "someone-else"
        beads.issue("app", "app-1")  # primes the cache with the new owner
        stub.assignee = "third"
        assert beads.bd("app", "show", "app-1", js=True, fresh=True)[0]["assignee"] == "third"
    assert len(shows(stub)) == 2


def test_req568_claim_refusal_reads_current_owner(stub, monkeypatch):
    def refuse(cmd, **kw):
        stub.calls.append(cmd[1:])
        if cmd[1] == "update":
            return SimpleNamespace(returncode=1, stdout="", stderr="nope", args=cmd)
        out = json.dumps([{"id": "app-1", "assignee": stub.assignee}])
        return SimpleNamespace(returncode=0, stdout=out, stderr="", args=cmd)

    monkeypatch.setattr(beads, "sh", refuse)
    with beads.pass_cache():
        stub.assignee = "old"
        assert beads.issue("app", "app-1")["assignee"] == "old"
        stub.assignee = "new-owner"
        assert beads.claim("app", "app-1") == "new-owner"
        assert beads.claimed("app", "app-1") is False
    assert len(shows(stub)) == 3


def test_req568_keyed_lookup(stub):
    with beads.pass_cache():
        assert beads.find_keyed_row("app", "k", True)["id"] == "app-1"
        assert beads.find_keyed_row("app", "k", True)["id"] == "app-1"
    assert [c for c in stub.calls if c[0] == "list"] == [
        ["list", "--all", "--limit", "0", "--json"]
    ] * 2


def test_req568_read_back_metadata_reads_fresh(stub):
    with beads.pass_cache():
        beads.issue("app", "app-1")
        beads.read_back_metadata("app", "app-1", "test", "x")
        beads.read_back_metadata("app", "app-1", "test", "x")
    assert len(shows(stub)) == 3


def test_req568_fresh_reads_leave_cache_unchanged(stub):
    with beads.pass_cache():
        beads.bd("app", "show", "app-1", js=True, fresh=True)
        assert beads._cache == {}
        beads.issue("app", "app-1")
        before = {d: dict(v) for d, v in beads._cache.items()}
        beads.bd("app", "show", "app-1", js=True, fresh=True)
        assert beads._cache == before
    assert len(shows(stub)) == 3


def test_req565_every_bd_subprocess_holds_the_lock(stub):
    beads.dep_add("app", "app-1", "app-2")
    beads.claim("app", "app-1")
    beads.bd_close("app", "app-1", "Merged into develop")
    beads.bd("app", "show", "app-1", js=True)
    beads.gc("app")
    assert len(stub.calls) >= 5 and all(stub.locked)


def test_req567_write_during_read_clears(stub):
    workers = []
    orig = beads.sh

    def racing(cmd, **kw):
        r = orig(cmd, **kw)
        if cmd[1] == "show" and not workers:
            # a worker's write waits for the db lock the read still holds
            def write():
                stub.assignee = "new"
                beads.bd("app", "update", "app-1", "--assignee", "new")

            t = threading.Thread(target=write)
            workers.append(t)
            t.start()
        return r

    beads.sh = racing  # type: ignore[assignment]
    try:
        with beads.pass_cache():
            first = beads.issue("app", "app-1")
            workers[0].join(5)
            second = beads.issue("app", "app-1")
    finally:
        beads.sh = orig
    assert first["assignee"] == ""
    assert second["assignee"] == "new"
    assert len(shows(stub)) == 2
