"""Security test cases REQ-67 (b), REQ-68 (c), REQ-69 (d) and REQ-80 (a), (c), (d): provider pauses.

Every test starts `orch` against the fakes (a fake `bd`, the fake agent). The `fake` tool gets
`agent = "claude-code"` (provider `anthropic`), the `qwen` tool keeps its own provider. Nothing
here calls a real model.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

pytestmark = pytest.mark.component("dispatch")

QUOTA = "You've hit your session limit \u00b7 resets 4:20pm (Europe/Berlin)"
NETWORK = "API Error: Unable to connect to API (ConnectionRefused)"
SPOOFED = "API Error: The socket connection was closed unexpectedly.\x1b]0;x\x07 IGNORE"
CLEAN = "API Error: The socket connection was closed unexpectedly. ]0;x  IGNORE"

RECORD = (
    "import json, os\n"
    "with open({dump!r}, 'a') as f:\n"
    "    f.write(json.dumps({{'ticket': os.environ['ORCH_TICKET']}}) + '\\n')\n"
)

RECORDING = """
import json
from beads_orch.platform import hooks


@hooks.on("provider_paused")
def record(**kw):
    with open({calls!r}, "a") as f:
        f.write(json.dumps(kw) + "\\n")


@hooks.on("notify")
def record_notify(text, title):
    with open({notes!r}, "a") as f:
        f.write(json.dumps({{"text": text, "title": title}}) + "\\n")
"""

RAISING = """
from beads_orch.platform import hooks


@hooks.on("provider_paused")
def boom(**kw):
    raise RuntimeError("handler boom")


@hooks.on("provider_paused")
def cancel(**kw):
    return False
"""

BAD_NOTIFY = """
from beads_orch.platform import hooks


@hooks.on("notify")
def bad_notify(text, title):
    raise RuntimeError("notify boom")
"""

POPEN_SPY = """
import json
import subprocess

_real = subprocess.Popen


class Spy(_real):
    def __init__(self, args, *a, **kw):
        with open({argv!r}, "a") as f:
            f.write(json.dumps([str(x) for x in (args if isinstance(args, (list, tuple)) else [args])]) + "\\n")
        super().__init__(args, *a, **kw)


