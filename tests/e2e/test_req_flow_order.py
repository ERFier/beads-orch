"""REQ-108 (a) loop part and (d), and REQ-109 reload: dispatch order, WIP hold and expedite.

Offline: the real `orch` runs against the fake `bd` (call log in FAKE_BD_LOG) and the fake agent
in temporary git repos; `next_ticket` is also called in process against the fake `bd`.
"""

from __future__ import annotations

import json
import subprocess
import time

import pytest

from tests.e2e.test_flow import (
    _next_ticket_in_process,
    _orch_state_path,
    _OutputWatcher,
    _send_interrupt,
    _start_orch_bg,
    _wait_aborted,
    _wait_state_exists,
)

pytestmark = pytest.mark.component("dispatch")

DB = "csaf-toolkit"
READS = {"list", "show", "ready", "children", "memories", "search", "dep"}


def _mark(kind, ident, db=DB):
    return {"db": db, "kind": kind, "id": ident, "since": "2026-10-17T00:00:00+00:00"}


def _write_state(ws, **fields):
    path = _orch_state_path(ws)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data.update(fields)
    path.write_text(json.dumps(data), encoding="utf-8")


def _state(ws):
    return json.loads(_orch_state_path(ws).read_text(encoding="utf-8"))


def _create(ws, title, role="impl-simple", labels=()):
    joined = ",".join((f"role:{role}", *labels))
    args = [
        "create",
        title,
        "-t",
        "task",
        "-l",
        joined,
        "--metadata",
        '{"test": "true"}',
        "-p",
        "1",
    ]
    return ws.bd(DB, *args)["id"]


def _writes(log):
    if not log.exists():
        return []
    calls = [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]
    return [c for c in calls if c and c[0] not in READS]


def _set_general(ws, line):
    p = ws.sys / "orch.toml"
    p.write_text(
        p.read_text(encoding="utf-8").replace("[general]\n", f"[general]\n{line}\n", 1),
        encoding="utf-8",
    )


# ---------------------------------------------------------------- REQ-108 (a), loop part


def test_req108_a_pruning_a_closed_root_writes_nothing_to_bd(workspace, tmp_path, monkeypatch):
    ws = workspace()
    done = _create(ws, "Finished")
    ws.bd(DB, "close", done)
    _write_state(ws, expedited=[_mark("ticket", done)])
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    out = ws.orch("run", "--once")
    assert f"expedite: {done} finished, mark removed" in out
    assert "expedited" not in _state(ws)
    assert _writes(log) == []


def test_req108_a_the_prune_precedes_the_first_dispatch_with_reads_only(
    workspace, tmp_path, monkeypatch
):
    ws = workspace()
    done = _create(ws, "Finished")
    ws.bd(DB, "close", done)
    new = _create(ws, "New work")
    _write_state(ws, expedited=[_mark("ticket", done)])
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    out = ws.orch("run", "--max", "1")
    assert f"expedite: {done} finished, mark removed" in out
    writes = _writes(log)
    assert writes, "the ticket was not dispatched"
    assert new in writes[0], writes[0]
    assert all(done not in w for w in writes)


# ---------------------------------------------------------------- REQ-108 (d)


def test_req108_d_an_expedited_needs_human_ticket_is_never_returned(workspace, monkeypatch):
    ws = workspace()
    loop = _next_ticket_in_process(ws, monkeypatch)
    held = _create(ws, "Held", labels=["needs-human"])
    other = _create(ws, "Other")
    s = {"expedited": [_mark("ticket", held)]}
    assert loop.next_ticket(s=s)[1]["id"] == other
    ws.bd(DB, "close", other)
    assert loop.next_ticket(s=s)[1] is None


def test_req108_d_expedited_awaiting_review_and_ready_to_merge_are_not_returned(
    workspace, monkeypatch
):
    ws = workspace()
    loop = _next_ticket_in_process(ws, monkeypatch)
    ids = [
        _create(ws, "Review", labels=["awaiting-review"]),
        _create(ws, "Merge", labels=["ready-to-merge"]),
        _create(ws, "Repo", labels=["awaiting-repo"]),
    ]
    s = {"expedited": [_mark("ticket", i) for i in ids]}
    assert loop.next_ticket(s=s)[1] is None


def test_req108_d_malformed_expedited_state_does_not_stop_next_ticket(workspace, monkeypatch):
    ws = workspace()
    loop = _next_ticket_in_process(ws, monkeypatch)
    tid = _create(ws, "Work")
    for bad in ("x", [1, {}, {"db": DB}], None, 5):
        assert loop.next_ticket(s={"expedited": bad})[1]["id"] == tid


def test_req108_d_an_expedited_ticket_still_goes_through_review_and_approval(workspace, tmp_path):
    ws = workspace()
    tid = _create(ws, "Expedited work")
    ws.orch("expedite", tid)
    assert any(m["id"] == tid for m in _state(ws)["expedited"])
    develop = subprocess.run(
        ["git", "rev-parse", "develop"],
        cwd=ws.root / DB,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    for _ in range(4):
        ws.orch("run", "--once")
        if "ready-to-merge" in ws.issues(DB)[tid]["labels"]:
            break
    issue = ws.issues(DB)[tid]
    assert "ready-to-merge" in issue["labels"], issue
    reviews = [
        i for i in ws.issues(DB).values() if i["id"] != tid and "role:review" in i.get("labels", [])
    ]
    assert reviews, "the expedited ticket skipped review"
    # require_approval = true: further passes never merge it
    ws.orch("run", "--once")
    assert ws.issues(DB)[tid]["status"] != "closed"
    assert (
        subprocess.run(
            ["git", "rev-parse", "develop"],
            cwd=ws.root / DB,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        == develop
    )
    ws.approve_and_run(tid)
    assert ws.issues(DB)[tid]["status"] == "closed"


# ---------------------------------------------------------------- REQ-109, reload part


def test_req109_reload_to_an_invalid_wip_limit_keeps_the_old_limit(workspace):
    ws = workspace()
    _set_general(ws, "wip_limit = 1")
    for n in range(2):
        _create(ws, f"Waiting {n}", role="none", labels=["awaiting-review"])
    new = _create(ws, "New work")

    p = _start_orch_bg(ws, "run")
    out = _OutputWatcher(p)
    _wait_state_exists(ws)
    out.wait_for("new work waits: 2 in review, 0 queued for merge, 0 new running, wip_limit 1")

    p_config = ws.sys / "orch.toml"
    text = p_config.read_text(encoding="utf-8")
    p_config.write_text(text.replace("wip_limit = 1", 'wip_limit = "x"'), encoding="utf-8")
    out.wait_for("config reload failed")
    # a further full pass runs with the old limit (the default 2 would dispatch the ticket)
    mtime = _orch_state_path(ws).stat().st_mtime
    deadline = time.monotonic() + 30
    while _orch_state_path(ws).stat().st_mtime <= mtime:
        assert time.monotonic() < deadline, "no further pass"
        time.sleep(0.1)
    time.sleep(1.5)  # more than poll_s: another pass has run
    assert p.poll() is None
    _send_interrupt(p)
    _wait_aborted(p, out)
    log = out.text() + out.err_text()
    assert "config reload failed" in log
    assert "wip_limit" in log.split("config reload failed", 1)[1].splitlines()[0]
    assert "config reloaded" not in log
    assert ws.issues(DB)[new]["status"] == "open"
    assert not _state(ws).get("tickets", {}).get(f"{DB}:{new}", {}).get("attempts")
