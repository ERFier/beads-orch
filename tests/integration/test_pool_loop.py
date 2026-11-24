"""The loop runs its work as jobs in a worker pool (ADR-0046 Decisions 1 to 3, REQ-263/264).

The tool command and the merge gate are test-written wrappers that append start and end events
and wait for marker files the test creates, so concurrency shows in the order of the events,
never in durations.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from tests.conftest import PROC_DEADLINE
from tests.e2e.test_flow import (
    _alive,
    _interrupt_twice,
    _OutputWatcher,
    _send_interrupt,
    _start_orch_bg,
    _wait_aborted,
    _wait_gone,
)
from tests.integration.test_pipeline_release import FAKE_TOWNCRIER, PYPROJECT

pytestmark = pytest.mark.component("dispatch")

DB = "csaf-toolkit"
WAIT_S = 60  # fails a hang; nothing is timed

AGENT_WRAPPER = """\
import os, sys, time
tid = os.environ["ORCH_TICKET"]
def log(what):
    with open({events!r}, "a", encoding="utf-8") as f:
        f.write(what + " " + tid + "\\n")
log("start")
with open({events!r} + ".pid-" + tid, "w", encoding="utf-8") as f:
    f.write(str(os.getpid()))
deadline = time.monotonic() + 120
while not os.path.exists(os.path.join({go!r}, tid)) and time.monotonic() < deadline:
    time.sleep(0.05)
log("end")
os.execvp("agent", ["agent", *sys.argv[1:]])
"""

# A merge gate: with `hold` it stays 1.5 s inside the gate so an overlapping gate would show in
# the events; with a marker it waits for the file the test creates.
GATE_WRAPPER = """\
import os, subprocess, sys, time
who = subprocess.run(["git", "log", "-1", "--format=%s"], capture_output=True, text=True).stdout
def log(what):
    with open({events!r}, "a", encoding="utf-8") as f:
        f.write(what + " " + who.strip().replace(" ", "_") + "\\n")
log("gate-start")
with open({events!r} + ".pid", "w", encoding="utf-8") as f:
    f.write(str(os.getpid()))
if {marker!r}:
    deadline = time.monotonic() + 120
    while not os.path.exists({marker!r}) and time.monotonic() < deadline:
        time.sleep(0.05)
else:
    time.sleep(1.5)
