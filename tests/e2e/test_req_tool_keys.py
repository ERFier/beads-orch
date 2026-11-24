"""REQ-75, REQ-81 and REQ-91: session flags, tool keys and codex resume forms fail closed at start and on reload.

Offline: the real `orch` runs against the fake `bd` (call log in FAKE_BD_LOG) and the fake agent;
a FAKE_HOOK script records the argv the agent was started with.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time

import pytest

from tests.conftest import PROC_DEADLINE
from tests.e2e.test_flow import (
    _OutputWatcher,
    _send_interrupt,
    _start_orch_bg,
    _wait_state_exists,
)

pytestmark = pytest.mark.component("runner")

READS = {"list", "show", "ready", "children", "memories", "search", "dep"}

# tests/unit/test_config.py runs every session flag form through the loader; a bare flag and an
# `=` form stand for the end-to-end start refusal, reload and generic-agent cases here.
SESSION_FORMS = [
    pytest.param("--session-id", id="session-id"),
    pytest.param("--resume=abc", id="resume-eq"),
]

BAD_KEYS = [
    pytest.param('agent = "cursor"', "agent", id="unknown-strategy"),
    pytest.param("agent = 1", "agent", id="agent-int"),
    pytest.param('agent = ""', "agent", id="agent-empty"),
    pytest.param("provider = []", "provider", id="provider-list"),
    pytest.param("family = 3", "family", id="family-int"),
    pytest.param('family = ""', "family", id="family-empty"),
    pytest.param('model = ["x"]', "model", id="model-list"),
]

# The start refusal tries every key; the reload and second-tool paths do not depend on which key
# is bad, so one string-valued and one list-valued key stand for them.
SAMPLE_KEYS = [p for p in BAD_KEYS if p.id in ("unknown-strategy", "provider-list")]

# A stand-in for the claude-code strategy, so a `claude-code` tool loads whether or not the
# bundled strategy is registered yet (a second registration replaces the first).
CLAUDE_PLUGIN = """
from beads_orch.platform import hooks
from beads_orch.adapters.strategies import Strategy

@hooks.strategy("claude-code")
class Stub(Strategy):
    name = "claude-code"
"""

MY_AGENT_PLUGIN = """
from beads_orch.platform import hooks
from beads_orch.adapters.strategies import Strategy

@hooks.strategy("my-agent")
class Mine(Strategy):
    name = "my-agent"
"""

ARGV_HOOK = """
import sys
with open({log!r}, "a", encoding="utf-8") as f:
    f.write(repr(sys.argv) + "\\n")
"""


def _set_tool(ws, body):
    """Replace the whole `fake` tool table of the workspace's orch.toml (repeatable)."""
    p = ws.sys / "orch.toml"
    text = p.read_text(encoding="utf-8")
    new, n = re.subn(
        r"\[tools\.fake\]\n.*?(?=\n\[|\Z)",
        lambda _: f"[tools.fake]\n{body}\n",
        text,
        count=1,
        flags=re.S,
    )
    assert n == 1
    p.write_text(new, encoding="utf-8")


def _plugin(ws, name, source):
    (ws.sys / "plugins").mkdir(exist_ok=True)
    (ws.sys / "plugins" / name).write_text(source, encoding="utf-8")


def _bd_writes(log):
    if not log.exists():
        return []
    calls = [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]
    return [c for c in calls if c and c[0] not in READS]


def _ticket(ws, hook=None):
    desc = f"FAKE_HOOK: {hook}" if hook else "Update readme"
    return ws.bd(
        "csaf-toolkit", "create", "Update readme", "-t", "docs", "-l", "role:arch",
        "--metadata", '{"test": "true"}', "-d", desc, "-p", "1",
    )["id"]  # fmt: skip


def _orch(ws, *args):
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", *args], cwd=ws.sys, capture_output=True, text=True
    )


def _assert_refused(ws, tmp_path, monkeypatch, *needles):
    """`status` and `run --once` exit 2 naming the needles, and neither writes to bd."""
    tid = _ticket(ws)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    for args in (("status",), ("run", "--once")):
        r = _orch(ws, *args)
        assert r.returncode == 2, (args, r.stdout, r.stderr)
        for needle in needles:
            assert needle in r.stderr
    assert _bd_writes(log) == []
    assert all(i["status"] != "in_progress" for i in ws.issues("csaf-toolkit").values())
    assert ws.issues("csaf-toolkit")[tid]["status"] == "open"


