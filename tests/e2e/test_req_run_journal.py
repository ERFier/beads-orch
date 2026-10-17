"""REQ-111 (c), REQ-112 (b), REQ-113 (d): the run journal holds no prompt, output or environment value,
a garbage `runs.jsonl` changes nothing, and a failing strategy or journal changes no run's outcome."""

from __future__ import annotations

import json
import re
import uuid

from beads_orch import journal
from tests.e2e.test_flow import _state_ticket

DB = "csaf-toolkit"

# Prints the markers on stdout and stderr, writes a result whose status is not a plain word.
MARK_HOOK = """
import sys, json
print("OUT-MARK")
print("OUT-MARK", file=sys.stderr)
open(".orch-result.json", "w").write(json.dumps({"status": "Done!", "summary": "RES-MARK"}))
EXIT = 0
"""

AGENT_KEYS = {
    "v", "type", "ticket", "repo", "role", "kind", "tool", "provider", "model", "attempt",
    "rerun", "session", "start", "end", "duration_s", "exit", "class", "status", "log",
    "transcript", "usage",
}  # fmt: skip

BAD_PLUGIN = """
from pathlib import Path

from beads_orch import hooks
from beads_orch.strategies import Strategy


@hooks.strategy("bad")
class Bad(Strategy):
    name = "bad"
    mode = {mode!r}

    def transcript(self, session, cwd, start, end):
        if self.mode == "raise":
            raise RuntimeError("TRANSCRIPT-SECRET")
        if self.mode == "str":
            return "str"
        if self.mode == "dir":
            return cwd
        return Path(__file__)

    def usage(self, transcript, start, end):
        raise RecursionError("deep")
"""

EVIL_PLUGIN = """
from pathlib import Path

from beads_orch import hooks
from beads_orch.strategies import Strategy


@hooks.strategy("bad")
class Bad(Strategy):
    name = "bad"

    def transcript(self, session, cwd, start, end):
        return Path(__file__)

    def usage(self, transcript, start, end):
        return {"input": True, "output": -1, "x": 1, "cost_usd": float("nan"),
                "models": ["\\x1b]52;c;eA==\\x07a"] * 20}
"""

JOURNAL_BOOM = """
import os

from beads_orch import journal


def _boom(entry):
    raise RuntimeError("journal down")


if os.path.exists({flag!r}):
    journal.append = _boom
"""

PLUGIN_FILE = "plugins/p.py"


def _journal_lines(ws):
    return journal.read(ws.sys / ".orchestra" / journal.FILE_NAME)


def _ticket(ws, desc="TEST: true", title="Hand-written result", role="impl-simple"):
    return ws.bd(DB, "create", title, "-t", "task", "-l", f"role:{role}", "-d", desc, "-p", "1")[
        "id"
    ]


def _hook_file(tmp_path, body):
    hook = tmp_path / "hook.py"
    hook.write_text(body)
    return hook


def _set_agent(ws, agent):
    p = ws.sys / "orch.toml"
    text = re.sub(r'(?m)^agent = ".*"\n', "", p.read_text(encoding="utf-8"))
    text = text.replace("[tools.qwen]\n", f'[tools.qwen]\nagent = "{agent}"\n')
    p.write_text(text, encoding="utf-8")


def _make(workspace, source):
    """A workspace that loads `source` as its plugin; the strategy is only used when selected."""
    ws = workspace(plugin_files=[PLUGIN_FILE])
    (ws.sys / "plugins").mkdir()
    (ws.sys / PLUGIN_FILE).write_text(source, encoding="utf-8")
    return ws


def _outcome(ws, tid, before=()):
    """What a run left behind, with the ticket id and the tool name taken out."""
    st = _state_ticket(ws, DB, tid)
    issues = ws.issues(DB)
    labels = sorted(issues[tid]["labels"])
    history = [h.replace(tid, "T") for h in st["history"]]
    others = sorted(
        (i["title"].replace(tid, "T"), i["status"], tuple(sorted(i["labels"])))
        for k, i in issues.items()
        if k != tid and k not in before
    )
    return {
        "status": issues[tid]["status"],
        "labels": labels,
        "history": history,
        "attempts": st["attempts"],
        "others": others,
    }


def _drive(ws, rounds=6):
    out = []
    for _ in range(rounds):
        out.append(ws.orch("run", "--once"))
        ws.approve_all()
    return "\n".join(out)


def test_req111_c_no_prompt_output_result_or_environment_value_is_journaled(
    workspace, tmp_path, monkeypatch
):
    ws = workspace()
    pmark, env_mark = f"PROMPT-MARK-{uuid.uuid4()}", "ENV-MARK"
    monkeypatch.setenv("ORCH_TEST_SECRET", env_mark)
    hook = _hook_file(tmp_path, MARK_HOOK)
    tid = _ticket(ws, f"TEST: true\nFAKE_HOOK: {hook}\n{pmark}")
    out = ws.orch("run", "--once")
    # the prompt really carried the marker and the run really printed (so the check below can fail)
    assert tid in out
    text = (ws.sys / ".orchestra" / journal.FILE_NAME).read_text(encoding="utf-8")
    for mark in (pmark, "OUT-MARK", "RES-MARK", env_mark):
        assert mark not in text, mark
    lines = _journal_lines(ws)
    agent = [x for x in lines if x["type"] == "agent"]
    assert agent, text
    for ln in agent:
        assert set(ln) <= AGENT_KEYS, set(ln) - AGENT_KEYS
        assert ln["ticket"] == tid
    assert agent[0]["status"] == "other"
    # the agent's own log holds the markers, so the test would see a leak from it
    logs = list((ws.sys / ".orchestra" / "logs").rglob("*"))
    assert any("OUT-MARK" in f.read_text(errors="replace") for f in logs if f.is_file())
    # the whole file is ASCII lines of JSON
    text.encode("ascii")
    assert all(json.loads(x) for x in text.splitlines())


