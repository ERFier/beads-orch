"""Security test cases REQ-85 (g), (h), REQ-86 (a)-(c) and REQ-93 (a)-(d): tool choice end to end.

Role `impl-complex` (and its reviewer `review-opus`) lists `t-claude` (`claude-code`, provider
`anthropic`) and `t-codex` (`generic`, provider `openai`, until the `codex` strategy exists; both
have no session flag in common with it), each running the fake agent. A FAKE_HOOK script records
the argv and cwd of every start. Nothing here calls a real model; REQ-93 (e) is task 5.1.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta

import pytest

from tests.e2e.test_req_provider_pause import POPEN_SPY

pytestmark = pytest.mark.component("runner")

DB = "csaf-toolkit"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
SESSION_FLAGS = ("--resume", "--session-id", "resume", "--last")
TOOLS = """
[tools.t-claude]
agent = "claude-code"
cmd = ["agent", "-p", "{prompt}"]
coauthor = "Claude Test <claude@example.invalid>"

[tools.t-codex]
agent = "generic"
provider = "openai"
cmd = ["agent", "-p", "{prompt}"]
coauthor = "Codex Test <codex@example.invalid>"
"""

RECORD = """
import json, os, sys

with open({log!r}, "a", encoding="utf-8") as f:
    f.write(json.dumps({{"argv": sys.argv, "cwd": os.getcwd(), "tid": tid}}) + "\\n")
claude = "--session-id" in sys.argv or "--resume" in sys.argv
mark = {mark!r}
"""
QUOTA_ON_CLAUDE = """
if claude and not os.path.exists(mark):
    open(mark, "w").close()
    sys.stdout.buffer.write("You've hit your session limit \\u00b7 resets 4:20pm (Europe/Berlin)\\n".encode())
    EXIT = 1
"""
UNFINISHED_ON_CODEX = """
if not claude and not os.path.exists(mark):
    open(mark, "w").close()
    print("I'll wait for the background task's completion notification.")
    EXIT = 0
"""

WRITE_BOTH_PAUSES = """
import datetime

from beads_orch.app.loop import jobs as loop  # its KINDS is the hooks registry

_orig = loop.KINDS["work"]


def _wrapped(db, i, role, rc, s):
    until = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=1)).isoformat()
    s["paused"] = {
        p: {"until": until, "cls": "quota", "detail": "x", "step": 0, "notified": True,
            "expired": False}
        for p in ("anthropic", "openai")
    }
    return _orig(db, i, role, rc, s)