def _argvs(log):
    if not log.exists():
        return []
    return [eval(x) for x in log.read_text(encoding="utf-8").splitlines()]  # noqa: S307 - own repr


def _wait_ready_to_merge(ws, tid, out, timeout=60):
    deadline = time.monotonic() + timeout
    while "ready-to-merge" not in ws.issues("csaf-toolkit")[tid]["labels"]:
        if time.monotonic() > deadline:
            raise TimeoutError(f"{tid} never became ready-to-merge:\n{out.text()}")
        time.sleep(0.1)


def _run_in_background(ws):
    """Start `orch run`; return (process, output watcher) once its first pass completed."""
    p = _start_orch_bg(ws, "run")
    out = _OutputWatcher(p)
    _wait_state_exists(ws)
    return p, out


def _stop(p, out):
    assert p.poll() is None, "orch exited"
    _send_interrupt(p)
    p.wait(timeout=PROC_DEADLINE)
    return out.text() + p.stderr.read()


# ---------------------------------------------------------------- REQ-75 (a)


@pytest.mark.parametrize("flag", SESSION_FORMS)
def test_req75_a_session_flag_refused_at_start_without_write(
    workspace, tmp_path, monkeypatch, flag
):
    ws = workspace(plugin_files=["plugins/claude.py"])
    _plugin(ws, "claude.py", CLAUDE_PLUGIN)
    _set_tool(
        ws,
        f'agent = "claude-code"\ncmd = ["agent", {flag!r}, "-p", "{{prompt}}"]'.replace("'", '"'),
    )
    _assert_refused(ws, tmp_path, monkeypatch, "fake", flag.split("=", 1)[0])


@pytest.mark.parametrize("flag", SESSION_FORMS)
def test_req75_a_session_flag_refused_for_a_claude_program_by_default(
    workspace, tmp_path, monkeypatch, flag
):
    """No `agent` key: a `claude` program defaults to claude-code, so the flag is refused."""
    ws = workspace()
    _set_tool(ws, f'cmd = ["claude", "{flag}", "-p", "{{prompt}}"]')
    _assert_refused(ws, tmp_path, monkeypatch, "fake", flag.split("=", 1)[0])


# ---------------------------------------------------------------- REQ-75 (b)


@pytest.mark.parametrize("flag", SESSION_FORMS[1:])  # both forms share one loader path (unit tier)
def test_req75_b_generic_agent_loads_with_the_same_command(workspace, flag):
    ws = workspace()
    _set_tool(ws, f'agent = "generic"\ncmd = ["agent", "{flag}", "-p", "{{prompt}}"]')
    r = _orch(ws, "status")
    assert r.returncode == 0, r.stderr
    r = _orch(ws, "run", "--once")
    assert r.returncode == 0, r.stderr


def test_req75_b_flag_like_text_inside_an_element_is_not_a_flag(workspace):
    """Only whole elements and the two `=` prefixes count; `--resumed` and a prompt do not."""
    ws = workspace(plugin_files=["plugins/claude.py"])
    _plugin(ws, "claude.py", CLAUDE_PLUGIN)
    _set_tool(ws, 'agent = "claude-code"\ncmd = ["agent", "--resumed", "-cx", "{prompt}"]')
    assert _orch(ws, "status").returncode == 0


# ---------------------------------------------------------------- REQ-75 (c)


def test_req75_c_reload_with_continue_keeps_old_cmd_and_next_run_has_no_flag(workspace, tmp_path):
    ws = workspace(plugin_files=["plugins/claude.py"])
    _plugin(ws, "claude.py", CLAUDE_PLUGIN)
    _set_tool(ws, 'agent = "claude-code"\ncmd = ["agent", "-p", "{prompt}"]')
    argv_log = tmp_path / "argv.log"
    hook = tmp_path / "hook.py"
    hook.write_text(ARGV_HOOK.format(log=str(argv_log)), encoding="utf-8")

    p, out = _run_in_background(ws)
    _set_tool(ws, 'agent = "claude-code"\ncmd = ["agent", "--continue", "-p", "{prompt}"]')
    out.wait_for("config reload failed")
    tid = _ticket(ws, hook)
    _wait_ready_to_merge(ws, tid, out)
    text = _stop(p, out)

    assert "config reload failed" in text
    assert "--continue" in text.split("config reload failed", 1)[1].splitlines()[0]
    assert "config reloaded" not in text
    argvs = _argvs(argv_log)
    assert argvs, "the agent was not started"
    assert all("--continue" not in a for a in argvs)


# ---------------------------------------------------------------- REQ-91

