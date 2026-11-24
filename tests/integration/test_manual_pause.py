"""ADR-0030 Decision 4: `orch pause <provider>` and the manual rule of handle_unavailable."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import tomllib
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch.app.kinds import common as kinds
from beads_orch.core.text import clean_reason
from beads_orch.platform.config import _strategy_name
from beads_orch.platform.statelock import _acquire_lock, _release_lock
from tests.conftest import PROC_DEADLINE
from tests.e2e.test_flow import _OutputWatcher, _send_interrupt, _start_orch_bg
from tests.e2e.test_req_pause_loop import _entry, _seed
from tests.e2e.test_req_provider_pause import (
    QUOTA,
    RECORD,
    _lines,
    _print_and_fail,
    _setup,
    _ticket,
)
from tests.e2e.test_req_provider_pause import _state as _loop_state

pytestmark = pytest.mark.component("dispatch")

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
    """Return a provider `orch pause` accepts."""
    config = tomllib.loads((ws.sys / "orch.toml").read_text(encoding="utf-8"))
    tools = config.get("tools", {})
    return min(
        t.get("provider") or name
        for name, t in tools.items()
        if "provider" in t or _strategy_name(t) == "generic"
    )


def _state(ws):
    return ws.sys / ".orchestra" / "state.json"


@pytest.mark.parametrize(
    "case",
    ["unknown", "escape", "reason", "agent_run", "for_and_until", "bare", "both", "valid"],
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
        assert p in r.stdout.split("configured providers: ")[1].strip().split(", ")
        assert state.read_bytes() == before
    elif case == "escape":
        r = _run(ws, "pause", "\x1b[2J")
        assert r.returncode == 1
        assert "\x1b" not in r.stdout + r.stderr and "unknown provider" in r.stdout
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
    elif case == "both":
        r = _run(ws, "pause", p, "--all")
        assert r.returncode == 2
        assert "orch pause: give a provider or --all, not both" in r.stderr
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
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.set_status", lambda db, tid, st: statuses.append((tid, st))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.set_status", lambda db, tid, st: statuses.append((tid, st))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.set_status", lambda db, tid, st: statuses.append((tid, st))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.set_status", lambda db, tid, st: statuses.append((tid, st))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.set_status", lambda db, tid, st: statuses.append((tid, st))
    )
    monkeypatch.setattr("beads_orch.app.kinds.common.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.work.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.review.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.answer.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.rank.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.summary.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.common.notify_event", lambda *a, **k: sent.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.rank.notify_event", lambda *a, **k: sent.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.common.emit", lambda *a, **k: sent.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.work.emit", lambda *a, **k: sent.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.delegate.emit", lambda *a, **k: sent.append(a))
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
    meta = {"provider": "p", "kind": "quota", "detail": "limit\x1b[0m hit\nsecond\r\nthird"}
    assert kinds.handle_unavailable("db", "t-1", 1, s, meta) is True
    assert s["paused"]["p"] == entry
    assert statuses == [("t-1", "open")] and sent == []
    assert len(logs) == 1 and "during a manual pause" in logs[0]
    assert "\x1b" not in logs[0] and "\n" not in logs[0] and "\r" not in logs[0]
    assert kinds.handle_unavailable("db", "t-1", 0, s, {"provider": "p"}, has_result=True) is False
    assert s["paused"]["p"] == entry


@pytest.mark.parametrize(
    "args",
    [
        ("--for", "0h"),
        ("--for", "9d"),
        ("--until", "2020-01-01T00:00"),
    ],
)
def test_req187_c_invalid_bounds_exit_1_and_leave_state(workspace, args):
    ws = workspace()
    p = _provider(ws)
    state = _state(ws)
    state.parent.mkdir(exist_ok=True)
    state.write_text(json.dumps({"paused": {}}), encoding="utf-8")
    before = state.read_bytes()
    r = _run(ws, "pause", p, *args)
    assert r.returncode == 1, r.stdout + r.stderr
    assert r.stderr.startswith("orch pause: ") and r.stdout == ""
    assert state.read_bytes() == before


SPIES = """
from beads_orch.platform import hooks

open({marker!r}, "a").write("loaded\\n")


def _spy(name):
    def handler(*args, **kw):
        with open({events!r}, "a") as f:
            f.write(name + "\\n")

    return handler