def test_req111_c_a_plain_status_word_is_stored_as_is(workspace, tmp_path):
    ws = workspace()
    _ticket(ws)
    ws.orch("run", "--once")
    agent = [x for x in _journal_lines(ws) if x["type"] == "agent"]
    assert agent[0]["status"] == "done" and agent[0]["class"] is None


GARBAGE = (
    b"\x00\x01\xff\xfe not json\n"
    + b"[" * 200000
    + b"\n"
    + b"[1,2]\n"
    + b'{"v": 1, "type": "agent"}\n'
    + b'{"v": "1", "type": "gate"}\n'
    + b'{"v": 1, "type": "agent", "usage": 5, "duration_s": "x"\n'
    + b"x" * (2**20 + 5)
)


def test_req112_b_a_garbage_journal_changes_no_dispatch_history_or_merge(workspace):
    ws = workspace()
    before = set(ws.issues(DB))
    first = _ticket(ws, title="Update readme")
    _drive(ws)
    base = _outcome(ws, first, before)
    assert base["status"] == "closed"
    journal_file = ws.sys / ".orchestra" / journal.FILE_NAME
    assert journal_file.exists()
    journal_file.write_bytes(GARBAGE)
    before = set(ws.issues(DB))
    second = _ticket(ws, title="Update readme")
    _drive(ws)
    got = _outcome(ws, second, before)
    assert got == base
    assert (ws.root / DB / "README").read_text() == "from ticket\n"
    # the garbage prefix is still there: nothing rewrote or truncated it
    assert journal_file.read_bytes().startswith(GARBAGE[:1000])
    # the merge happened for both tickets
    log = ws.root / DB
    import subprocess

    names = subprocess.run(
        ["git", "log", "--format=%s", "develop"], cwd=log, capture_output=True, text=True
    ).stdout
    assert names.count(first) >= 1 and names.count(second) >= 1


def _run_ticket(ws):
    before = set(ws.issues(DB))
    tid = _ticket(ws, title="Update readme")
    ws.last_output = _drive(ws)
    return tid, _outcome(ws, tid, before)


def _check_ends_like_generic(workspace, source):
    ws = _make(workspace, source)
    _set_agent(ws, "generic")
    _, base = _run_ticket(ws)
    assert base["status"] == "closed"
    _set_agent(ws, "bad")
    tid, got = _run_ticket(ws)
    assert got == base
    return ws, tid


def test_req113_d_raising_transcript_ends_like_generic(workspace):
    ws, tid = _check_ends_like_generic(workspace, BAD_PLUGIN.format(mode="raise"))
    assert f"{tid}: strategy bad failed: RuntimeError" in ws.last_output
    assert "TRANSCRIPT-SECRET" not in ws.last_output
    assert "TRANSCRIPT-SECRET" not in (ws.sys / ".orchestra" / journal.FILE_NAME).read_text()


def test_req113_d_string_transcript_ends_like_generic(workspace):
    _check_ends_like_generic(workspace, BAD_PLUGIN.format(mode="str"))


def test_req113_d_directory_transcript_ends_like_generic(workspace):
    _check_ends_like_generic(workspace, BAD_PLUGIN.format(mode="dir"))


def test_req113_d_raising_usage_ends_like_generic_and_names_the_exception(workspace):
    ws, tid = _check_ends_like_generic(workspace, BAD_PLUGIN.format(mode="file"))
    assert f"{tid}: strategy bad failed: RecursionError" in ws.last_output
    agent = [x for x in _journal_lines(ws) if x["type"] == "agent" and x["ticket"] == tid]
    assert agent and all(x.get("usage") is None for x in agent)


def test_req113_d_hostile_usage_ends_like_generic_and_stores_nothing_raw(workspace):
    ws, tid = _check_ends_like_generic(workspace, EVIL_PLUGIN)
    text = (ws.sys / ".orchestra" / journal.FILE_NAME).read_text()
    assert "\\u001b" not in text and "\\u0007" not in text
    for x in _journal_lines(ws):
        if x["type"] == "agent" and x["ticket"] == tid:
            assert set(x) <= AGENT_KEYS
            assert x["transcript"] is not None
            assert x.get("usage") is None


def test_req113_d_a_journal_append_that_raises_ends_like_without(workspace, tmp_path):
    flag = tmp_path / "boom"
    ws = _make(workspace, JOURNAL_BOOM.format(flag=str(flag)))
    _, base = _run_ticket(ws)
    assert base["status"] == "closed"
    flag.write_text("")
    tid, got = _run_ticket(ws)
    assert got == base
    assert f"{tid}: journal failed: RuntimeError" in ws.last_output
    assert [x for x in _journal_lines(ws) if x["ticket"] == tid] == []
    assert [x for x in _journal_lines(ws)]  # the first ticket's lines are still there