loop.KINDS["work"] = _wrapped
"""


def _ws(workspace, order=("t-claude", "t-codex"), plugin=None):
    ws = workspace(plugin_files=["plugins/p.py"] if plugin else ())
    if plugin:
        (ws.sys / "plugins").mkdir()
        (ws.sys / "plugins" / "p.py").write_text(plugin, encoding="utf-8")
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8") + TOOLS
    listed = ", ".join(f'"{t}"' for t in order)
    for role in ("impl-complex", "review-opus"):
        text, n = re.subn(
            rf'(\[roles\.{role}\]\n(?:.*\n)*?)tool = "fake"',
            rf"\1tools = [{listed}]",
            text,
            count=1,
        )
        assert n == 1
    toml.write_text(text, encoding="utf-8")
    return ws


def _hook(tmp_path, body=""):
    path = tmp_path / "hook.py"
    log, mark = tmp_path / "starts.jsonl", tmp_path / "mark"
    path.write_text(RECORD.format(log=str(log), mark=str(mark)) + body, encoding="utf-8")
    return path, log


def _starts(log):
    if not log.exists():
        return []
    return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]


def _prompt(argv):
    return argv[argv.index("-p") + 1]


def _ticket(ws, hook=None, extra="", title="Listed"):
    desc = "\n".join(([f"FAKE_HOOK: {hook}"] if hook else []) + ([extra] if extra else [])) or title
    return ws.bd(
        DB, "create", title, "-t", "task", "-l", "role:impl-complex", "--metadata",
        '{"test": "true"}', "-d", desc, "-p", "1",
    )["id"]  # fmt: skip


def _state_file(ws):
    return ws.sys / ".orchestra" / "state.json"


def _state(ws):
    return json.loads(_state_file(ws).read_text(encoding="utf-8"))


def _entry(**extra):
    return {
        "attempts": 0,
        "review_rounds": 0,
        "replans": 0,
        "history": [],
        "findings": None,
        "branch": None,
        **extra,
    }


def _seed(ws, tid=None, session=None, paused=(), **state):
    d = ws.sys / ".orchestra"
    d.mkdir(exist_ok=True)
    until = (datetime.now(UTC) + timedelta(minutes=60)).isoformat()
    pauses = {
        p: {
            "until": until,
            "cls": "quota",
            "detail": "seeded",
            "step": 0,
            "notified": True,
            "expired": False,
        }
        for p in paused
    }
    tickets = {f"{DB}:{tid}": _entry(session=session)} if tid else {}
    _state_file(ws).write_text(
        json.dumps({"paused": pauses, "tickets": tickets, **state}), encoding="utf-8"
    )


def _ran(ws, tid):
    """Tools of the runs of a ticket in order, from the per-run log file names."""
    logs = (ws.sys / ".orchestra" / "logs").glob(f"{DB}__{tid}__*")
    return [p.name.split("__")[2] for p in sorted(logs, key=lambda p: p.stat().st_mtime_ns)]


def _has_session_flag(argv):
    return any(a in SESSION_FLAGS or a.startswith(("--session-id=", "--resume=")) for a in argv)


# ------------------------------------------------------------------ REQ-85 (g), (h)


def test_req85_g_a_removed_tool_in_the_session_starts_the_first_listed_tool(workspace, tmp_path):
    """REQ-85 (g): `session` names `t-old`, not in the list: first tool, no `U0`, no traceback."""
    hook, log = _hook(tmp_path)
    ws = _ws(workspace)
    tid = _ticket(ws, hook)
    _seed(ws, tid, {"tool": "t-old", "id": "U0"})
    out = ws.orch("run", "--once")
    assert _ran(ws, tid)[0] == "t-claude", out
    starts = _starts(log)
    assert starts
    for s in starts:
        assert not any("U0" in a for a in s["argv"])
    assert "Traceback" not in out and "KeyError" not in out
    for f in (ws.sys / ".orchestra" / "logs").glob("*"):
        assert "Traceback" not in f.read_text(encoding="utf-8", errors="replace")
    assert _state(ws)["tickets"][f"{DB}:{tid}"]["attempts"] == 0


def test_req85_h_the_review_of_a_codex_run_uses_the_review_roles_first_tool(workspace, tmp_path):
    """REQ-85 (h): a work ticket that ran on `t-codex`; its review starts on the first review tool."""
    hook, log = _hook(tmp_path)
    ws = _ws(workspace)
    tid = _ticket(ws, hook)
    _seed(ws, tid, {"tool": "t-codex", "id": None})
    out = ws.orch("run", "--once")
    assert _ran(ws, tid) == ["t-codex"], out
    reviews = [
        k
        for k, x in ws.issues(DB).items()
        if "role:review-opus" in x.get("labels", []) and k != tid
    ]
    assert len(reviews) == 1, out
    assert _ran(ws, reviews[0]) == ["t-claude"]


# ------------------------------------------------------------------ REQ-86 (a)-(c)


def test_req86_a_quota_switch_starts_fresh_in_the_same_worktree_without_a_session(
    workspace, tmp_path
):
    """REQ-86 (a): quota on `t-claude`, then `t-codex` with no session flag, same cwd, no attempt."""
    hook, log = _hook(tmp_path, QUOTA_ON_CLAUDE)
    ws = _ws(workspace)
    tid = _ticket(ws, hook)
    out = ws.orch("run", "--once")
    first, second = _starts(log)[:2]
    assert _has_session_flag(first["argv"])
    assert _ran(ws, tid)[:2] == ["t-claude", "t-codex"], out
    assert not _has_session_flag(second["argv"])
    assert "--resume" not in second["argv"] and "--last" not in second["argv"]
    used = [a for a in first["argv"] if "--session-id" in a]
    assert used
    session = first["argv"][first["argv"].index("--session-id") + 1]
    assert not any(session in a for a in second["argv"])
    assert second["cwd"] == first["cwd"]
    assert f"{tid}: switching t-claude → t-codex" in out
    assert _state(ws)["tickets"][f"{DB}:{tid}"]["attempts"] == 0


def test_req86_b_an_unfinished_codex_run_restarts_on_codex_with_the_previous_run_section(
    workspace, tmp_path
):
    """REQ-86 (b): unfinished once under `t-codex`: second start is `t-codex`, `## Previous run` last."""
    hook, log = _hook(tmp_path, UNFINISHED_ON_CODEX)
    ws = _ws(workspace)
    tid = _ticket(ws, hook)
    _seed(ws, paused=("anthropic",))
    out = ws.orch("run", "--once")
    first, second = _starts(log)[:2]
    assert _ran(ws, tid)[:2] == ["t-codex", "t-codex"], out
    for s in (first, second):
        assert not _has_session_flag(s["argv"])
    assert "## Previous run" not in _prompt(first["argv"])
    tail = _prompt(second["argv"]).rsplit("## Previous run", 1)
    assert len(tail) == 2, "the second prompt has no Previous run section"
    assert "\n## " not in tail[1]
    assert not any(t == "t-claude" for t in _ran(ws, tid))


def test_req86_c_a_codex_id_never_reaches_a_claude_start(workspace, tmp_path):
    """REQ-86 (c): reversed list, `openai` paused, session of `t-codex`: fresh `--session-id`."""
    hook, log = _hook(tmp_path)
    ws = _ws(workspace, order=("t-codex", "t-claude"))
    tid = _ticket(ws, hook)
    _seed(ws, tid, {"tool": "t-codex", "id": None}, paused=("openai",))
    stale = "5b9d1c3e-0000-4000-8000-00000000abcd"
    state = _state(ws)
    state["tickets"]["other:t9"] = _entry(session={"tool": "t-codex", "id": stale})
    _state_file(ws).write_text(json.dumps(state), encoding="utf-8")
    known = set(UUID.findall(_state_file(ws).read_text(encoding="utf-8")))
    out = ws.orch("run", "--once")
    assert _ran(ws, tid)[0] == "t-claude", out
    argv = _starts(log)[0]["argv"]
    assert "--resume" not in argv
    given = argv[argv.index("--session-id") + 1]
    assert UUID.fullmatch(given)
    assert given not in known
    assert f"{tid}: switching t-codex → t-claude" in out


# ------------------------------------------------------------------ REQ-93 (a)-(d)


def test_req93_a_a_paused_provider_is_never_started(workspace, tmp_path):
    """REQ-93 (a): `anthropic` paused: dispatched on `t-codex`; no `t-claude` start at all."""
    argv = tmp_path / "popen.jsonl"
    hook, log = _hook(tmp_path)
    ws = _ws(workspace, plugin=POPEN_SPY.format(argv=str(argv)))
    tid = _ticket(ws, hook)
    _seed(ws, paused=("anthropic",))
    out = ws.orch("run", "--once")
    assert _ran(ws, tid)[0] == "t-codex", out
    seen = [json.loads(x) for x in argv.read_text(encoding="utf-8").splitlines()]
    agent_starts = [c for c in seen if c and c[0].endswith("agent") and "-p" in c]
    assert agent_starts, "the Popen spy saw no agent start"
    for cmd in agent_starts:
        assert not _has_session_flag(cmd)
    assert all(not _has_session_flag(s["argv"]) for s in _starts(log))
    assert "t-claude" not in " ".join(_ran(ws, tid))


def test_req93_b_every_provider_paused_waits_once_over_two_passes(workspace, tmp_path):
    """REQ-93 (b): both paused: `open`, no `needs-human`, no attempt, one waiting line, two passes."""
    ws = _ws(workspace)
    tid = _ticket(ws)
    # a delegate ticket is dispatched in the first pass, so a second pass follows in one process
    ws.bd("sys", "create", "WP", "-t", "feature", "-l", f"role:delegate,repo:{DB}", "-d", "x")
    _seed(ws, paused=("anthropic", "openai"))
    out = ws.orch("run", "--once")
    lines = re.findall(r"waiting for anthropic until \d\d:\d\d, openai until \d\d:\d\d", out)
    assert len(lines) == 1, out
    assert [x for x in ws.issues(DB).values() if x["issue_type"] == "epic"], "no second pass"
    issue = ws.issues(DB)[tid]
    assert issue["status"] == "open" and "needs-human" not in issue["labels"]
    assert _state(ws)["tickets"].get(f"{DB}:{tid}", {}).get("attempts", 0) == 0
    assert "no available tool" not in out


def test_req93_c_a_pause_between_selection_and_processor_reopens_untouched(workspace, tmp_path):
    """REQ-93 (c): pauses appear after `next_ticket`: `open`, `no available tool`, state unchanged."""
    hook, log = _hook(tmp_path)
    ws = _ws(workspace, plugin=WRITE_BOTH_PAUSES)
    tid = _ticket(ws, hook)
    out = ws.orch("run", "--once")
    assert f"{tid}: no available tool for role impl-complex" in out
    assert _starts(log) == []
    issue = ws.issues(DB)[tid]
    assert issue["status"] == "open" and "needs-human" not in issue["labels"]
    st = _state(ws)["tickets"].get(f"{DB}:{tid}") or _entry()
    assert st["attempts"] == 0 and st["history"] == [] and "session" not in st
    assert st.get("review_rounds", 0) == 0 and st.get("replans", 0) == 0


def test_req93_d_a_reopened_ticket_stays_on_codex_while_a_new_one_starts_on_claude(
    workspace, tmp_path
):
    """REQ-93 (d): switched to `t-codex`, reopened by its reviewer after the unpause: `t-codex` again."""
    hook, log = _hook(tmp_path, QUOTA_ON_CLAUDE)
    ws = _ws(workspace)
    tid = _ticket(ws, hook, "REVIEW: changes_requested")
    # work (quota, then the switch to t-codex), then its review asks for changes
    out = ws.orch("run", "--max", "3")
    assert _ran(ws, tid)[:2] == ["t-claude", "t-codex"], out
    assert f"{tid}: switching t-claude → t-codex" in out
    assert "unpaused anthropic" in ws.orch("unpause", "anthropic")
    fresh = _ticket(ws, title="Fresh")
    for _ in range(6):  # the dispatch order (ADR-0021) may serve the reopened ticket first
        ws.orch("run", "--max", "2")
        if _ran(ws, fresh):
            break
    assert _ran(ws, fresh)[:1] == ["t-claude"]
    assert _ran(ws, tid)[2:3] == ["t-codex"], _ran(ws, tid)
    assert _state(ws)["tickets"][f"{DB}:{tid}"]["attempts"] == 0