for _name in sorted(hooks.EVENTS):
    hooks.on(_name)(_spy(_name))
"""


@pytest.mark.parametrize(
    ("agent_run", "command"),
    [
        (True, "pause"),
        pytest.param(True, "approve", marks=pytest.mark.req("REQ-184")),
        (False, "pause"),
    ],
)
def test_req187_a_f_refusal_loads_no_plugin_and_pause_emits_nothing(
    workspace, tmp_path, monkeypatch, agent_run, command
):
    marker, events = tmp_path / "marker", tmp_path / "events"
    ws = workspace(plugin_files=["plugins/spy.py"])
    (ws.sys / "plugins").mkdir()
    spy = SPIES.format(marker=str(marker), events=str(events))
    (ws.sys / "plugins" / "spy.py").write_text(spy, encoding="utf-8")
    p = _provider(ws)
    marker.unlink(missing_ok=True)
    events.unlink(missing_ok=True)
    state = _state(ws)
    state.parent.mkdir(exist_ok=True)
    state.write_text(json.dumps({"paused": {}}), encoding="utf-8")
    before = state.read_bytes()
    if agent_run:
        monkeypatch.setenv("ORCH_AGENT_CONFIG", str(ws.sys / "orch.toml"))
    args = ("approve", "x") if command == "approve" else ("pause", p, "--for", "1h")
    r = _run(ws, *args)
    if agent_run:
        assert r.returncode == 2 and MESSAGE in r.stderr
        assert r.stdout == ""
        assert not marker.exists() and state.read_bytes() == before
    else:
        assert r.returncode == 0, r.stderr
        assert marker.exists(), "the plugin was not loaded, so the spies prove nothing"
        assert json.loads(state.read_text())["paused"][p]["cls"] == "manual"
    assert not events.exists()


# a manual pause created while a run of that provider is in flight, which then ends on a limit line
INFLIGHT = """
import importlib as _importlib

_KM = [_importlib.import_module("beads_orch.app.kinds." + _n)
       for _n in ("common", "work", "review", "plan", "answer", "rank", "delegate", "summary")]


def _kget(name):
    return next(getattr(m, name) for m in _KM if hasattr(m, name))


def _kset(name, value):
    for m in [m for m in _KM if hasattr(m, name)] or _KM[:1]:
        setattr(m, name, value)

ENTRY = {entry!r}
_real = _kget("run_agent")


def run_agent(*args, **kw):
    out = _real(*args, **kw)
    kw["s"]["paused"] = {{"anthropic": dict(ENTRY)}}
    return out


_kset("run_agent", run_agent)
"""
RECORD_ALL = """
import json
from beads_orch.platform import hooks


def _rec(name):
    def handler(*args, **kw):
        with open({calls!r}, "a") as f:
            f.write(json.dumps({{"event": name, **kw}}) + "\\n")

    return handler


for _n in ("provider_paused", "provider_resumed", "notify"):
    hooks.on(_n)(_rec(_n))
"""
RESUMED_BOOM = """
from beads_orch.platform import hooks


@hooks.on("provider_resumed")
def boom(*args, **kw):
    raise RuntimeError("resumed boom")