log("gate-end")
"""


@pytest.fixture(autouse=True)
def _no_leftovers():
    procs: list[subprocess.Popen] = []
    yield procs
    for p in procs:
        if p.poll() is None:
            p.kill()
        p.communicate()
    assert not [t for t in threading.enumerate() if t.name.startswith("orch-job-")]


def _settings(tmp_path, monkeypatch, max_parallel, *, max_gates=None, profile="p"):
    path = tmp_path / "machine.toml"
    gates = f"max_gates = {max_gates}\n" if max_gates else ""
    path.write_text(
        f'[schedule]\ndefault_profile = "{profile}"\n'
        f"[profiles.{profile}]\nmax_parallel = {max_parallel}\n{gates}",
        encoding="utf-8",
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(path))
    return path


def _wrap_tool(ws, tmp_path):
    events, go = tmp_path / "events", tmp_path / "go"
    go.mkdir()
    script = tmp_path / "wrap_agent.py"
    script.write_text(AGENT_WRAPPER.format(events=str(events), go=str(go)), encoding="utf-8")
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    old = '[tools.qwen]\ncmd = ["agent", "-p", "{prompt}"]'
    assert old in text
    new = f'[tools.qwen]\ncmd = ["{sys.executable}", "{script}", "-p", "{{prompt}}"]'
    toml.write_text(text.replace(old, new), encoding="utf-8")
    return events, go


def _events(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []


def _wait(cond, p, what, out=None):
    deadline = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        if cond():
            return
        if p.poll() is not None:
            break
        time.sleep(0.05)
    extra = out.text() + out.err_text() if out is not None and p.poll() is not None else ""
    raise AssertionError(f"{what} did not happen (orch exit {p.poll()}):\n{extra}")


def _ticket(ws, title, db=DB):
    return ws.bd(
        db,
        "create",
        title,
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        '{"test": "true"}',
        "-p",
        "1",
    )["id"]


def _go(go: Path, *tids):
    for tid in tids:
        (go / tid).write_text("", encoding="utf-8")


def _finish(p, out):
    deadline = time.monotonic() + PROC_DEADLINE
    while p.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    assert p.poll() == 0, f"orch exited {p.poll()}:\n{out.text()}\n{out.err_text()}"


def test_req263_two_tickets_at_once(workspace, tmp_path, monkeypatch, _no_leftovers):
    ws = workspace()
    _settings(tmp_path, monkeypatch, 2)
    events, go = _wrap_tool(ws, tmp_path)
    a, b = _ticket(ws, "A"), _ticket(ws, "B")
    p = _start_orch_bg(ws, "run", "--once")
    _no_leftovers.append(p)
    out = _OutputWatcher(p)
    # B's agent starts while A's still waits on its marker.
    _wait(lambda: {f"start {a}", f"start {b}"} <= set(_events(events)), p, "both agents start", out)
    assert not any(e.startswith("end") for e in _events(events))
    _go(go, a, b)
    _finish(p, out)
    assert sorted(_events(events)) == sorted([f"start {a}", f"start {b}", f"end {a}", f"end {b}"])


def test_req263_default_stays_serial(workspace, tmp_path, monkeypatch, _no_leftovers):
    ws = workspace()
    monkeypatch.delenv("ORCH_MACHINE_CONFIG", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "no-config"))
    events, go = _wrap_tool(ws, tmp_path)
    a, b = _ticket(ws, "A"), _ticket(ws, "B")
    p = _start_orch_bg(ws, "run", "--once")
    _no_leftovers.append(p)
    out = _OutputWatcher(p)
    _wait(lambda: any(e.startswith("start") for e in _events(events)), p, "first start", out)
    first = _events(events)[0].split()[1]
    other = b if first == a else a
    _go(go, a, b)
    _finish(p, out)
    assert _events(events) == [f"start {first}", f"end {first}", f"start {other}", f"end {other}"]


def _wip_limit(ws, limit):
    """Set `[general] wip_limit`; these tests are about slots, not the WIP hold."""
    cfg = ws.sys / "orch.toml"
    cfg.write_text(
        cfg.read_text().replace("max_attempts = 2\n", f"max_attempts = 2\nwip_limit = {limit}\n"),
        encoding="utf-8",
    )


def test_req263_limit_lowered_while_jobs_run(workspace, tmp_path, monkeypatch, _no_leftovers):
    ws = workspace()
    _wip_limit(ws, 0)
    settings = _settings(tmp_path, monkeypatch, 2)
    events, go = _wrap_tool(ws, tmp_path)
    for t in ("A", "B"):
        _ticket(ws, t)
    c = _ticket(ws, "C")
    p = _start_orch_bg(ws, "run", "--once")
    _no_leftovers.append(p)
    out = _OutputWatcher(p)
    _wait(lambda: len(_events(events)) == 2, p, "two agents start", out)
    started = [e.split()[1] for e in _events(events)]
    assert c not in started
    # A new profile name is logged at the top of the next pass, which one ended job triggers.
    settings.write_text(
        '[schedule]\ndefault_profile = "slow"\n[profiles.slow]\nmax_parallel = 1\n',
        encoding="utf-8",
    )
    first, second = started
    _go(go, first)
    out.wait_for("profile slow", timeout=WAIT_S)
    assert f"end {second}" not in _events(events)
    _go(go, second, c)
    _finish(p, out)
    ev = _events(events)
    # Both running jobs finished; the third started only after one of them was left.
    assert ev.index(f"start {c}") > ev.index(f"end {second}")
    assert ev.index(f"start {c}") > ev.index(f"end {first}")


def test_req264_ticket_not_started_twice(workspace, tmp_path, monkeypatch, _no_leftovers):
    ws = workspace()
    _settings(tmp_path, monkeypatch, 2)
    events, go = _wrap_tool(ws, tmp_path)
    a = _ticket(ws, "A")
    p = _start_orch_bg(ws, "run", "--once")
    _no_leftovers.append(p)
    out = _OutputWatcher(p)
    _wait(lambda: f"start {a}" in _events(events), p, "A starts", out)
    # While A's job runs the loop passes over A's still-ready row and a free slot.
    _go(go, a)
    _finish(p, out)
    assert _events(events) == [f"start {a}", f"end {a}"]


def _two_ready_to_merge(ws, tickets):
    """Run the tickets to ready-to-merge and approve them, serially and without wrappers."""
    ws.orch("run", "--once")
    ids = ws.approve_all()
    assert len(ids) == tickets, ids
    return ids


def _wrap_gate(ws, tmp_path, marker=""):
    events = tmp_path / "gate-events"
    script = tmp_path / "wrap_gate.py"
    script.write_text(GATE_WRAPPER.format(events=str(events), marker=marker), encoding="utf-8")
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    text = re.sub(r'test_command = "true"', f'test_command = "{sys.executable} {script}"', text)
    toml.write_text(text, encoding="utf-8")
    return events


def test_req264_merges_into_one_target_in_order(workspace, tmp_path, monkeypatch, _no_leftovers):
    ws = workspace()
    for t in ("A", "B"):
        _ticket(ws, t)
    ids = _two_ready_to_merge(ws, 2)
    _settings(tmp_path, monkeypatch, 2, max_gates=2)
    events = _wrap_gate(ws, tmp_path)
    p = _start_orch_bg(ws, "run", "--once")
    _no_leftovers.append(p)
    out = _OutputWatcher(p)
    _finish(p, out)
    ev = [e.split()[0] for e in _events(events)]
    assert ev.count("gate-start") >= 2, (ev, ids)
    # Gates of the two merges into one target never overlap.
    assert ev == ["gate-start", "gate-end"] * (len(ev) // 2)


def test_req264_review_job_only_queues_the_merge(workspace, tmp_path, monkeypatch, _no_leftovers):
    """Review jobs mark the unit ready-to-merge; the merge job merges under the target key."""
    ws = workspace()
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    toml.write_text(text.replace("require_approval = true", "require_approval = false", 1))
    for t in ("A", "B"):
        _ticket(ws, t)
    _settings(tmp_path, monkeypatch, 2, max_gates=2)
    marker = tmp_path / "gate-go"
    events = _wrap_gate(ws, tmp_path, str(marker))
    p = _start_orch_bg(ws, "run", "--once")
    _no_leftovers.append(p)
    out = _OutputWatcher(p)
    _wait(lambda: len(_events(events)) >= 1, p, "first merge gate starts", out)
    time.sleep(1)  # a negative: no second gate may start next to the first
    assert [e.split()[0] for e in _events(events)] == ["gate-start"]
    assert re.search(r" merge .*merging \S+", ws.orch("status")), "merge job marker missing"
    marker.write_text("", encoding="utf-8")
    _finish(p, out)
    # A unit queued while the first merge ran waits for a later merge job; one more pass drains
    # it, so the test does not depend on how far the first `--once` pass gets.
    ws.orch("run", "--once")
    ev = [e.split()[0] for e in _events(events)]
    assert ev.count("gate-start") >= 2
    assert ev == ["gate-start", "gate-end"] * (len(ev) // 2)
    assert not ws.open_ids(DB)


def test_req264_merges_into_different_targets_at_once(
    workspace, tmp_path, monkeypatch, _no_leftovers
):
    ws = workspace()
    _ticket(ws, "A", DB)
    _ticket(ws, "B", "csaf-pipeline")
    _two_ready_to_merge(ws, 2)
    _settings(tmp_path, monkeypatch, 2, max_gates=2)
    marker = tmp_path / "gate-go"
    events = _wrap_gate(ws, tmp_path, str(marker))
    p = _start_orch_bg(ws, "run", "--once")
    _no_leftovers.append(p)
    out = _OutputWatcher(p)
    _wait(lambda: len(_events(events)) >= 2, p, "two gates start", out)
    assert [e.split()[0] for e in _events(events)[:2]] == ["gate-start", "gate-start"]
    marker.write_text("", encoding="utf-8")
    _finish(p, out)


def _gate_waits_run(ws, tmp_path, monkeypatch, procs):
    """A's merge gate runs, B's attempt gate waits for it, C is ready: C's agent must start.

    Returns (agent events, gate events, orch output, B, C) after C's agent started and before the
    marker is released; the caller asserts, then `_release` ends the run.
    """
    _wip_limit(ws, 0)
    _ticket(ws, "A")
    _two_ready_to_merge(ws, 1)
    _settings(tmp_path, monkeypatch, 2, max_gates=1)
    marker = tmp_path / "gate-go"
    gates = _wrap_gate(ws, tmp_path, str(marker))
    events, go = _wrap_tool(ws, tmp_path)
    t1, t2 = _ticket(ws, "B"), _ticket(ws, "C")
    p = _start_orch_bg(ws, "run", "--once")
    procs.append(p)
    out = _OutputWatcher(p)
    _wait(lambda: any(e.startswith("start") for e in _events(events)), p, "first agent", out)
    b = _events(events)[0].split()[1]
    c = t2 if b == t1 else t1
    _wait(lambda: _events(gates) == ["gate-start A"], p, "A's merge gate starts", out)
    _go(go, b)  # B's agent ends; its attempt gate finds max_gates reached and parks the job
    _wait(lambda: f"start {c}" in _events(events), p, "C's agent starts", out)
    return events, gates, go, marker, p, out, b, c


def _release(go, marker, p, out, *tids):
    _go(go, *tids)
    marker.write_text("", encoding="utf-8")
    _finish(p, out)


def test_req508_agent_starts_while_a_gate_waits(workspace, tmp_path, monkeypatch, _no_leftovers):
    ws = workspace()
    events, gates, go, marker, p, out, b, c = _gate_waits_run(
        ws, tmp_path, monkeypatch, _no_leftovers
    )
    # C's agent started while A's gate still holds the only gate slot and B's gate waits.
    assert [e.split()[0] for e in _events(gates)] == ["gate-start"]
    assert f"end {c}" not in _events(events)
    _release(go, marker, p, out, c)
    text = out.text() + out.err_text()
    assert len(re.findall(rf"{b}: attempt gate waits: max_gates 1 reached", text)) == 1, text


def test_req265_second_gate_waits(workspace, tmp_path, monkeypatch, _no_leftovers):
    ws = workspace()
    events, gates, go, marker, p, out, b, c = _gate_waits_run(
        ws, tmp_path, monkeypatch, _no_leftovers
    )
    # B is parked, so another ticket's job started in its slot; B's gate has not ended.
    assert [e.split()[0] for e in _events(gates)] == ["gate-start"]
    _release(go, marker, p, out, c)
    ev = [e.split()[0] for e in _events(gates)]
    assert ev == ["gate-start", "gate-end"]  # A's merge gate, never overlapped
    lines = (out.text() + out.err_text()).splitlines()

    def at(needle):
        return next(i for i, line in enumerate(lines) if needle in line)

    assert at(f"{c} (") < at("merge gate passed") < at(f"{b}: attempt gate passed")


def _hold_profile(ws, settings):
    # Replace the file atomically: a reload must never read a half-written profile.
    tmp = settings.with_name("machine.toml.new")
    tmp.write_text(
        '[schedule]\ndefault_profile = "hold"\n'
        '[profiles.hold]\nmax_parallel = 2\nhold = ["tickets"]\n',
        encoding="utf-8",
    )
    os.replace(tmp, settings)
    return "holding tickets"


def _pause_all(ws, settings):
    ws.orch("pause", "--all")
    return "dispatch paused"


@pytest.mark.parametrize("how", [_pause_all, _hold_profile], ids=["pause-all", "profile-hold"])
def test_req263_hold_stops_new_starts_not_the_running_job(
    workspace, tmp_path, monkeypatch, _no_leftovers, how
):
    ws = workspace()
    settings = _settings(tmp_path, monkeypatch, 2)
    events, go = _wrap_tool(ws, tmp_path)
    a = _ticket(ws, "A")
    p = _start_orch_bg(ws, "run", "--once")
    _no_leftovers.append(p)
    out = _OutputWatcher(p)
    _wait(lambda: f"start {a}" in _events(events), p, "A starts", out)
    # B is created only once a pass logged the hold: a pass already under way would offer it.
    out.wait_for(how(ws, settings), timeout=WAIT_S)
    b = _ticket(ws, "B")
    _go(go, a, b)
    _finish(p, out)
    # A ran to its end; B, ready while the hold applied and a slot was free, never started.
    assert _events(events) == [f"start {a}", f"end {a}"]


@pytest.mark.parametrize("limit", [2, 1])
def test_req263_wip_limit_counts_running_new_ticket_jobs(
    workspace, tmp_path, monkeypatch, _no_leftovers, limit
):
    ws = workspace()
    cfg = ws.sys / "orch.toml"
    cfg.write_text(
        cfg.read_text().replace("max_attempts = 2\n", f"max_attempts = 2\nwip_limit = {limit}\n"),
        encoding="utf-8",
    )
    _settings(tmp_path, monkeypatch, 2)
    events, go = _wrap_tool(ws, tmp_path)
    a, b = _ticket(ws, "A"), _ticket(ws, "B")
    p = _start_orch_bg(ws, "run", "--once")
    _no_leftovers.append(p)
    out = _OutputWatcher(p)
    if limit == 2:
        # each start counts: two starts reach the limit of 2, so both run concurrently
        _wait(lambda: {f"start {a}", f"start {b}"} <= set(_events(events)), p, "both start", out)
    else:
        # the first start counts as running new work: the second ticket waits
        out.wait_for("new work waits: 0 in review, 0 queued for merge, 1 new running, wip_limit 1")
        _wait(lambda: any(e.startswith("start ") for e in _events(events)), p, "one start", out)
        started = [e for e in _events(events) if e.startswith("start ")]
        assert len(started) == 1
    _go(go, a, b)
    _finish(p, out)


def test_req264_ticket_merged_by_a_merge_job_is_not_started_or_merged_again(
    workspace, tmp_path, monkeypatch, _no_leftovers
):
    ws = workspace()
    a = _ticket(ws, "A")
    assert _two_ready_to_merge(ws, 1) == [a]
    _settings(tmp_path, monkeypatch, 3, max_gates=2)
    marker = tmp_path / "gate-go"
    gates = _wrap_gate(ws, tmp_path, str(marker))
    events, go = _wrap_tool(ws, tmp_path)
    p = _start_orch_bg(ws, "run", "--once")
    _no_leftovers.append(p)
    out = _OutputWatcher(p)
    _wait(lambda: any(e.startswith("gate-start") for e in _events(gates)), p, "gate starts", out)
    # A free slot and a second ticket: the loop keeps passing while the merge job holds A.
    c = _ticket(ws, "C")
    _wait(lambda: f"start {c}" in _events(events), p, "C starts beside the merge", out)
    _go(go, c)
    _wait(lambda: f"end {c}" in _events(events), p, "C ends", out)
    marker.write_text("", encoding="utf-8")
    _finish(p, out)
    assert not any(e.endswith(f" {a}") for e in _events(events))
    assert [e.split()[0] for e in _events(gates)].count("gate-start") == 1


def test_req263_wip_limit_holds_back_a_start_while_tickets_wait_in_review(
    workspace, tmp_path, monkeypatch, _no_leftovers
):
    ws = workspace()
    _wip_limit(ws, 0)  # both tickets must run to review first
    r1, r2 = _ticket(ws, "R1"), _ticket(ws, "R2")
    ws.orch("run", "--once")  # both now wait for review: at the limit below
    cfg = ws.sys / "orch.toml"
    cfg.write_text(cfg.read_text().replace("wip_limit = 0", "wip_limit = 1"), encoding="utf-8")
    pending = ws.orch("pending")
    assert r1 in pending and r2 in pending
    _settings(tmp_path, monkeypatch, 2)
    events, go = _wrap_tool(ws, tmp_path)
    b = _ticket(ws, "B")
    p = _start_orch_bg(ws, "run", "--once")
    _no_leftovers.append(p)
    out = _OutputWatcher(p)
    _finish(p, out)
    # A slot was free all along, yet B is held back by the two tickets waiting in review.
    assert not any(e.endswith(f" {b}") for e in _events(events))


def _tool_limit(ws, limit):
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    old = "[tools.qwen]\n"
    assert old in text
    toml.write_text(text.replace(old, f"{old}max_parallel = {limit}\n", 1), encoding="utf-8")


def test_req272_first_interrupt_with_a_start_waiting_for_admission(
    workspace, tmp_path, monkeypatch, _no_leftovers
):
    ws = workspace()
    _settings(tmp_path, monkeypatch, 2)
    events, go = _wrap_tool(ws, tmp_path)
    _tool_limit(ws, 1)  # the second ticket's job waits inside its admission
    a = _ticket(ws, "A")
    b = _ticket(ws, "B")
    p = _start_orch_bg(ws, "run")
    _no_leftovers.append(p)
    out = _OutputWatcher(p)
    _wait(
        lambda: (
            any("waits: tool" in x for x in out.lines)
            and len([event for event in _events(events) if event.startswith("start ")]) == 1
        ),
        p,
        "one start waits while the other agent has started",
        out,
    )
    first = _events(events)
    assert len(first) == 1 and first[0].startswith("start "), first
    running, waiting = first[0].split()[1], a if first[0].split()[1] == b else b
    _send_interrupt(p)
    _wait(
        lambda: any(
            "] stopping after" in line and running in line and waiting in line for line in out.lines
        ),
        p,
        "stopping line names both the running and waiting jobs",
        out,
    )
    stopping = next(x for x in out.lines if "] stopping after" in x)
    assert running in stopping and waiting in stopping, stopping  # every running job is named
    _go(go, running, waiting)
    _finish(p, out)
    # The waiting start never started its agent.
    assert _events(events) == [f"start {running}", f"end {running}"]


def _develop(ws, db=DB):
    return subprocess.run(
        ["git", "rev-parse", "develop"],
        cwd=ws.root / db,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _pid(path: Path) -> int:
    return int(path.read_text(encoding="utf-8"))


@pytest.mark.skipif(sys.platform == "win32", reason="the abort path needs POSIX signal semantics")
def test_req272_second_interrupt_in_a_merge_gate_leaves_the_target_unmoved(
    workspace, tmp_path, monkeypatch, _no_leftovers
):
    ws = workspace()
    a = _ticket(ws, "A")
    assert _two_ready_to_merge(ws, 1) == [a]
    before = _develop(ws)
    marker = tmp_path / "gate-go"
    _wrap_gate(ws, tmp_path, str(marker))
    p = _start_orch_bg(ws, "run")
    _no_leftovers.append(p)
    out = _OutputWatcher(p)
    pidfile = tmp_path / "gate-events.pid"
    _wait(lambda: pidfile.exists() and pidfile.stat().st_size > 0, p, "gate runs", out)
    pid = _pid(pidfile)
    _interrupt_twice(p, out)
    _wait_aborted(p, out)
    assert p.returncode == 130, out.text() + out.err_text()
    assert _wait_gone(pid)  # the registered gate group was killed
    assert _develop(ws) == before
    assert ws.issues(DB)[a]["status"] != "closed"
    # The merge runs again at the next start.
    marker.write_text("", encoding="utf-8")
    ws.orch("run", "--once")
    assert ws.issues(DB)[a]["status"] == "closed"
    assert _develop(ws) != before


@pytest.mark.skipif(sys.platform == "win32", reason="the abort path needs POSIX signal semantics")
def test_req272_second_interrupt_leaves_no_agent_process_alive(
    workspace, tmp_path, monkeypatch, _no_leftovers
):
    ws = workspace()
    _settings(tmp_path, monkeypatch, 2)
    events, go = _wrap_tool(ws, tmp_path)
    tids = [_ticket(ws, "A"), _ticket(ws, "B")]
    p = _start_orch_bg(ws, "run")
    _no_leftovers.append(p)
    out = _OutputWatcher(p)
    pidfiles = [Path(f"{events}.pid-{t}") for t in tids]
    _wait(lambda: all(f.exists() and f.stat().st_size for f in pidfiles), p, "both run", out)
    pids = [_pid(f) for f in pidfiles]
    assert all(_alive(x) for x in pids)
    _interrupt_twice(p, out)
    _wait_aborted(p, out)
    assert p.returncode == 130, out.text() + out.err_text()
    assert all(_wait_gone(x) for x in pids)
    assert [ws.issues(DB)[t]["status"] for t in tids] == ["open", "open"]


# A gate that logs its commit subject and waits for `go/<subject>` when the test made
# `hold-<subject>` in `go`, or `hold-merges` and the subject is not the release gate's ("change").
SUBJECT_GATE = """\
import os, subprocess, time
who = subprocess.run(["git", "log", "-1", "--format=%s"], capture_output=True, text=True).stdout
who = who.strip().replace(" ", "_").replace("/", "_")
def log(what):
    with open({events!r}, "a", encoding="utf-8") as f:
        f.write(what + " " + who + "\\n")