# The unit tier covers each codex resume form (test_codex_resume_forms_refused); two stand here.
RESUME_CMDS = [
    pytest.param(
        '["agent", "exec", "resume", "--last", "-p", "{prompt}"]', "resume", id="resume-last"
    ),
    pytest.param('["agent", "exec", "--last", "-p", "{prompt}"]', "--last", id="last-only"),
]


@pytest.mark.parametrize(("cmd", "needle"), RESUME_CMDS)
def test_req91_a_codex_resume_form_refused_at_start_without_write(
    workspace, tmp_path, monkeypatch, cmd, needle
):
    """REQ-91 (a): a codex tool with `resume`/`--last` exits 2 naming the tool, no bd write."""
    ws = workspace()
    _set_tool(ws, f'agent = "codex"\ncmd = {cmd}')
    _assert_refused(ws, tmp_path, monkeypatch, "fake", needle)


def test_req91_a_codex_resume_refused_for_a_codex_program_by_default(
    workspace, tmp_path, monkeypatch
):
    """REQ-91 (a): no `agent` key, program `codex` defaults to the codex strategy."""
    ws = workspace()
    _set_tool(ws, 'cmd = ["codex", "exec", "resume", "--last", "{prompt}"]')
    _assert_refused(ws, tmp_path, monkeypatch, "fake", "resume")


@pytest.mark.parametrize(("cmd", "needle"), RESUME_CMDS[:1])  # the other form shares the path
def test_req91_b_generic_agent_loads_with_the_same_command(workspace, cmd, needle):
    """REQ-91 (b): the same command with `agent = "generic"` loads."""
    ws = workspace()
    _set_tool(ws, f'agent = "generic"\ncmd = {cmd}')
    r = _orch(ws, "status")
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize(
    "cmd",
    [
        pytest.param('["agent", "resumed", "-p", "{prompt}"]', id="resumed"),
        pytest.param('["agent", "--last=1", "-p", "{prompt}"]', id="last-eq"),
        pytest.param('["agent", "-p", "please resume the --last task {prompt}"]', id="in-prompt"),
        pytest.param('["agent", "Resume", "--LAST", "-p", "{prompt}"]', id="case"),
    ],
)
def test_req91_b_only_whole_elements_count_for_codex(workspace, cmd):
    """REQ-91 edge: substrings, `=` forms and prompt text are not resume forms."""
    ws = workspace()
    _set_tool(ws, f'agent = "codex"\ncmd = {cmd}')
    r = _orch(ws, "status")
    assert r.returncode == 0, r.stderr


def test_req91_b_claude_code_tool_with_resume_element_loads(workspace):
    """REQ-91 is codex-only: `resume` as an element of a claude-code cmd loads."""
    ws = workspace(plugin_files=["plugins/claude.py"])
    _plugin(ws, "claude.py", CLAUDE_PLUGIN)
    _set_tool(ws, 'agent = "claude-code"\ncmd = ["agent", "resume", "-p", "{prompt}"]')
    r = _orch(ws, "status")
    assert r.returncode == 0, r.stderr


def test_req91_c_reload_with_last_keeps_old_cmd_and_next_run_has_no_resume(workspace, tmp_path):
    """REQ-91 (c): reload with `--last` -> `config reload failed`, old tools stay in force."""
    ws = workspace()
    _set_tool(ws, 'agent = "codex"\ncmd = ["agent", "-p", "{prompt}"]')
    argv_log = tmp_path / "argv.log"
    hook = tmp_path / "hook.py"
    hook.write_text(ARGV_HOOK.format(log=str(argv_log)), encoding="utf-8")

    p, out = _run_in_background(ws)
    _set_tool(ws, 'agent = "codex"\ncmd = ["agent", "--last", "-p", "{prompt}"]')
    out.wait_for("config reload failed")
    tid = _ticket(ws, hook)
    _wait_ready_to_merge(ws, tid, out)
    text = _stop(p, out)

    assert "config reload failed" in text
    assert "--last" in text.split("config reload failed", 1)[1].splitlines()[0]
    assert "config reloaded" not in text
    argvs = _argvs(argv_log)
    assert argvs, "the agent was not started"
    assert all("--last" not in a and "resume" not in a for a in argvs)


# ---------------------------------------------------------------- REQ-81 (a)