"""


def test_req188_b_limit_line_during_manual_pause_changes_nothing(workspace, tmp_path):
    calls = tmp_path / "calls.jsonl"
    entry = _entry(120, cls="manual", detail="mine", by="me", since="2026-10-21T00:00:00Z")
    plugin = INFLIGHT.format(entry=entry) + RECORD_ALL.format(calls=str(calls))
    ws, hook, _ = _setup(workspace, tmp_path, plugin=plugin, body=_print_and_fail(QUOTA))
    tid = _ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    assert f"{tid}: quota anthropic during a manual pause" in out
    state = _loop_state(ws)
    assert state["paused"] == {"anthropic": entry}
    attempts = [v.get("attempts", 0) for v in state["tickets"].values()]
    assert attempts == [0] or attempts == []
    issue = ws.issues("csaf-toolkit")[tid]
    assert issue["status"] == "open" and "needs-human" not in issue["labels"]
    assert _lines(calls) == []


def test_req188_b_expired_manual_entry_is_replaced_by_the_limit(workspace, tmp_path):
    ws, hook, _ = _setup(workspace, tmp_path, body=_print_and_fail(QUOTA))
    tid = _ticket(ws, hook)
    _seed(ws, {"anthropic": _entry(-5, cls="manual", detail="mine")})
    out = ws.orch("run", "--max", "1")
    assert f"{tid}: quota anthropic until " in out and "manual pause" not in out
    entry = _loop_state(ws)["paused"]["anthropic"]
    assert entry["cls"] == "quota" and entry["detail"] == QUOTA


def test_req188_d_manual_expiry_emits_resumed_and_a_raising_handler_is_survived(
    workspace, tmp_path
):
    calls = tmp_path / "calls.jsonl"
    plugin = RECORD_ALL.format(calls=str(calls)) + RESUMED_BOOM
    ws, hook, dump = _setup(workspace, tmp_path, plugin=plugin)
    tid = _ticket(ws, hook)
    _seed(ws, {"anthropic": _entry(-5, cls="manual", detail="mine")})
    out = ws.orch("run", "--once")
    assert "anthropic available again" in out and "resumed boom" in out
    assert [c for c in _lines(calls) if c["event"] == "provider_resumed"] == [
        {"event": "provider_resumed", "provider": "anthropic", "cls": "manual"}
    ]
    assert tid in [r["ticket"] for r in _lines(dump)]


def _toolkit_ticket(ws, title, hook):
    return ws.bd(
        "csaf-toolkit", "create", title, "-t", "task", "-l", "role:impl-simple", "--metadata",
        json.dumps({"test": "true"}),
        "-d",
        f"FAKE_HOOK: {hook}", "-p", "1",
    )["id"]  # fmt: skip


def _machine(tmp_path, monkeypatch):
    """A machine.toml with one window over every day; returns a function to rewrite its hold."""
    path = tmp_path / "machine.toml"

    def write(kinds, pad=""):
        path.write_text(
            '[schedule]\ntimezone = "UTC"\n'
            '[schedule.windows.all]\ndays = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]\n'
            'from = "00:00"\nto = "24:00"\n'
            f"[profiles.all]\nhold = {json.dumps(kinds)}\n{pad}",
            encoding="utf-8",
        )

    write([])
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(path))
    return write


def _require_approval(ws):
    toml = ws.sys / "orch.toml"
    head, sep, rest = toml.read_text(encoding="utf-8").partition("[repos.csaf-toolkit]\n")
    rest = re.sub(r"require_approval = .*\n", "require_approval = true\n", rest, count=1)
    toml.write_text(head + sep + rest, encoding="utf-8")


@pytest.mark.parametrize("source", ["pause-all", "profile"])
def test_req259_tickets_held(workspace, tmp_path, monkeypatch, source):
    ws = workspace()
    _require_approval(ws)
    write = _machine(tmp_path, monkeypatch)
    dump = tmp_path / "dump.jsonl"
    hook = tmp_path / "hook.py"
    hook.write_text(RECORD.format(dump=str(dump)), encoding="utf-8")
    first = _toolkit_ticket(ws, "Approved", hook)
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[first]["labels"]
    second = _toolkit_ticket(ws, "Waiting", hook)
    if source == "pause-all":
        r = _run(ws, "pause", "--all", "--reason", "maintenance")
        assert r.returncode == 0, r.stderr
        assert r.stdout.strip() == "dispatch paused until orch unpause"
    else:
        write(["tickets"])
    ws.orch("approve", first)
    ran = len(_lines(dump))
    p = _start_orch_bg(ws, "run")
    out = _OutputWatcher(p)
    try:
        out.wait_for(f"{first}: merged into csaf-toolkit/")
        out.wait_for("dispatch paused by" if source == "pause-all" else "schedule: holding tickets")
        time.sleep(3)  # several passes at poll_s = 1
        issues = ws.issues("csaf-toolkit")
        assert issues[first]["status"] == "closed" and issues[second]["status"] == "open"
        assert len(_lines(dump)) == ran
        if source == "pause-all":
            lock = _state(ws).with_name("state.lock")  # the loop's save must not interleave
            fd = _acquire_lock(lock)
            try:
                state = json.loads(_state(ws).read_text(encoding="utf-8"))
                state.pop("dispatch_pause")  # what `orch unpause` does (task 4.3)
                tmp = _state(ws).with_suffix(".tmp")
                tmp.write_text(json.dumps(state), encoding="utf-8")
                os.replace(tmp, _state(ws))
            finally:
                _release_lock(lock, fd)
            out.wait_for("dispatch resumed")
        else:
            write([], "# lifted\n")  # another size: the loop reloads on (mtime, size)
            out.wait_for("schedule: hold ended")
        deadline = time.monotonic() + PROC_DEADLINE
        while second not in [r["ticket"] for r in _lines(dump)]:
            assert time.monotonic() < deadline, out.text()
            time.sleep(0.2)
    finally:
        _send_interrupt(p)
        p.wait(timeout=PROC_DEADLINE)
    text = out.text()
    if source == "pause-all":
        assert text.count("dispatch paused by") == 1 and ": maintenance" in text
        assert text.count("dispatch resumed") == 1
    else:
        assert text.count("schedule: holding tickets") == 1
        assert text.count("schedule: hold ended") == 1


def test_req259_merges_held(workspace, tmp_path, monkeypatch):
    ws = workspace()
    _require_approval(ws)
    write = _machine(tmp_path, monkeypatch)
    dump = tmp_path / "dump.jsonl"
    hook = tmp_path / "hook.py"
    hook.write_text(RECORD.format(dump=str(dump)), encoding="utf-8")
    first = _toolkit_ticket(ws, "Approved", hook)
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[first]["labels"]
    ws.orch("approve", first)
    second = _toolkit_ticket(ws, "Ready", hook)
    write(["merges"])
    for _ in range(3):
        assert f"{first}: merged" not in ws.orch("run", "--once")
    issues = ws.issues("csaf-toolkit")
    assert issues[first]["status"] != "closed" and "ready-to-merge" in issues[first]["labels"]
    assert second in [r["ticket"] for r in _lines(dump)]
    write([], "# lifted\n")
    assert f"{first}: merged into csaf-toolkit/" in ws.orch("run", "--once")
    assert ws.issues("csaf-toolkit")[first]["status"] == "closed"


def test_req259_pipeline_held_writes_nothing(workspace, tmp_path, monkeypatch):
    from tests.integration.test_pipeline_cli import REPO, _entry, _put, _setup
    from tests.integration.test_pipeline_cli import _state as pipe_state

    ws = _setup(workspace, steps=["human:review"])
    write = _machine(tmp_path, monkeypatch)
    ws.orch("run", "--once")  # first sight: the pipeline primes its state
    _put(ws, pipeline=_entry(steps=["human:review"], index=0, state="running", ticket=None))
    before = json.dumps(pipe_state(ws)["pipeline"], sort_keys=True)
    ids = set(ws.issues(REPO))
    write(["pipeline"])
    for _ in range(3):
        ws.orch("run", "--once")
    assert json.dumps(pipe_state(ws)["pipeline"], sort_keys=True) == before
    issues = ws.issues(REPO)
    assert set(issues) == ids  # no hold ticket
    assert not [i for i in issues.values() if "human-task" in i["labels"]]
    assert not [i for i in issues.values() if "held" in (i.get("labels") or [])]
    write([], "# lifted\n")
    ws.orch("run", "--once")
    assert [i for i in ws.issues(REPO).values() if "human-task" in i["labels"]]


def _approved(ws, tmp_path):
    """Two tickets: the first approved and ready to merge, the second waiting to start."""
    dump = tmp_path / "dump.jsonl"
    hook = tmp_path / "hook.py"
    hook.write_text(RECORD.format(dump=str(dump)), encoding="utf-8")
    first = _toolkit_ticket(ws, "Approved", hook)
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[first]["labels"]
    ws.orch("approve", first)
    second = _toolkit_ticket(ws, "Ready", hook)
    return first, second, dump


def _heads(ws):
    repo = ws.root / "csaf-toolkit"
    out = subprocess.run(
        ["git", "for-each-ref", "--format=%(refname) %(objectname)"],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return out.stdout


def test_req259_holds_combine_with_pause_all(workspace, tmp_path, monkeypatch):
    ws = workspace()
    _require_approval(ws)
    write = _machine(tmp_path, monkeypatch)
    first, second, dump = _approved(ws, tmp_path)
    ran = len(_lines(dump))
    write(["merges"])
    assert _run(ws, "pause", "--all").returncode == 0
    for _ in range(2):
        assert f"{first}: merged" not in ws.orch("run", "--once")
    issues = ws.issues("csaf-toolkit")
    assert issues[first]["status"] != "closed" and issues[second]["status"] == "open"
    assert len(_lines(dump)) == ran
    assert _run(ws, "unpause").returncode == 0
    assert f"{first}: merged" not in ws.orch("run", "--once")
    issues = ws.issues("csaf-toolkit")
    assert issues[first]["status"] != "closed"
    assert second in [r["ticket"] for r in _lines(dump)]
    write([], "# lifted\n")
    assert f"{first}: merged into csaf-toolkit/" in ws.orch("run", "--once")
    assert ws.issues("csaf-toolkit")[first]["status"] == "closed"


def test_req259_held_merge_keeps_approval_exactly(workspace, tmp_path, monkeypatch):
    ws = workspace()
    _require_approval(ws)
    write = _machine(tmp_path, monkeypatch)
    hook = tmp_path / "hook.py"
    hook.write_text(RECORD.format(dump=str(tmp_path / "dump.jsonl")), encoding="utf-8")
    first = _toolkit_ticket(ws, "Approved", hook)
    ws.orch("run", "--once")
    ws.orch("approve", first)
    key = f"csaf-toolkit:{first}"
    issue = ws.issues("csaf-toolkit")[first]
    assert issue["status"] != "closed" and "ready-to-merge" in issue["labels"]
    approval = json.loads(_state(ws).read_text(encoding="utf-8"))["approvals"][key]
    before = (issue, _heads(ws), sorted(ws.issues("csaf-toolkit")))  # taken before any held pass
    write(["merges"])
    for _ in range(3):
        assert f"{first}: merged" not in ws.orch("run", "--once")
        issues = ws.issues("csaf-toolkit")
        assert (issues[first], _heads(ws), sorted(issues)) == before
        assert json.loads(_state(ws).read_text(encoding="utf-8"))["approvals"][key] == approval
    assert "held" not in issues[first]["labels"]


def test_req259_hold_logged_once_per_change(workspace, tmp_path, monkeypatch):
    ws = workspace()
    write = _machine(tmp_path, monkeypatch)
    write(["merges"])
    p = _start_orch_bg(ws, "run")
    out = _OutputWatcher(p)
    try:
        out.wait_for("schedule: holding merges")
        time.sleep(5)  # five passes at poll_s = 1
        write(["merges", "pipeline"])
        out.wait_for("schedule: holding merges, pipeline")
        write([], "# lifted\n")
        out.wait_for("schedule: hold ended")
        time.sleep(2)
    finally:
        _send_interrupt(p)
        p.wait(timeout=PROC_DEADLINE)
    marks = [m for m in re.findall(r"schedule: (holding [a-z, ]+|hold ended)", out.text())]
    assert [m.strip() for m in marks] == [
        "holding merges",
        "holding merges, pipeline",
        "hold ended",
    ]


def test_req259_gate_debt_and_notifications_not_held(workspace, tmp_path, monkeypatch):
    from beads_orch.platform import journal
    from beads_orch.platform.config import C

    ws = workspace()
    path = ws.sys / "orch.toml"
    text = path.read_text(encoding="utf-8")
    old = 'test_command = "true"\n'
    assert old in text
    path.write_text(
        text.replace(old, old + "gate_target_s = 1\ngate_target_window = 1\n", 1),
        encoding="utf-8",
    )
    write = _machine(tmp_path, monkeypatch)
    write(["tickets", "merges", "pipeline"])
    C.__init__()
    C.load(path)
    start = datetime.now(UTC) - timedelta(minutes=5)
    assert journal.append_gate(
        ticket="t1",
        repo="csaf-toolkit",
        stage="merge",
        rerun_of=None,
        command="true",
        start=start,
        end=start + timedelta(seconds=200),
        duration_s=200,
        outcome="passed",
        flaky=False,
        scope="full",
    )
    ws.orch("run", "--once")
    debt = [i for i in ws.issues("csaf-toolkit").values() if "gate-debt" in (i.get("labels") or [])]
    assert len(debt) == 1


def _hold(**kw):
    since = datetime.now(UTC).replace(microsecond=0).isoformat()
    return {"by": "me", "since": since, "until": None, "reason": "why"} | kw


def _past():
    return (datetime.now(UTC) - timedelta(minutes=5)).isoformat()


_HELD = "held"
_STARTS = "starts"


@pytest.mark.parametrize(
    ("field", "outcome"),
    [
        (_hold(), _HELD),
        (_hold(until=_past()), _STARTS),
        (_hold(until="garbage"), _STARTS),
    ],
    ids=["active", "expired", "until-garbage"],
)
def test_req189_a_c_d_hold_stops_every_start_and_malformed_or_expired_holds_nothing(
    workspace, tmp_path, field, outcome
):
    ws = workspace()
    dump = tmp_path / "dump.jsonl"
    hook = tmp_path / "hook.py"
    hook.write_text(RECORD.format(dump=str(dump)), encoding="utf-8")
    ready = _toolkit_ticket(ws, "Ready", hook)
    ws.bd(
        "sys", "create", "WP", "-t", "feature", "-l", "role:delegate,repo:csaf-toolkit", "-d", "x"
    )
    state = _state(ws)
    state.parent.mkdir(exist_ok=True)
    state.write_text(json.dumps({"dispatch_pause": field}), encoding="utf-8")
    out = ws.orch("run", "--once")
    epics = [x for x in ws.issues("csaf-toolkit").values() if x["issue_type"] == "epic"]
    started = ready in [r["ticket"] for r in _lines(dump)]
    if outcome == _HELD:
        assert out.count("dispatch paused by me until orch unpause: why") == 1
        assert not started and epics == []
        assert ws.issues("csaf-toolkit")[ready]["status"] == "open"
    else:
        assert "dispatch paused" not in out
        assert started, out
        assert len(epics) == 1, "the agentless delegate ticket starts when nothing holds"
        if field == _hold(until=_past()):
            assert "dispatch resumed" not in out
        else:
            assert out.count("state: malformed dispatch_pause; treated as absent") <= 1
    # the loop never writes or removes the field (REQ-189 (d))
    assert json.loads(state.read_text(encoding="utf-8"))["dispatch_pause"] == field


def test_req189_f_reason_with_escape_and_newline_is_one_clean_line_in_log_and_status(workspace):
    ws = workspace()
    state = _state(ws)
    state.parent.mkdir(exist_ok=True)
    field = _hold(by="b\x1b[2Jy", reason="a\x1b[31mb\nFORGED: dispatch resumed\r")
    state.write_text(json.dumps({"dispatch_pause": field}), encoding="utf-8")
    out = ws.orch("run", "--once")
    lines = [x for x in out.splitlines() if "dispatch paused by" in x]
    assert len(lines) == 1
    assert lines[0].endswith("by b?[2Jy until orch unpause: a[31mbFORGED: dispatch resumed")
    assert "\x1b" not in out and "\r" not in out
    assert "dispatch resumed" not in out.replace("FORGED: dispatch resumed", "")
    status = ws.orch("status")
    hold = [x for x in status.splitlines() if x.startswith("Dispatch paused by")]
    assert hold == [
        f"Dispatch paused by b?[2Jy since {field['since']} until orch unpause: "
        "a[31mbFORGED: dispatch resumed"
    ]
    assert "\x1b" not in status and "\r" not in status


def test_req258_broken_file_at_startup_exits_2(workspace, tmp_path, monkeypatch):
    settings = tmp_path / "machine.toml"
    settings.write_text("[profiles.office]\nnice = 25\n", encoding="utf-8")
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(settings))
    ws = workspace()
    before = ws.issues("csaf-toolkit")
    out = _run(ws, "run", "--once")
    assert out.returncode == 2
    assert str(settings) in out.stderr and "nice" in out.stderr
    assert ws.issues("csaf-toolkit") == before
    assert not (ws.sys / ".orchestra" / "runs").exists()


def test_req258_startup_error_dispatches_nothing_for_unreadable_path(
    workspace, tmp_path, monkeypatch
):
    settings = tmp_path / "machine.toml"
    settings.mkdir()
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(settings))
    ws = workspace()
    before = ws.issues("csaf-toolkit")
    out = _run(ws, "run", "--once")
    assert out.returncode == 2
    assert str(settings) in out.stderr
    assert ws.issues("csaf-toolkit") == before
    assert not (ws.sys / ".orchestra" / "runs").exists()


def test_req255_agentcli_does_not_import_schedule():
    import beads_orch

    src = os.path.dirname(next(iter(beads_orch.__path__)))
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import beads_orch.app.cli.agent; "
        "sys.exit(1 if 'beads_orch.platform.schedule' in sys.modules else 0)"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", code, os.path.abspath(src)], capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
