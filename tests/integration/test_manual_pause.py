"""ADR-0030 Decision 4: `orch pause <provider>` and the manual rule of handle_unavailable."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch import kinds
from beads_orch.state import clean_reason

MESSAGE = "dispatcher commands are not available inside an agent run"


def _run(ws, *args):
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _provider(ws):
    r = _run(ws, "pause", "no-such-provider")
    return re.search(r"configured providers: ([^,\n]+)", r.stdout).group(1)


def _state(ws):
    return ws.sys / ".orchestra" / "state.json"


@pytest.mark.parametrize(
    "case",
    ["unknown", "reason", "agent_run", "for_and_until", "bare", "valid"],
)
def test_pause_command(workspace, monkeypatch, case):
    ws = workspace()
    p = _provider(ws)
    state = _state(ws)
    state.parent.mkdir(exist_ok=True)
    state.write_text(json.dumps({"paused": {}}), encoding="utf-8")
    before = state.read_bytes()
    if case == "unknown":
        r = _run(ws, "pause", "nope\x07x")
        assert r.returncode == 1
        assert "orch pause: unknown provider 'nope?x'" in r.stdout
        assert state.read_bytes() == before
    elif case == "reason":
        r = _run(ws, "pause", p, "--reason", "  a\x1b[31mb\u200bc\n ")
        assert r.returncode == 0, r.stderr
        entry = json.loads(state.read_text())["paused"][p]
        assert entry["detail"] == clean_reason("a\x1b[31mb\u200bc") == "a[31mbc"
        assert entry["until"] is None
        assert r.stdout.strip() == f"paused {p} until orch unpause"
    elif case == "agent_run":
        monkeypatch.setenv("ORCH_AGENT_CONFIG", str(ws.sys / "orch.toml"))
        r = _run(ws, "pause", p)
        assert r.returncode == 2
        assert MESSAGE in r.stderr
        assert state.read_bytes() == before
    elif case == "for_and_until":
        r = _run(ws, "pause", p, "--for", "1h", "--until", "23:59")
        assert r.returncode == 2
        assert state.read_bytes() == before
    elif case == "bare":
        r = _run(ws, "pause")
        assert r.returncode == 2
        assert r.stderr.startswith("usage: ") and "pause" in r.stderr
        assert state.read_bytes() == before
    else:
        r = _run(ws, "pause", p, "--for", "2h")
        assert r.returncode == 0, r.stderr
        entry = json.loads(state.read_text())["paused"][p]
        assert entry["cls"] == "manual"
        assert entry["by"] and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", entry["since"])
        assert entry["notified"] is True and entry["expired"] is False
        end = datetime.fromisoformat(entry["until"])
        assert timedelta(hours=1, minutes=59) < end - datetime.now(UTC) <= timedelta(hours=2)
        assert re.fullmatch(
            rf"paused {p} until (\d\d:\d\d|\d{{4}}-\d\d-\d\d \d\d:\d\d)\n", r.stdout
        )


def test_handle_unavailable_keeps_active_manual_pause(monkeypatch):
    logs, statuses, sent = [], [], []
    monkeypatch.setattr(kinds, "set_status", lambda db, tid, st: statuses.append((tid, st)))
    monkeypatch.setattr(kinds, "log", logs.append)
    monkeypatch.setattr(kinds, "notify", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(kinds, "emit", lambda *a, **k: sent.append(a))
    until = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    entry = {
        "cls": "manual",
        "until": until,
        "detail": "mine",
        "by": "me",
        "since": "2026-10-21T00:00:00Z",
        "step": 0,
        "notified": True,
        "expired": False,
    }
    s = {"paused": {"p": dict(entry)}}
    meta = {"provider": "p", "kind": "quota", "detail": "limit\x1b[0m hit"}
    assert kinds.handle_unavailable("db", "t-1", 1, s, meta) is True
    assert s["paused"]["p"] == entry
    assert statuses == [("t-1", "open")] and sent == []
    assert "during a manual pause" in logs[0] and "\x1b" not in logs[0]
    assert kinds.handle_unavailable("db", "t-1", 0, s, {"provider": "p"}, has_result=True) is False
    assert s["paused"]["p"] == entry