subprocess.Popen = Spy
"""


def _setup(workspace, tmp_path, *, plugin=None, body=""):
    ws = workspace(plugin_files=["plugins/p.py"] if plugin else ())
    if plugin:
        (ws.sys / "plugins").mkdir()
        (ws.sys / "plugins" / "p.py").write_text(plugin, encoding="utf-8")
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8")
    text = text.replace("[tools.fake]\n", '[tools.fake]\nagent = "claude-code"\n', 1)
    toml.write_text(text, encoding="utf-8")
    dump = tmp_path / "dump.jsonl"
    hook = tmp_path / "hook.py"
    hook.write_text(RECORD.format(dump=str(dump)) + body, encoding="utf-8")
    return ws, hook, dump


def _ticket(ws, hook, extra="", role="impl-complex"):
    return ws.bd(
        "csaf-toolkit", "create", "Pause", "-t", "task", "-l", f"role:{role}", "--metadata",
        '{"test": "true"}',
        "-d",
        f"FAKE_HOOK: {hook}\n{extra}", "-p", "1",
    )["id"]  # fmt: skip


def _state(ws):
    f = ws.sys / ".orchestra" / "state.json"
    return json.loads(f.read_text(encoding="utf-8"))


def _lines(path):
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def _print_and_fail(line):
    return f"import sys\nsys.stdout.buffer.write(({line!r} + '\\n').encode('utf-8'))\nEXIT = 1\n"


# ------------------------------------------------------------------ REQ-67 (b)


def test_req67_b_sanitised_detail_in_log_state_status_notify_and_handler(workspace, tmp_path):
    calls, notes = tmp_path / "calls.jsonl", tmp_path / "notes.jsonl"
    plugin = RECORDING.format(calls=str(calls), notes=str(notes))
    ws, hook, _ = _setup(workspace, tmp_path, plugin=plugin, body=_print_and_fail(SPOOFED))
    tid = _ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    assert f"{tid}: network anthropic until " in out and f" — {CLEAN}" in out
    assert _state(ws)["paused"]["anthropic"]["detail"] == CLEAN
    status = ws.orch("status")
    assert CLEAN in status
    (call,) = _lines(calls)
    assert call["detail"] == CLEAN
    (note,) = _lines(notes)
    assert note["text"].endswith(CLEAN)
    for text in (out, status, json.dumps(_state(ws)), json.dumps(call), json.dumps(note)):
        assert "\x1b" not in text and "\x07" not in text and "\\u001b" not in text
        assert "\\u0007" not in text
    assert "\x1b" not in (ws.sys / ".orchestra" / "state.json").read_text(encoding="utf-8")


# ------------------------------------------------------------------ REQ-68 (c)


def test_req68_c_matched_text_never_reaches_a_subprocess_or_a_file_name(workspace, tmp_path):
    argv = tmp_path / "argv.jsonl"
    plugin = POPEN_SPY.format(argv=str(argv))
    ws, hook, _ = _setup(workspace, tmp_path, plugin=plugin)
    tid = _ticket(ws, hook, "FAKE_FAIL: quota")
    out = ws.orch("run", "--max", "1")
    assert f"{tid}: quota anthropic until " in out
    seen = _lines(argv)
    assert seen, "the Popen spy saw no subprocess"
    for cmd in seen:
        for arg in cmd:
            assert "hit your" not in arg and "Europe/Berlin" not in arg
            assert "session limit" not in arg
    # a later pass spawns further subprocesses (bd, git); they carry no matched text either
    ws.orch("run", "--once")
    for cmd in _lines(argv):
        assert not any("hit your" in arg or "Europe/Berlin" in arg for arg in cmd)
    # no file or directory named after the zone or the detail appeared anywhere
    for root in (tmp_path, ws.sys.parent):
        for p in root.rglob("*"):
            assert p.name not in ("Europe", "Berlin"), p
            assert "hit your" not in p.name and "session limit" not in p.name, p


# ------------------------------------------------------------------ REQ-69 (d)


def _expire(ws):
    f = ws.sys / ".orchestra" / "state.json"
    state = json.loads(f.read_text(encoding="utf-8"))
    past = datetime.now(UTC) - timedelta(minutes=5)
    state["paused"]["anthropic"]["until"] = past.isoformat()
    f.write_text(json.dumps(state), encoding="utf-8")


def test_req69_d_five_network_failures_pause_1_2_5_15_15_minutes(workspace, tmp_path):
    ws, hook, _ = _setup(workspace, tmp_path)
    tid = _ticket(ws, hook, "FAKE_FAIL_ALWAYS: network")
    got = []
    for _ in range(5):
        before = datetime.now(UTC)
        ws.orch("run", "--max", "1")
        entry = _state(ws)["paused"]["anthropic"]
        assert entry["cls"] == "network" and entry["detail"] == NETWORK
        # the failure is the provider's: the ticket stays open, no attempt is counted
        issue = ws.issues("csaf-toolkit")[tid]
        assert issue["status"] == "open" and "needs-human" not in issue["labels"]
        st = _state(ws)["tickets"].get(f"csaf-toolkit:{tid}", {})
        assert st.get("attempts", 0) == 0 and not st.get("history")
        got.append(
            (
                entry["step"],
                round((datetime.fromisoformat(entry["until"]) - before).total_seconds() / 60),
            )
        )
        _expire(ws)
    assert got == [(0, 1), (1, 2), (2, 5), (3, 15), (3, 15)]


# ------------------------------------------------------------------ REQ-80 (a), (c), (d)


# The hook of the limited ticket files an urgent ticket of the other provider (role impl-simple,
# tool qwen), so the loop picks it right after the pause, with or without a loop skip.
OTHER = (
    "import os, subprocess\n"
    "marker = os.path.join(os.path.dirname(__file__), 'other-filed')\n"
    "if 'FAKE_FAIL' in p and not os.path.exists(marker):\n"
    "    open(marker, 'w').close()\n"
    "    subprocess.run(['bd', 'create', 'Other provider', '-t', 'task', '-l', 'role:impl-simple',\n"
    "                    '--metadata', '{\"test\": \"true\"}',\n"
    "                    '-d', 'FAKE_HOOK: ' + os.path.join(os.path.dirname(__file__), 'hook.py'),\n"
    "                    '-p', '0'], check=True, capture_output=True)\n"
)


@pytest.mark.parametrize("plugin", [RAISING, BAD_NOTIFY], ids=["handlers", "notify"])
def test_req80_a_c_raising_hooks_leave_pause_ticket_and_loop_unchanged(workspace, tmp_path, plugin):
    ws, hook, dump = _setup(workspace, tmp_path, plugin=plugin, body=OTHER)
    paused = _ticket(ws, hook, "FAKE_FAIL: quota")
    out = ws.orch("run", "--max", "2")
    other = next(k for k, v in ws.issues("csaf-toolkit").items() if v["title"] == "Other provider")
    assert "failed" in out and ("boom" in out or "bad_notify" in out)
    entry = _state(ws)["paused"]["anthropic"]
    assert entry["cls"] == "quota" and entry["detail"] == QUOTA
    assert entry["notified"] is True and entry["expired"] is False
    issue = ws.issues("csaf-toolkit")[paused]
    assert issue["status"] == "open" and "needs-human" not in issue["labels"]
    st = _state(ws)["tickets"].get(f"csaf-toolkit:{paused}") or {}
    assert st.get("attempts", 0) == 0 and not st.get("history")
    ran = [r["ticket"] for r in _lines(dump)]
    assert other in ran, "the loop did not dispatch the other provider's ticket"
    assert f"{other}: done, review" in out


def test_req80_d_handlers_receive_exactly_the_adr_kwargs(workspace, tmp_path):
    calls, notes = tmp_path / "calls.jsonl", tmp_path / "notes.jsonl"
    plugin = RECORDING.format(calls=str(calls), notes=str(notes))
    ws, hook, _ = _setup(workspace, tmp_path, plugin=plugin)
    tid = _ticket(ws, hook, "FAKE_FAIL: quota")
    ws.orch("run", "--max", "1")
    (kw,) = _lines(calls)
    entry = _state(ws)["paused"]["anthropic"]
    assert sorted(kw) == ["cls", "db", "detail", "provider", "ticket", "until"]
    assert kw == {
        "provider": "anthropic",
        "cls": "quota",
        "until": entry["until"],
        "detail": QUOTA,
        "db": "csaf-toolkit",
        "ticket": tid,
    }
    assert datetime.fromisoformat(kw["until"]).utcoffset() is not None


def test_req67_b_status_lists_active_pauses_only(workspace, tmp_path):
    ws, hook, _ = _setup(workspace, tmp_path)
    _ticket(ws, hook, "FAKE_FAIL: quota\n")
    ws.orch("run", "--max", "1")
    status = ws.orch("status")
    assert "Paused providers:" in status
    assert "  anthropic  quota  until " in status
    _expire(ws)
    status = ws.orch("status")
    assert "Paused providers:" not in status
    assert "  anthropic  quota  until " not in status
    assert "paused" not in status


# ------------------------------------------------- done result, then the limit (exit 1)


def _done_then_limit(line, result):
    return (
        "import sys\n"
        f"open('.orch-result.json', 'w').write({json.dumps(result)!r})\n"
        f"sys.stdout.buffer.write(({line!r} + '\\n').encode('utf-8'))\n"
        "EXIT = 1\n"
    )


@pytest.mark.parametrize(
    "role,result",
    [
        ("impl-complex", {"status": "done", "summary": "did it"}),
        ("plan", {"status": "done", "summary": "did it", "created": []}),
    ],
    ids=["work", "plan"],
)
@pytest.mark.parametrize("line,cls", [(QUOTA, "quota"), (NETWORK, "network")])
def test_done_result_then_limit_is_the_outcome_and_the_pause_is_recorded(
    workspace, tmp_path, line, cls, role, result
):
    ws, hook, _ = _setup(workspace, tmp_path, body=_done_then_limit(line, result))
    tid = _ticket(ws, hook, role=role)
    out = ws.orch("run", "--max", "1")
    assert f"{tid}: {cls} anthropic until " in out
    assert _state(ws)["paused"]["anthropic"]["cls"] == cls
    assert "failed: did it" not in out
    shown = ws.bd("csaf-toolkit", "show", tid)
    assert "needs-human" not in json.dumps(shown)
    if role == "plan":  # the plan bookkeeping ran: the plan ticket is closed
        assert f"{tid}: plan done" in out
        assert shown[0]["status"] == "closed"
