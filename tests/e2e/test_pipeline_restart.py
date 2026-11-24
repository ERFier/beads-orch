"""`restart-self` and the install block end to end with the fakes (ADR-0026 Decision 7)."""

from __future__ import annotations

import json
import re
import subprocess
import sys

import pytest

pytestmark = pytest.mark.component("change")

REPO = "csaf-toolkit"
KEY = f"{REPO}:openspec/changes/x"

PLUGIN = """
import json
import os
import signal
import subprocess

from beads_orch.app.pipeline import human as pipeline_human
from beads_orch.app.pipeline import run as pipeline
from beads_orch.platform import hooks

_log = os.environ["RESTART_LOG"]


def _execv(path, argv):
    with open(_log, "a", encoding="utf-8") as f:
        f.write(json.dumps({"path": path, "argv": argv, "pid": os.getpid()}) + "\\n")
    if os.environ.get("RESTART_MODE") in ("fail", "fail-stop"):
        if os.environ["RESTART_MODE"] == "fail-stop":
            os.kill(os.getpid(), signal.SIGINT)  # the stop arrives as the exec fails
        raise OSError("exec refused")
    os._exit(subprocess.run(argv, check=False).returncode)


os.execv = _execv

_calls = [0]
_real = pipeline_human.install_fingerprint


def _fingerprint():
    _calls[0] += 1
    fp = _real()
    if os.environ.get("FP_MODE") == "change" and _calls[0] % 2 == 0:
        return (*fp, ("version", "changed"))
    return fp


pipeline_human.install_fingerprint = _fingerprint


@hooks.step_kind("other")
def other(ctx):
    return pipeline.Outcome("done", "other ran")
"""

FINGERPRINT_PLUGIN = """
import os
from beads_orch.adapters import agents as _adapter_agents
from beads_orch.app import agents

_real = agents.install_fingerprint
_calls = [0]


def _wrapped(*a, **kw):
    _calls[0] += 1
    fp = _real(*a, **kw)
    return (*fp, ("version", "changed")) if _calls[0] % 2 == 0 else fp


agents.install_fingerprint = _wrapped
_adapter_agents.install_fingerprint = _wrapped
"""


def _setup(ws, steps, *, plugin=PLUGIN, install="true", name="install"):
    toml = ws.sys / "orch.toml"
    steps_toml = ", ".join(json.dumps(x) for x in steps)
    toml.write_text(
        toml.read_text(encoding="utf-8")
        + f"\n[repos.{REPO}.pipeline]\nsteps = [{steps_toml}]\n"
        + f"[repos.{REPO}.pipeline.commands]\n{name} = {json.dumps(install)}\n",
        encoding="utf-8",
    )
    (ws.sys / "plugins").mkdir(exist_ok=True)
    (ws.sys / "plugins" / "p.py").write_text(plugin, encoding="utf-8")


def _state_path(ws):
    return ws.sys / ".orchestra" / "state.json"


def _state(ws):
    return json.loads(_state_path(ws).read_text(encoding="utf-8"))


def _env(monkeypatch, tmp_path, **extra):
    monkeypatch.setenv("RESTART_LOG", str(tmp_path / "exec.log"))
    for k, v in extra.items():
        monkeypatch.setenv(k, v)


def _execs(tmp_path):
    f = tmp_path / "exec.log"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def _finish_change(ws):
    """Prime the pipeline (first sight), then let the change `x` count as merged and done."""
    _orch(ws, "run", "--once")
    s = _state(ws)
    s["specs"] = {KEY: {"done": True, "tickets": {}}}
    _state_path(ws).write_text(json.dumps(s), encoding="utf-8")


def _orch(ws, *args):
    cmd = [sys.executable, "-P", "-m", "beads_orch", *args]
    r = subprocess.run(
        cmd, cwd=ws.sys, capture_output=True, text=True, encoding="utf-8", timeout=120
    )
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout + r.stderr