@pytest.mark.parametrize(("snippet", "key"), BAD_KEYS)
def test_req81_a_bad_tool_key_refused_at_start_without_write(
    workspace, tmp_path, monkeypatch, snippet, key
):
    ws = workspace()
    _set_tool(ws, f'cmd = ["agent", "-p", "{{prompt}}"]\n{snippet}')
    _assert_refused(ws, tmp_path, monkeypatch, "fake", key)


@pytest.mark.parametrize(("snippet", "key"), SAMPLE_KEYS)
def test_req81_a_bad_key_in_a_second_tool_names_that_tool(
    workspace, tmp_path, monkeypatch, snippet, key
):
    ws = workspace()
    p = ws.sys / "orch.toml"
    text = p.read_text(encoding="utf-8")
    assert "[tools.qwen]\n" in text
    p.write_text(text.replace("[tools.qwen]\n", f"[tools.qwen]\n{snippet}\n"), encoding="utf-8")
    _assert_refused(ws, tmp_path, monkeypatch, "qwen", key)


def test_req81_a_provider_empty_string_refused(workspace, tmp_path, monkeypatch):
    ws = workspace()
    _set_tool(ws, 'cmd = ["agent", "-p", "{prompt}"]\nprovider = ""')
    _assert_refused(ws, tmp_path, monkeypatch, "fake", "provider")


# ---------------------------------------------------------------- REQ-81 (b)


@pytest.mark.parametrize(("snippet", "key"), SAMPLE_KEYS)
def test_req81_b_reload_with_bad_key_keeps_config_and_old_strategy(
    workspace, tmp_path, snippet, key
):
    ws = workspace()
    argv_log = tmp_path / "argv.log"
    hook = tmp_path / "hook.py"
    hook.write_text(ARGV_HOOK.format(log=str(argv_log)), encoding="utf-8")

    p, out = _run_in_background(ws)
    _set_tool(ws, f'cmd = ["agent", "-p", "{{prompt}}"]\n{snippet}')
    out.wait_for("config reload failed")
    tid = _ticket(ws, hook)
    _wait_ready_to_merge(ws, tid, out)  # still dispatches: the old tool table is in force
    text = _stop(p, out)

    failed = [ln for ln in text.splitlines() if "config reload failed" in ln]
    assert failed
    assert "fake" in failed[0] and key in failed[0]
    assert "config reloaded" not in text
    argvs = _argvs(argv_log)
    assert argvs and all(a[1:2] == ["-p"] for a in argvs)


def test_req81_b_reload_changing_the_agent_to_unknown_keeps_the_old_one(workspace, tmp_path):
    """The old strategy is claude-code (stub): after a refused `cursor` reload it still is."""
    ws = workspace(plugin_files=["plugins/claude.py"])
    _plugin(ws, "claude.py", CLAUDE_PLUGIN)
    _set_tool(ws, 'agent = "claude-code"\ncmd = ["agent", "-p", "{prompt}"]')
    p, out = _run_in_background(ws)
    _set_tool(ws, 'agent = "cursor"\ncmd = ["agent", "-p", "{prompt}"]')
    out.wait_for("config reload failed")
    tid = _ticket(ws)
    _wait_ready_to_merge(ws, tid, out)
    text = _stop(p, out)
    assert "cursor" in text
    assert "config reloaded" not in text


# ---------------------------------------------------------------- REQ-81 (c)


def test_req81_c_plugin_strategy_loads_at_start(workspace):
    ws = workspace(plugin_files=["plugins/my.py"])
    _plugin(ws, "my.py", MY_AGENT_PLUGIN)
    _set_tool(ws, 'agent = "my-agent"\ncmd = ["agent", "-p", "{prompt}"]')
    r = _orch(ws, "status")
    assert r.returncode == 0, r.stderr
    tid = _ticket(ws)
    assert _orch(ws, "run", "--once").returncode == 0
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]


def test_req81_c_plugin_strategy_loads_on_reload(workspace):
    ws = workspace(plugin_files=["plugins/my.py"])
    _plugin(ws, "my.py", MY_AGENT_PLUGIN)
    p, out = _run_in_background(ws)
    _set_tool(ws, 'agent = "my-agent"\ncmd = ["agent", "-p", "{prompt}"]')
    out.wait_for("config reloaded")
    text = _stop(p, out)
    assert "config reload failed" not in text


def test_req81_c_without_the_plugin_the_same_agent_is_refused(workspace, tmp_path, monkeypatch):
    ws = workspace()
    _set_tool(ws, 'agent = "my-agent"\ncmd = ["agent", "-p", "{prompt}"]')
    _assert_refused(ws, tmp_path, monkeypatch, "fake", "my-agent")