tags = subprocess.run(["git", "tag", "-l"], capture_output=True, text=True).stdout.split()
with open({events!r} + ".tags-" + who, "w", encoding="utf-8") as f:
    f.write(" ".join(tags))
log("gate-start")
held = os.path.exists(os.path.join({go!r}, "hold-" + who))
if held or (who != "change" and os.path.exists(os.path.join({go!r}, "hold-merges"))):
    deadline = time.monotonic() + 120
    while not os.path.exists(os.path.join({go!r}, who)) and time.monotonic() < deadline:
        time.sleep(0.05)
log("gate-end")
"""
REPO_RELEASE = "csaf-toolkit"
RELEASE_WAITS = f"pipeline {REPO_RELEASE}: release waits for the merge queue of develop"


def _toolkit(ws, *args):
    return subprocess.run(
        ["git", *args], cwd=ws.root / REPO_RELEASE, capture_output=True, text=True, check=True
    ).stdout.strip()


def _release_setup(ws, tmp_path, tickets, approve=None):
    """Tickets ready to merge plus a pipeline entry about to release; gates log by subject."""
    bindir = tmp_path / "bin"
    tc = bindir / "towncrier"
    tc.write_text(FAKE_TOWNCRIER, encoding="utf-8")
    tc.chmod(0o755)
    repo = ws.root / REPO_RELEASE
    _toolkit(ws, "tag", "-a", "v0.1.0", "-m", "old", "main")
    (repo / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    (repo / "changelog.d").mkdir()
    (repo / "changelog.d" / "+c.added.md").write_text("A feature.\n", encoding="utf-8")
    _toolkit(ws, "add", ".")
    _toolkit(ws, "commit", "-qm", "change")
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8")
        + f'\n[repos.{REPO_RELEASE}.pipeline]\nsteps = ["release"]\n'
        + 'release_branch = "main"\n',
        encoding="utf-8",
    )
    ids = [_ticket(ws, t) for t in tickets]
    ws.orch("run", "--once")
    ws.orch("approve", *ids[: len(ids) if approve is None else approve])
    path = ws.sys / ".orchestra" / "state.json"
    s = json.loads(path.read_text(encoding="utf-8"))
    s["pipeline"][REPO_RELEASE].update(
        run="r1",
        steps=["release"],
        index=0,
        state="running",
        name="my-change",
        commit=_toolkit(ws, "rev-parse", "develop"),
    )
    path.write_text(json.dumps(s), encoding="utf-8")
    events, go = tmp_path / "gate-events", tmp_path / "gate-go"
    go.mkdir()
    script = tmp_path / "wrap_gate.py"
    script.write_text(SUBJECT_GATE.format(events=str(events), go=str(go)), encoding="utf-8")
    text = toml.read_text(encoding="utf-8")
    text = re.sub(
        r'(\[repos.csaf-toolkit\]\n(?:.*\n)*?)test_command = "true"',
        lambda m: (
            m.group(1) + f'gate_setup = "export PATH={bindir}:$PATH"\n'
            f'test_command = "{sys.executable} {script}"'
        ),
        text,
        count=1,
    )
    toml.write_text(text, encoding="utf-8")
    return events, go


def _gates(events):
    return [tuple(e.split()) for e in _events(events)]


def _start_release_run(  # a third slot: the summary job must not take the pipeline's
    ws, tmp_path, monkeypatch, procs, tickets, holds, max_parallel=3, approve=None, once=True
):
    events, go = _release_setup(ws, tmp_path, tickets, approve)
    _settings(tmp_path, monkeypatch, max_parallel, max_gates=2)
    for name in holds:
        (go / name).write_text("", encoding="utf-8")
    p = _start_orch_bg(ws, "run", *(["--once"] if once else []))
    procs.append(p)
    return events, go, p, _OutputWatcher(p)


def _merge_subjects(events):
    return list(dict.fromkeys(w for k, w in _gates(events) if k == "gate-start" and w != "change"))


def _assert_released(ws):
    assert _toolkit(ws, "tag", "-l") == "v0.1.0\nv0.2.0"
    _toolkit(ws, "merge-base", "--is-ancestor", "main", "develop")
    assert _toolkit(ws, "rev-parse", "v0.2.0^{commit}") == _toolkit(ws, "rev-parse", "main")


def test_req292_merge_waits_for_the_release(workspace, tmp_path, monkeypatch, _no_leftovers):
    ws = workspace()
    events, go, p, out = _start_release_run(
        ws,
        tmp_path,
        monkeypatch,
        _no_leftovers,
        ["A", "B"],
        ["hold-change", "hold-merges"],
        approve=1,
        once=False,  # B's approval arrives mid-run; a `--once` pass may end before it is read
    )
    _wait(lambda: len(_merge_subjects(events)) == 1, p, "the first merge gate starts", out)
    (first,) = _merge_subjects(events)
    (go / "change").write_text("", encoding="utf-8")
    _wait(lambda: RELEASE_WAITS in out.text(), p, "release waits", out)
    assert _toolkit(ws, "tag", "-l") == "v0.1.0"  # nothing is tagged while the merge gate runs
    # B is ready while the release waits; the loop's own state save can drop an approval written
    # at the same moment, so the approval is repeated until the state keeps it.
    (b,) = [x for x in ws.issues(REPO_RELEASE) if x.endswith("-002")]
    state = ws.sys / ".orchestra" / "state.json"
    for _ in range(20):
        ws.orch("approve", b)
        if f"{REPO_RELEASE}:{b}" in json.loads(state.read_text(encoding="utf-8"))["approvals"]:
            break
    (go / first).write_text("", encoding="utf-8")
    _wait(lambda: len(_merge_subjects(events)) == 2, p, "the second merge gate starts", out)
    # B's merge gate started only after the release step tagged v0.2.0.
    second = _merge_subjects(events)[1]
    assert "v0.2.0" in Path(f"{events}.tags-{second}").read_text(encoding="utf-8").split()
    assert "run r1 finished" in out.text()
    _assert_released(ws)
    (go / second).write_text("", encoding="utf-8")
    _wait(lambda: out.text().count("(approved by") == 2, p, "B merged", out)
    p.send_signal(signal.SIGINT)
    _finish(p, out)
    assert _gates(events).count(("gate-start", first)) == 1  # A merges without a second gate


def test_req292_release_gate_runs_next_to_merges(workspace, tmp_path, monkeypatch, _no_leftovers):
    ws = workspace()
    events, go, p, out = _start_release_run(
        ws, tmp_path, monkeypatch, _no_leftovers, ["A"], ["hold-change"]
    )
    _wait(
        lambda: (
            ("gate-start", "change") in _gates(events)
            and any(k == "gate-end" and w != "change" for k, w in _gates(events))
        ),
        p,
        "the release gate starts and a merge gate ends",
        out,
    )
    assert ("gate-end", "change") not in _gates(events)  # the release gate is still held
    (go / "change").write_text("", encoding="utf-8")
    _finish(p, out)
    _assert_released(ws)


def test_req292_one_job_at_a_time_never_waits(workspace, tmp_path, monkeypatch, _no_leftovers):
    ws = workspace()
    events, go, p, out = _start_release_run(
        ws, tmp_path, monkeypatch, _no_leftovers, ["A"], [], max_parallel=1
    )
    _finish(p, out)
    assert "release waits for the merge queue" not in out.text()
    _assert_released(ws)


@pytest.mark.skipif(sys.platform == "win32", reason="the abort path needs POSIX signal semantics")
def test_req292_second_interrupt_while_the_release_waits_moves_nothing(
    workspace, tmp_path, monkeypatch, _no_leftovers
):
    ws = workspace()
    events, go, p, out = _start_release_run(
        ws, tmp_path, monkeypatch, _no_leftovers, ["A"], ["hold-change", "hold-merges"]
    )
    _wait(lambda: len(_merge_subjects(events)) == 1, p, "the merge gate starts", out)
    (go / "change").write_text("", encoding="utf-8")
    _wait(lambda: RELEASE_WAITS in out.text(), p, "release waits", out)
    refs = ("main", "develop", "refs/tags/v0.1.0")
    before = [_toolkit(ws, "rev-parse", r) for r in refs]
    _interrupt_twice(p, out)
    _wait_aborted(p, out)
    assert p.returncode == 130, out.text() + out.err_text()
    assert [_toolkit(ws, "rev-parse", r) for r in refs] == before
    assert _toolkit(ws, "tag", "-l") == "v0.1.0"
    state = json.loads((ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8"))
    rel = state["pipeline"][REPO_RELEASE]["release"]
    assert "commit" in rel and "main_merge" not in rel and "tag" not in rel
    # the next run resumes the recorded release instead of starting another
    for hold in go.glob("hold-*"):
        hold.unlink()
    ws.orch("run", "--once")
    _assert_released(ws)
    state = json.loads((ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8"))
    assert state["pipeline"][REPO_RELEASE]["release"]["commit"] == rel["commit"]


def test_req295_loop_beats_and_publishes(workspace, tmp_path, monkeypatch, _no_leftovers):
    """The loop beats for the agent phase, publishes the gate phase, and removes the file."""
    ws = workspace()
    _settings(tmp_path, monkeypatch, 1)
    events, go = _wrap_tool(ws, tmp_path)
    activity = ws.sys / ".orchestra" / "activity.json"
    seen = tmp_path / "seen.json"
    tid = ws.bd(
        DB,
        "create",
        "A",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        json.dumps({"test": f'cp "{activity}" "{seen}"'}),
        "-p",
        "1",
    )["id"]
    code = (
        "import beads_orch.platform.progress as p; p.HEARTBEAT_S = 0; "
        "from beads_orch.app.cli.main import main; main()"
    )
    p = subprocess.Popen(
        [sys.executable, "-c", code, "run", "--once"],
        cwd=ws.sys,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=dict(os.environ),
    )
    _no_leftovers.append(p)
    out = _OutputWatcher(p)
    _wait(lambda: f"start {tid}" in _events(events), p, "agent starts", out)
    want = f"{tid}: work agent run (qwen) still running"
    out.wait_for(want, timeout=WAIT_S)
    assert activity.exists()
    assert "agent run (qwen)" in activity.read_text(encoding="utf-8")
    _go(go, tid)
    _finish(p, out)
    text = out.text()
    assert f"{tid}: attempt gate started" in text
    assert text.count(f"{tid}: attempt gate started") == 1
    assert text.count(f"{tid} ({DB}): starting qwen") == 1
    assert "attempt gate" in seen.read_text(encoding="utf-8")
    assert not activity.exists()


@pytest.mark.req("REQ-294")
@pytest.mark.req("REQ-295")
def test_req294_log_and_activity_never_carry_ticket_title(
    workspace, tmp_path, monkeypatch, _no_leftovers
):
    """Threat-model RV3: a hostile title reaches no log line, heartbeat or activity row."""
    ws = workspace()
    _settings(tmp_path, monkeypatch, 1)
    events, go = _wrap_tool(ws, tmp_path)
    activity = ws.sys / ".orchestra" / "activity.json"
    seen = tmp_path / "seen.json"
    title = "ZZTITLE\x1b[31m\nTEST: rm -rf ZZTITLE"
    tid = ws.bd(
        DB,
        "create",
        title,
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        json.dumps({"test": f'cp "{activity}" "{seen}"'}),
        "-p",
        "1",
    )["id"]
    code = (
        "import beads_orch.platform.progress as p; p.HEARTBEAT_S = 0; "
        "from beads_orch.app.cli.main import main; main()"
    )
    p = subprocess.Popen(
        [sys.executable, "-c", code, "run", "--once"],
        cwd=ws.sys,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=dict(os.environ),
    )
    _no_leftovers.append(p)
    out = _OutputWatcher(p)
    _wait(lambda: f"start {tid}" in _events(events), p, "agent starts", out)
    out.wait_for(f"{tid}: work agent run (qwen) still running", timeout=WAIT_S)
    during = activity.read_text(encoding="utf-8")
    _go(go, tid)
    _finish(p, out)
    text = out.text() + out.err_text()
    assert f"{tid}: attempt gate started" in text
    # the pre-existing "Ready to merge" notification prints the title; the new lines never do
    mine = "\n".join(x for x in text.splitlines() if "started" in x or "still running" in x)
    assert tid in mine
    for blob in (mine, during, seen.read_text(encoding="utf-8")):
        assert "ZZTITLE" not in blob and "\x1b" not in blob
        assert "TEST: rm" not in blob


@pytest.mark.parametrize("max_parallel", [1, 2])
def test_pipeline_advances_while_every_slot_is_busy(
    workspace, tmp_path, monkeypatch, _no_leftovers, max_parallel
):
    """beads-orch-r32a: a cleared pipeline wait advances within a poll while tickets fill the slots.

    With max_parallel = 1 the scheduler itself waits on the ticket, so this also covers the
    serial wait.
    """
    ws = workspace()
    _settings(tmp_path, monkeypatch, max_parallel)
    events, go = _wrap_tool(ws, tmp_path)
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8") + f'\n[repos.{DB}.pipeline]\nsteps = ["human:ok"]\n',
        encoding="utf-8",
    )
    state_path = ws.sys / ".orchestra" / "state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps(
            {
                "pipeline": {
                    DB: {
                        "v": 1,
                        "run": "r1",
                        "steps": ["human:ok"],
                        "index": 0,
                        "state": "running",
                        "name": "chg",
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    def entry() -> dict:
        try:
            return json.loads(state_path.read_text(encoding="utf-8"))["pipeline"][DB]
        except (ValueError, KeyError, OSError):
            return {}

    tickets = [_ticket(ws, f"T{n}") for n in range(max_parallel)]
    p = _start_orch_bg(ws, "run", "--once")
    _no_leftovers.append(p)
    out = _OutputWatcher(p)
    _wait(lambda: all(f"start {t}" in _events(events) for t in tickets), p, "slots fill", out)
    _wait(lambda: bool(entry().get("ticket")), p, "the human task is created", out)
    ws.bd(DB, "close", entry()["ticket"])
    # The wait cleared while agents run: the tick holds the close for confirmation, the
    # operator confirms, and the pipeline finishes before any ticket ends.
    _wait(lambda: bool(entry().get("close_check")), p, "the tick sees the close", out)
    ws.orch("pipeline", "resume", "--repo", DB)
    _wait(lambda: entry().get("state") == "done", p, "the pipeline advances", out)
    assert not any(e.startswith("end") for e in _events(events))
    assert entry().get("ticked")
    _go(go, *tickets)
    _finish(p, out)