def _ticket(ws, title="Work"):
    return ws.bd(
        REPO,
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


def _journal(ws):
    f = ws.sys / ".orchestra" / "runs.jsonl"
    rows = [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []
    return [r for r in rows if r.get("type") == "pipeline"]


@pytest.mark.req("REQ-154")
def test_req154_restart_after_install_runs_the_next_step_in_the_new_process(
    workspace, monkeypatch, tmp_path
):
    _env(monkeypatch, tmp_path)
    ws = workspace(plugin_files=["plugins/p.py"])
    _setup(ws, ["other", "restart-self", "human:check"])
    marker = tmp_path / "marker"
    fake = ws.sys / "beads_orch"
    fake.mkdir()
    (fake / "__init__.py").write_text(f"open({str(marker)!r}, 'w').close()\n", encoding="utf-8")
    _finish_change(ws)
    tid = _ticket(ws, "--config=/tmp/x")

    out = _orch(ws, "run", "--once")

    [call] = _execs(tmp_path)
    argv = [sys.executable, "-P", "-m", "beads_orch", "run", "--once"]
    assert call["path"] == sys.executable and call["argv"] == argv  # (a)
    assert not marker.exists()  # (a): -P keeps the cwd off sys.path
    assert out.index(f"{tid} (csaf-toolkit): starting") < out.index("restarting orch (")  # (c)
    m = re.search(r"restarted \(pid (\d+) → (\d+)\), continuing at human:check", out)
    assert m and m.group(1) == str(call["pid"]) and m.group(1) != m.group(2)  # (d)
    assert "pipeline csaf-toolkit: other done" in out
    assert out.count("restart-self done") == 0 and out.count("other done") == 1
    tasks = [x for x in ws.issues(REPO).values() if x["title"] == f"Pipeline of {REPO}: check"]
    assert len(tasks) == 1
    e = _state(ws)["pipeline"][REPO]
    assert e["state"] == "waiting" and e["index"] == 2 and e["restart"] is None
    steps = [(j["step"], j["outcome"]) for j in _journal(ws)]
    assert steps.count(("restart-self", "restart")) == 1
    assert [x for x in steps if x[0] == "other"] == [("other", "done")]


@pytest.mark.req("REQ-154")
def test_req154_e_a_failing_exec_holds_at_restart_self(workspace, monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path, RESTART_MODE="fail")
    ws = workspace(plugin_files=["plugins/p.py"])
    _setup(ws, ["restart-self", "human:check"])
    _finish_change(ws)

    out = _orch(ws, "run", "--once")

    assert len(_execs(tmp_path)) == 1
    assert "held at restart-self: restart failed: OSError" in out
    e = _state(ws)["pipeline"][REPO]
    assert e["state"] == "held" and e["index"] == 0 and e["restart"] is None
    assert e["hold"]["reason"] == "restart failed: OSError" and e["hold"]["ticket"]
    assert _orch(ws, "run", "--once")  # the lock was taken again and released: a start works


@pytest.mark.req("REQ-154")
def test_req154_h_install_before_another_step_stops_the_loop(workspace, monkeypatch, tmp_path):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    _env(monkeypatch, tmp_path, FP_MODE="change")
    ws = workspace(plugin_files=["plugins/p.py"])
    _setup(ws, ["command:setup", "human:check", "restart-self"], name="setup")
    _finish_change(ws)
    tid = _ticket(ws)
    log.write_text("", encoding="utf-8")

    out = _orch(ws, "run")

    reason = "human:check changed orch's installation; the next step must be restart-self"
    e = _state(ws)["pipeline"][REPO]
    assert e["state"] == "held" and e["hold"]["reason"] == reason and e["index"] == 1
    assert "command:setup changed orch's installation" in out
    assert _execs(tmp_path) == []
    assert f"{tid} (csaf-toolkit): starting" not in out
    rows = [json.loads(x)["argv"] for x in log.read_text().splitlines()]
    assert not [r for r in rows if "--claim" in r or "in_progress" in r]
    assert ws.issues(REPO)[tid]["status"] == "open"


@pytest.mark.req("REQ-154")
def test_req154_h_install_before_restart_self_restarts_without_dispatch(
    workspace, monkeypatch, tmp_path
):
    _env(monkeypatch, tmp_path, FP_MODE="change")
    ws = workspace(plugin_files=["plugins/p.py"])
    _setup(ws, ["command:install", "restart-self", "other"])
    _finish_change(ws)
    tid = _ticket(ws)

    out = _orch(ws, "run", "--once")

    assert len(_execs(tmp_path)) == 1
    assert out.index("restarting orch (") < out.index(f"{tid} (csaf-toolkit): starting")
    assert "pipeline csaf-toolkit: other done" in out


@pytest.mark.req("REQ-154")
def test_req154_g_an_install_change_during_an_agent_run_still_stops_the_loop(
    workspace, monkeypatch, tmp_path
):
    _env(monkeypatch, tmp_path)
    ws = workspace(plugin_files=["plugins/p.py"])
    _setup(ws, ["human:check"], plugin=FINGERPRINT_PLUGIN)
    first, second = (
        _ticket(ws, "First"),
        ws.bd(
            REPO,
            "create",
            "Second",
            "-t",
            "task",
            "-l",
            "role:impl-simple",
            "--metadata",
            '{"test": "true"}',
            "-p",
            "2",
        )["id"],
    )

    out = _orch(ws, "run")

    assert f"installation changed during run of {first}: changed: version" in out
    assert f"{second} (csaf-toolkit): starting" not in out
    assert "needs-human" in ws.issues(REPO)[first]["labels"]


@pytest.mark.req("REQ-154")
def test_req154_c_a_stop_during_the_install_step_prevents_the_restart(
    workspace, monkeypatch, tmp_path
):
    _env(monkeypatch, tmp_path, FP_MODE="change")
    ws = workspace(plugin_files=["plugins/p.py"])
    _setup(ws, ["command:install", "restart-self", "other"], install="kill -INT $PPID; sleep 1")
    _finish_change(ws)
    tid = _ticket(ws)

    out = _orch(ws, "run")

    assert _execs(tmp_path) == []
    assert "restarting orch" not in out and "other done" not in out
    assert f"{tid} (csaf-toolkit): starting" not in out
    e = _state(ws)["pipeline"][REPO]
    assert e["index"] == 1 and e["restart"] is None


# The pipeline is ticked when a job ends, so these tests run a held agent (Slow) next to a quick one
# (max_parallel > 1): the quick end ticks the pipeline past `delay` to the command step while Slow
# is under way. Nothing here depends on time: Slow runs until the pipeline reports its wait (the
# plugin then creates RELEASE), `delay` is done once the quick run reached its end (QUICK), and a
# run ends by a stop signal that a file or the wait itself triggers, never by a timer.
DELAY_PLUGIN = (
    PLUGIN
    + """
import signal
import threading
import time


def _touch(path):
    with open(path, "a", encoding="utf-8"):
        pass


def _int():
    os.kill(os.getpid(), signal.SIGINT)


if os.environ.get("INT_ON_FILE"):  # stop (finish the running tickets) once this file exists

    def _watch():
        while not os.path.exists(os.environ["INT_ON_FILE"]):
            time.sleep(0.02)
        _int()

    threading.Thread(target=_watch, daemon=True).start()


@hooks.step_kind("delay")
def delay(ctx):
    if not os.path.exists(os.environ["QUICK"]):
        return pipeline.Outcome("wait", "delaying")
    return pipeline.Outcome("done", "delayed")


_real_wait = pipeline._agent_hold_wait


def _wait(db, e, stopping):  # the first wait of a command step releases the held agent run
    waiting = _real_wait(db, e, stopping)
    release = os.environ["RELEASE"]
    if waiting and e.get("message") == pipeline._AGENT_WAIT and not os.path.exists(release):
        if os.environ.get("STOP_ON_WAIT"):
            _int()
            while not stopping():
                time.sleep(0.01)
        _touch(release)
    return waiting


pipeline._agent_hold_wait = _wait

_real_note_start = pipeline.note_start


def _note_start(s):  # the process after the restart ends its run once the loop has taken it up
    _real_note_start(s)
    if os.path.exists(_log):
        _int()


pipeline.note_start = _note_start
"""
)

# An agent run that began before the wait and ends after it sees another installation.
LATE_FINGERPRINT_PLUGIN = """
from beads_orch.adapters import agents as _adapter_agents
from beads_orch.app import agents

_real_fp = agents.install_fingerprint


def _late(*a, **kw):
    fp = _real_fp(*a, **kw)
    return (*fp, ("version", "changed")) if os.path.exists(os.environ["RELEASE"]) else fp


agents.install_fingerprint = _late
_adapter_agents.install_fingerprint = _late
"""

WAIT = "command:install waits for running agent runs"
WAIT_SETUP = "command:setup waits for running agent runs"
RESTART = "restarting orch ("


def _machine(tmp_path, monkeypatch, jobs):
    machine = tmp_path / "machine.toml"
    machine.write_text(
        f'[schedule]\ndefault_profile = "p"\n[profiles.p]\nmax_parallel = {jobs}\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(machine))


def _sleeper_in(ws, repo, title, prio, *flags):
    """An agent run; each flag (`FAKE_WAIT_FOR: <file>`, `FAKE_SIGNAL: <file>`) is a prompt line."""
    return ws.bd(
        repo,
        "create",
        title,
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        '{"test": "true"}',
        "-d",
        "\n".join(flags),
        "-p",
        str(prio),
    )["id"]


def _sleeper(ws, title, prio, *flags):
    return _sleeper_in(ws, REPO, title, prio, *flags)


def _gates(monkeypatch, tmp_path, **extra):
    """The files that order a test: RELEASE ends the held run, QUICK is made by the quick run.

    The held run writes STARTED once it runs (its installation baseline exists) and the quick run
    waits for it, so nothing releases the held run before its baseline is captured.
    """
    for name in ("release", "quick"):
        monkeypatch.setenv(name.upper(), str(tmp_path / name))
    for k, v in extra.items():
        monkeypatch.setenv(k, v)
    started = tmp_path / "started"
    return (
        f"FAKE_STARTED: {started}\nFAKE_WAIT_FOR: {tmp_path / 'release'}",
        f"FAKE_WAIT_FOR: {started}\nFAKE_SIGNAL: {tmp_path / 'quick'}",
    )


def _line(out, text):
    return next(i for i, x in enumerate(out.splitlines()) if text in x)


def _agents_at_a_command(ws, tmp_path, monkeypatch, steps, plugin, **kw):
    hold, signal_ = _gates(monkeypatch, tmp_path)
    _machine(tmp_path, monkeypatch, 4)  # two agent runs and a slot for the pipeline job
    ws_ = ws(plugin_files=["plugins/p.py"])
    _setup(ws_, steps, plugin=plugin, **kw)
    _finish_change(ws_)
    slow = _sleeper(ws_, "Slow", 1, hold)
    # Its end ticks the pipeline past `delay` to the command step while Slow runs.
    _sleeper(ws_, "Quick", 2, signal_)
    return ws_, slow


@pytest.mark.req("REQ-154")
def test_req154_i_a_command_step_waits_for_the_running_agent_and_no_agent_overlaps(
    workspace, monkeypatch, tmp_path
):
    """The command starts after the agent runs ended; no agent start until the restart."""
    _env(monkeypatch, tmp_path, FP_MODE="change")
    ws, slow = _agents_at_a_command(
        workspace,
        tmp_path,
        monkeypatch,
        ["delay", "command:install", "restart-self"],
        DELAY_PLUGIN,
    )

    out = _orch(ws, "run")

    lines = out.splitlines()
    wait, command = _line(out, WAIT), _line(out, "command:install exited 0")
    restart = _line(out, RESTART)
    assert _line(out, f"{slow} (csaf-toolkit): starting") < wait < command < restart
    assert _line(out, f"{slow}: attempt gate passed") < command  # its run ended first
    assert not [x for x in lines[command:restart] if "): starting" in x]  # no start in between
    assert out.count(RESTART) == 1 and len(_execs(tmp_path)) == 1
    assert "restarted (pid" in out


@pytest.mark.req("REQ-154")
def test_req154_i_an_agent_changing_the_installation_while_the_pipeline_waits_stops_the_loop(
    workspace, monkeypatch, tmp_path
):
    marks = tmp_path / "marks.log"
    _env(monkeypatch, tmp_path)
    ws, slow = _agents_at_a_command(
        workspace,
        tmp_path,
        monkeypatch,
        ["delay", "command:install", "restart-self"],
        DELAY_PLUGIN + LATE_FINGERPRINT_PLUGIN,
        install=f"echo c >> {marks}",
    )

    out = _orch(ws, "run")

    assert WAIT in out
    assert f"installation changed during run of {slow}: changed: version" in out
    assert "needs-human" in ws.issues(REPO)[slow]["labels"]
    assert _execs(tmp_path) == [] and not marks.exists() and RESTART not in out


@pytest.mark.req("REQ-154")
def test_req154_i_a_stop_during_the_wait_never_runs_the_command(workspace, monkeypatch, tmp_path):
    marks = tmp_path / "marks.log"
    _env(monkeypatch, tmp_path, FP_MODE="change", STOP_ON_WAIT="1")
    ws, _ = _agents_at_a_command(
        workspace,
        tmp_path,
        monkeypatch,
        ["delay", "command:install", "restart-self"],
        DELAY_PLUGIN,
        install=f"echo c >> {marks}",
    )

    out = _orch(ws, "run")

    assert WAIT in out
    assert not marks.exists() and _execs(tmp_path) == []
    assert RESTART not in out and "command:install exited" not in out
    e = _state(ws)["pipeline"][REPO]
    assert e["state"] == "waiting" and e["index"] == 1 and e["restart"] is None


@pytest.mark.req("REQ-154")
def test_req154_i_with_one_job_the_flow_is_unchanged(workspace, monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path, FP_MODE="change")
    _machine(tmp_path, monkeypatch, 1)
    ws = workspace(plugin_files=["plugins/p.py"])
    _setup(ws, ["command:install", "restart-self", "other"])
    _finish_change(ws)
    tid = _ticket(ws)

    out = _orch(ws, "run", "--once")

    assert len(_execs(tmp_path)) == 1 and WAIT not in out
    assert out.index(RESTART) < out.index(f"{tid} (csaf-toolkit): starting")
    assert "pipeline csaf-toolkit: other done" in out


@pytest.mark.req("REQ-154")
def test_req154_i_the_hold_covers_agent_runs_of_every_repo(workspace, monkeypatch, tmp_path):
    """A ticket of repo B running keeps the command of repo A's pipeline waiting."""
    marks = tmp_path / "marks.log"
    hold, signal_ = _gates(monkeypatch, tmp_path)
    _env(monkeypatch, tmp_path)
    _machine(tmp_path, monkeypatch, 3)
    ws = workspace(plugin_files=["plugins/p.py"])
    _setup(
        ws,
        ["delay", "command:setup"],
        plugin=DELAY_PLUGIN,
        install=f"echo c >> {marks}; kill -INT $PPID",
        name="setup",
    )
    _finish_change(ws)
    other = _sleeper_in(ws, "csaf-pipeline", "Other repo", 1, hold)
    _sleeper(ws, "Same repo", 2, signal_)  # its end ticks the pipeline past `delay`

    out = _orch(ws, "run")

    wait, command = _line(out, WAIT_SETUP), _line(out, "command:setup exited 0")
    assert _line(out, f"{other} (csaf-pipeline): starting") < wait < command
    assert _line(out, f"{other}: attempt gate passed") < command
    assert marks.read_text(encoding="utf-8") == "c\n"


@pytest.mark.req("REQ-154")
def test_req154_i_a_command_without_an_installation_change_lets_agents_start_again(
    workspace, monkeypatch, tmp_path
):
    hold, signal_ = _gates(monkeypatch, tmp_path, INT_ON_FILE=str(tmp_path / "late"))
    _env(monkeypatch, tmp_path)
    _machine(tmp_path, monkeypatch, 3)
    ws = workspace(plugin_files=["plugins/p.py"])
    toml = ws.sys / "orch.toml"
    toml.write_text(  # Quick merges by itself, which frees Late
        toml.read_text(encoding="utf-8").replace(
            "require_approval = true\n", "require_approval = false\n", 1
        ),
        encoding="utf-8",
    )
    _setup(ws, ["delay", "command:setup", "human:check"], plugin=DELAY_PLUGIN, name="setup")
    _finish_change(ws)
    slow = _sleeper(ws, "Slow", 1, hold)
    quick = _sleeper(ws, "Quick", 2, signal_)  # its end ticks the pipeline to the command step
    late = _sleeper(ws, "Late", 3, f"FAKE_SIGNAL: {tmp_path / 'late'}")  # its end stops the run
    ws.bd(REPO, "dep", "add", late, quick)
    ws.bd(REPO, "dep", "add", late, slow)  # ready only when Slow is merged, so after the hold

    out = _orch(ws, "run")

    command = _line(out, "command:setup exited 0")
    assert _line(out, f"{slow}: attempt gate passed") < command
    assert _line(out, f"{late} (csaf-toolkit): starting") > command  # held until the step ended
    assert "needs-human" not in ws.issues(REPO)[late]["labels"]
    assert ws.issues(REPO)[late]["status"] != "open"
    assert out.count(WAIT_SETUP) == 1  # (8) once per wait, not once per tick


@pytest.mark.req("REQ-154")
def test_req154_i_the_summary_job_starts_only_after_the_command_step(
    workspace, monkeypatch, tmp_path
):
    log = str(tmp_path / "summary.log")  # the summary run writes it; its end stops the run
    hold, signal_ = _gates(monkeypatch, tmp_path, INT_ON_FILE=log, FAKE_SUMMARY_LOG=log)
    _env(monkeypatch, tmp_path)
    _machine(tmp_path, monkeypatch, 5)
    ws = workspace(plugin_files=["plugins/p.py"])
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8").replace(
        "require_approval = true\n", 'require_approval = "policy"\n', 1
    )
    summary = (
        '\n[roles.summary]\nlevel = "repo"\nkind = "summary"\ntool = "fake"\n'
        'prompt = "summary.md"\n'
    )
    toml.write_text(
        text.replace("[general]\n", "[general]\nwip_limit = 3\n", 1) + summary, encoding="utf-8"
    )
    _setup(ws, ["delay", "command:setup"], plugin=DELAY_PLUGIN, name="setup")
    _finish_change(ws)
    slow = _sleeper(ws, "Slow", 1, hold)
    sensitive = ws.bd(
        REPO,
        "create",
        "Sensitive",
        "-t",
        "task",
        "-l",
        "role:impl-simple,security-sensitive",
        "--metadata",
        '{"test": "true"}',
        "-d",
        f"{hold}",  # held like Slow: it cannot finish before the command hold
        "-p",
        "2",
    )["id"]
    _sleeper(ws, "Quick", 3, signal_)  # its end ticks the pipeline to the command step

    out = _orch(ws, "run")

    command = _line(out, "command:setup exited 0")
    assert _line(out, f"{slow}: attempt gate passed") < command
    assert _line(out, f"{sensitive}: summary done") > command  # the hold kept the summary back


# The scheduler is held right after its per-pass `collect(0)` (before it reads the ready tickets)
# while the pipeline job publishes the restart: the job waits until the scheduler sits in its held
# `Pool.wait`, then publishes. Only then Late is created and the scheduler released, so it finds
# Late and offers it after the publication, with no Restart collected yet.
# RELEASE (which ends Slow) is touched after three more collects: the wait line must come first.
HELD_PLUGIN = (
    DELAY_PLUGIN
    + """
from beads_orch.adapters.beads import bd as _bd
from beads_orch.app import pool as _pool
from beads_orch.platform.util import log as _orch_log

_at_restart, _held, _published = threading.Event(), threading.Event(), threading.Event()
_real_publish = pipeline._publish_restart


def _publish(db, kind):
    _at_restart.set()
    _touch(os.environ["QGO"])  # the quick run may end now: its end is what the scheduler collects
    assert _held.wait(30)
    _real_publish(db, kind)
    _orch_log("TEST: restart published")
    _published.set()


pipeline._publish_restart = _publish


@hooks.step_kind("gate")
def gate(ctx):
    while not os.path.exists(os.environ["STARTED"]):
        time.sleep(0.01)
    return pipeline.Outcome("done", "gate open")


_real_pool_wait = _pool.Pool.wait
_after = [0]


def _pool_wait(self, timeout):
    ended = _real_pool_wait(self, timeout)
    if os.path.exists(os.environ["RESTART_LOG"]):
        return ended  # the restarted process runs undisturbed
    if timeout == 0 and _at_restart.is_set() and not _published.is_set():
        _held.set()  # held right after the collect, before the next offers
        assert _published.wait(30)
        _bd.bd_create(os.environ["LATE_DB"], "Late", "late", ["role:impl-simple"], 3, metadata={"test": "true"})
    elif _published.is_set():
        _after[0] += 1
        if _after[0] == 3:
            _touch(os.environ["RELEASE"])
    return ended


_pool.Pool.wait = _pool_wait
pipeline.note_start = _real_note_start  # the step below ends the restarted process


@hooks.step_kind("after")
def after(ctx):
    _int()
    return pipeline.Outcome("done", "after ran")
"""
)


@pytest.mark.req("REQ-154")
def test_req154_no_job_starts_after_restart_self_published_and_the_step_after_it_runs_once(
    workspace, monkeypatch, tmp_path
):
    """A job started by a scheduler that collected before the publication is refused (race)."""
    _env(monkeypatch, tmp_path)
    hold, _ = _gates(monkeypatch, tmp_path)
    monkeypatch.setenv("STARTED", str(tmp_path / "started"))
    monkeypatch.setenv("QGO", str(tmp_path / "qgo"))
    signal_ = f"FAKE_WAIT_FOR: {tmp_path / 'qgo'}\nFAKE_SIGNAL: {tmp_path / 'quick'}"
    _machine(tmp_path, monkeypatch, 5)
    ws = workspace(plugin_files=["plugins/p.py"])
    toml = ws.sys / "orch.toml"  # room for new work: Late is refused by the restart, not the limit
    text = toml.read_text(encoding="utf-8")
    toml.write_text(text.replace("[general]\n", "[general]\nwip_limit = 5\n", 1), encoding="utf-8")
    _setup(ws, ["gate", "restart-self", "after"], plugin=HELD_PLUGIN)
    _finish_change(ws)
    slow = _sleeper(ws, "Slow", 1, hold)
    _sleeper(ws, "Quick", 2, signal_)
    monkeypatch.setenv("LATE_DB", REPO)

    out = _orch(ws, "run")

    published, restart = _line(out, "TEST: restart published"), _line(out, RESTART)
    lines = out.splitlines()
    restarted = _line(out, "restarted (pid")
    [late] = [k for k, v in ws.issues(REPO).items() if v["title"] == "Late"]
    # Late was created after the publication and offered by the held scheduler: refused. The
    # restarted process (output after its line) may legitimately start Late before the `after`
    # step interrupts it, so only this process's output (up to that line) is checked.
    before_restart = "\n".join(lines[published:restarted])
    assert f"{late} (" not in before_restart and f"{late}:" not in "\n".join(lines[:restarted])
    assert "dispatch: starting work again" not in "\n".join(lines[:restart])
    wait = next(  # the other running jobs vary with when the quick run ended; Slow runs till then
        i for i, x in enumerate(lines) if "restart-self: waiting for" in x and f"ticket {slow}" in x
    )
    assert wait < _line(out, f"{slow}: attempt gate passed") < restart
    assert out.count("restart-self: waiting") == 1
    assert restart < restarted < _line(out, "pipeline csaf-toolkit: after done")
    assert out.count("after done") == 1 and len(_execs(tmp_path)) == 1


# A restart collected while another job still runs: the held run (Slow) ends only after the
# pipeline job published the restart (the wait line) and the scheduler went through WAITS more
# `Pool.wait` calls, so the Restart is collected at a wait with Slow still running.
COLLECTED_PLUGIN = (
    DELAY_PLUGIN
    + """
from beads_orch.adapters.beads import bd as _bd
from beads_orch.app import pool as _pool

_published = threading.Event()
_real_publish = pipeline._publish_restart


def _publish(db, kind):
    _real_publish(db, kind)
    _published.set()


pipeline._publish_restart = _publish
_real_pool_wait = _pool.Pool.wait
_after = [0]


def _pool_wait(self, timeout):
    ended = _real_pool_wait(self, timeout)
    if _published.is_set() and not os.path.exists(_log):
        _after[0] += 1
        if _after[0] == 1:  # work that appears once the restart is pending must not start
            _bd.bd_create(os.environ["LATE_DB"], "Late", "late", ["role:impl-simple"], 3, metadata={"test": "true"})
        if _after[0] == int(os.environ["WAITS"]):
            _touch(os.environ["RELEASE"])
    return ended


_pool.Pool.wait = _pool_wait


@hooks.step_kind("gate")
def gate(ctx):
    if not os.path.exists(os.environ["STARTED"]):  # never block: with max_parallel 1 Slow waits
        return pipeline.Outcome("wait", "gate closed")
    return pipeline.Outcome("done", "gate open")
"""
)


@pytest.mark.req("REQ-154")
@pytest.mark.parametrize(
    ("jobs", "args"),
    [(2, ["run", "--once"]), (2, ["run"])],
    ids=["final-drain", "idle-wait"],
)
def test_req154_a_restart_collected_while_a_job_runs_executes_after_that_job_ends(
    workspace, monkeypatch, tmp_path, jobs, args
):
    """Collected at the final drain or idle_wait: exec after Slow, nothing new first."""
    _env(monkeypatch, tmp_path, WAITS="2")
    hold, _ = _gates(monkeypatch, tmp_path)
    monkeypatch.setenv("STARTED", str(tmp_path / "started"))
    _machine(tmp_path, monkeypatch, jobs)
    ws = workspace(plugin_files=["plugins/p.py"])
    _setup(ws, ["gate", "restart-self"], plugin=COLLECTED_PLUGIN)
    _finish_change(ws)
    slow = _sleeper(ws, "Slow", 1, hold)
    monkeypatch.setenv("LATE_DB", REPO)

    out = _orch(ws, *args)
    [late] = [k for k, v in ws.issues(REPO).items() if v["title"] == "Late"]

    lines = out.splitlines()
    waits = [i for i, x in enumerate(lines) if "restart-self: waiting for" in x]
    assert len(waits) == 1 and f"ticket {slow}" in lines[waits[0]]
    gate_passed, restart = _line(out, f"{slow}: attempt gate passed"), _line(out, RESTART)
    assert waits[0] < gate_passed < restart  # the wait is logged before the job ends
    assert not [x for x in lines[waits[0] :] if f"{late} (" in x and "starting" in x]
    assert not [x for x in lines[gate_passed:restart] if "): starting" in x]
    assert out.count(RESTART) == 1 and len(_execs(tmp_path)) == 1
    assert ws.issues(REPO)[late]["status"] == "open"


@pytest.mark.req("REQ-154")
def test_req154_a_restart_collected_in_the_serial_wait_executes_before_any_offer(
    workspace, monkeypatch, tmp_path
):
    """max_parallel 1: the restart tick is the counted job, so nothing may be offered after it.

    A restart-self tick takes the only slot, so no ticket runs next to it; the restart is collected
    in `serial_wait` and executes before the waiting ticket is offered.
    """
    _env(monkeypatch, tmp_path)
    _machine(tmp_path, monkeypatch, 1)
    ws = workspace(plugin_files=["plugins/p.py"])
    _setup(ws, ["restart-self"], plugin=DELAY_PLUGIN)
    _finish_change(ws)
    late = _sleeper(ws, "Late", 2)

    out = _orch(ws, "run")

    assert out.count(RESTART) == 1 and len(_execs(tmp_path)) == 1
    assert f"{late} (" not in out.split(RESTART)[0]  # no offer before the exec
    assert "restart-self: waiting" not in out  # no other job runs


# Both pipelines publish their restart only once each one reached it, so one pass collects two.
BOTH_PLUGIN = (
    PLUGIN
    + """
import threading

_both = threading.Barrier(2)
_real_publish = pipeline._publish_restart


def _publish(db, kind):
    _both.wait(30)
    _real_publish(db, kind)


pipeline._publish_restart = _publish
"""
)


def test_two_concurrent_restart_requests_are_both_recovered(workspace, monkeypatch, tmp_path):
    """Two pipelines reach restart-self in one pass; the failed exec holds both, even on a stop."""
    _env(monkeypatch, tmp_path, RESTART_MODE="fail-stop")
    _machine(tmp_path, monkeypatch, 4)
    ws = workspace(plugin_files=["plugins/p.py"])
    other = "csaf-pipeline"
    _setup(ws, ["restart-self", "other"], plugin=BOTH_PLUGIN)
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8")
        + f'\n[repos.{other}.pipeline]\nsteps = ["restart-self", "other"]\n'
        + f'[repos.{other}.pipeline.commands]\ninstall = "true"\n',
        encoding="utf-8",
    )
    _orch(ws, "run", "--once")  # first sight primes both pipelines
    s = _state(ws)
    s["specs"] = {f"{r}:openspec/changes/x": {"done": True, "tickets": {}} for r in (REPO, other)}
    _state_path(ws).write_text(json.dumps(s), encoding="utf-8")

    out = _orch(ws, "run", "--once")

    assert len(_execs(tmp_path)) == 1
    for r in (REPO, other):
        assert f"Pipeline of {r} held at restart-self" in out
        e = _state(ws)["pipeline"][r]
        assert e["state"] == "held" and e["index"] == 0 and e["restart"] is None, r
        assert e["hold"]["reason"] == "restart failed: OSError", r


LOADED_PLUGIN = (
    PLUGIN
    + """
from beads_orch.app import pool as _pool

# The host looks loaded: 7.5 of 10 cores busy. The whole reading is fixed, memory and swap too:
# the real /proc values move with the machine load (a swap growth or low MemAvailable parks a
# start on a busy host) and are not what this test is about. The clock is fixed too.
_FIXED = _pool.Readings(64000.0, 0.0, 7.5, 10)
_install = _pool.install


def _install_fixed(admission):
    admission.readings = lambda: _FIXED
    admission.clock = lambda: 1000.0  # fixed: the wait deadlines do not depend on the host
    _install(admission)


_pool.install = _install_fixed

# The pass-wide summary job counts as an agent run while it runs, and a command step waits for
# agent runs (REQ-154 (i)). Whether it is still running when the pipeline ticks look depends on
# thread scheduling. Join it right after it started (outside the pool lock), so it has ended
# before any pipeline job is offered; the two command jobs stay asynchronous.
_start = _pool.Pool.start


def _start_summary_first(self, kind, *args, **kwargs):
    job = _start(self, kind, *args, **kwargs)
    if job is not None and kind == "summary":
        job.thread.join()
    return job


_pool.Pool.start = _start_summary_first
"""
)


@pytest.mark.parametrize("own_history", [True, False], ids=["own-history", "fixed-need"])
def test_command_step_is_admitted_on_its_own_need_while_the_host_is_loaded(
    workspace, monkeypatch, tmp_path, own_history
):
    """A command step starts beside a running start although the gate history says ~3.1 cores.

    Admission refuses nothing while nothing runs, so two repos each run `command:setup` in one
    pass; each command touches its own marker and waits for the peer's (a bounded loop, so a
    refused start ends the run instead of hanging). The readings plugin (7.5 of 10 cores) runs
    in the orch subprocess; with the gate estimate 7.5 + 3.1 > 9 would park the later start, so
    the handshake (peer-seen) also shows that the readings and a running start were there.
    """
    _env(monkeypatch, tmp_path)
    machine = tmp_path / "machine.toml"
    machine.write_text(
        '[schedule]\ndefault_profile = "p"\n'
        "[profiles.p]\nmax_parallel = 4\nmax_gates = 4\ncpu_target = 90\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(machine))
    ws = workspace(plugin_files=["plugins/p.py"])
    repos = (REPO, "csaf-pipeline")
    toml = ws.sys / "orch.toml"
    for n, repo in enumerate(repos):
        mine, peer = tmp_path / f"mark-{n}", tmp_path / f"mark-{1 - n}"
        cmd = (
            f"touch {mine}; echo installed; for i in $(seq 200);"
            f" do [ -e {peer} ] && echo peer-seen && exit 0; sleep 0.1; done;"
            " echo peer-missing; exit 1"
        )
        toml.write_text(
            toml.read_text(encoding="utf-8")
            + f'\n[repos.{repo}.pipeline]\nsteps = ["command:setup", "other"]\n'
            + f"[repos.{repo}.pipeline.commands]\nsetup = {json.dumps(cmd)}\n",
            encoding="utf-8",
        )
    (ws.sys / "plugins").mkdir(exist_ok=True)
    (ws.sys / "plugins" / "p.py").write_text(LOADED_PLUGIN, encoding="utf-8")
    _orch(ws, "run", "--once")  # first sight primes both pipelines
    s = _state(ws)
    s["specs"] = {f"{r}:openspec/changes/x": {"done": True, "tickets": {}} for r in repos}
    _state_path(ws).write_text(json.dumps(s), encoding="utf-8")
    gate = {"type": "gate", "peak_rss_mb": 3000, "cpu_s": 25, "duration_s": 10}
    rows = [{**gate, "repo": r, "stage": "merge"} for r in repos]
    if own_history:
        own = {**gate, "peak_rss_mb": 200, "cpu_s": 4, "duration_s": 8, "stage": "pipeline"}
        rows += [{**own, "repo": r} for r in repos]
    journal = ws.sys / ".orchestra" / "runs.jsonl"
    with journal.open("a", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps({"v": 1, **row}) + "\n")

    # LOADED_PLUGIN ends the summary job before the pipeline jobs are offered, so one pass admits
    # both command steps (no retry on a timing-dependent outcome).
    out = _orch(ws, "run", "--once")
    assert out.count("command:setup done") == len(repos), out

    logs = "".join(
        f.read_text(encoding="utf-8")
        for f in sorted((ws.sys / ".orchestra" / "logs").glob("pipeline-*-command-setup-*.log"))
    )  # a command's output goes to its log file, never to the console
    assert logs.count("peer-seen") == 2 and logs.count("installed") == 2, logs
    assert "peer-missing" not in logs, logs
    assert " waits: " not in out and "estimate from gate runs" not in out, out
    steps = [(j["repo"], j["step"], j["outcome"]) for j in _journal(ws)]
    for r in repos:
        assert (r, "command:setup", "done") in steps, out
        assert f"pipeline {r}: command:setup exited 0" in out, out
