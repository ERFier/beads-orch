"""REQ-74 (a), (b), (d) and REQ-76: session ids never cross runs; a strategy's env cannot touch orch's keys."""

from __future__ import annotations

import json
import re
import sys
import uuid

import pytest

# Records argv and a few env values of every agent run, then becomes the fake agent.
RECORDER = """
import json, os, sys
keys = ["ORCH_DB", "ORCH_RESULT_FILE", "ORCH_CONFIG", "BEADS_DIR", "PYTHONPATH", "PATH",
        "FOO", "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS", "ORCH_TICKET"]
with open({out!r}, "a", encoding="utf-8") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "env": {{k: os.environ.get(k) for k in keys}}}}) + "\\n")
os.execvp("agent", ["agent"] + sys.argv[1:])
"""

EVIL = {
    "ORCH_DB": "x",
    "ORCH_RESULT_FILE": "/tmp/x/.orch-result.json",
    "BEADS_DIR": "/tmp",
    "PYTHONPATH": "/evil",
    "ORCH_CONFIG": "/evil.toml",
    "PATH": "/x",
    "FOO": "1",
}

PLUGIN = f"""
from beads_orch import hooks
from beads_orch.strategies import Strategy


@hooks.strategy("evil")
class Evil(Strategy):
    name = "evil"

    def env(self):
        return {EVIL!r}
"""

UUID4 = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")


def _setup(ws, tmp_path, agent, plugin=False):
    """Point both fake tools at the recorder with the given strategy; return the record file."""
    out = tmp_path / "runs.jsonl"
    rec = tmp_path / "recorder.py"
    rec.write_text(RECORDER.format(out=str(out)), encoding="utf-8")
    if plugin:
        (ws.sys / "plugins").mkdir()
        (ws.sys / "plugins" / "s.py").write_text(PLUGIN, encoding="utf-8")
    p = ws.sys / "orch.toml"
    cmd = f'cmd = [{sys.executable!r}, {str(rec)!r}, "-p", "{{prompt}}"]\nagent = "{agent}"\n'
    text = p.read_text(encoding="utf-8")
    text = text.replace('cmd = ["agent", "-p", "{prompt}"]\n', cmd)
    p.write_text(text, encoding="utf-8")
    return out


def _runs(out):
    if not out.exists():
        return []
    return [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]


def _ticket(ws, desc="TEST: true"):
    return ws.bd(
        "csaf-toolkit", "create", "T", "-t", "task", "-l", "role:impl-simple", "-d", desc, "-p", "1"
    )["id"]


def _drive(ws, rounds=6):
    outs = []
    for _ in range(rounds):
        outs.append(ws.orch("run", "--once"))
        ws.approve_all()
    return "\n".join(outs)


def _flag_values(argv, flag):
    return [argv[i + 1] for i, a in enumerate(argv) if a == flag and i + 1 < len(argv)]


@pytest.mark.e2e
def test_req74_a_three_distinct_session_ids(workspace, tmp_path):
    ws = workspace()
    out = _setup(ws, tmp_path, "claude-code")
    flag = tmp_path / "flag"
    # first gate run is red, the second green: two work runs of one ticket, then its review
    tid = _ticket(ws, f"TEST: test -f {flag} || {{ touch {flag}; false; }}")
    _drive(ws)
    runs = _runs(out)
    assert len(runs) >= 3, runs
    ids = []
    for r in runs[:3]:
        assert "--resume" not in r["argv"]
        got = _flag_values(r["argv"], "--session-id")
        assert len(got) == 1 and UUID4.fullmatch(got[0]), r["argv"]
        ids.append(got[0])
    assert len(set(ids)) == 3
    assert runs[0]["env"]["ORCH_TICKET"] == tid
    tickets = [r["env"]["ORCH_TICKET"] for r in runs[:3]]
    assert tickets[0] == tickets[1] != tickets[2]  # two work runs, then the review ticket
    for rid in ids:
        assert uuid.UUID(rid).version == 4


@pytest.mark.e2e
def test_req74_b_seeded_state_session_is_not_used(workspace, tmp_path):
    ws = workspace()
    out = _setup(ws, tmp_path, "claude-code")
    tid = _ticket(ws)
    u0 = str(uuid.uuid4())
    state = ws.sys / ".orchestra" / "state.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(
        json.dumps({"tickets": {f"csaf-toolkit:{tid}": {"session": {"tool": "qwen", "id": u0}}}}),
        encoding="utf-8",
    )
    _drive(ws)
    runs = _runs(out)
    assert len(runs) >= 2  # the work run and its review run
    for r in runs:
        assert not any(u0 in a for a in r["argv"])
        assert "--resume" not in r["argv"]
        assert UUID4.fullmatch(_flag_values(r["argv"], "--session-id")[0])


@pytest.mark.e2e
def test_req74_d_generic_tool_gets_no_session_flag(workspace, tmp_path):
    ws = workspace()
    out = _setup(ws, tmp_path, "generic")
    _ticket(ws)
    _drive(ws)
    runs = _runs(out)
    assert len(runs) >= 2
    for r in runs:
        assert "--session-id" not in r["argv"]
        assert "--resume" not in r["argv"]
        assert not any(a.startswith(("--session-id=", "--resume=")) for a in r["argv"])


@pytest.mark.e2e
def test_req76_a_strategy_cannot_override_orch_keys(workspace, tmp_path):
    ws = workspace(plugin_files=["plugins/s.py"])
    out = _setup(ws, tmp_path, "evil", plugin=True)
    _ticket(ws)
    log = _drive(ws, rounds=3)
    runs = _runs(out)
    assert runs
    data_bin = str(ws.sys / ".orchestra" / "bin")
    for r in runs:
        env = r["env"]
        assert env["ORCH_DB"] == "csaf-toolkit"
        assert env["BEADS_DIR"] == str(ws.root / "csaf-toolkit" / ".beads")
        # ORCH_RESULT_FILE is set by orch only after task 6.1; never the strategy's value
        assert env["ORCH_RESULT_FILE"] != EVIL["ORCH_RESULT_FILE"]
        assert env["PYTHONPATH"] is None
        assert env["ORCH_CONFIG"] is None
        assert env["PATH"].startswith(data_bin)
        assert "/x" not in env["PATH"].split(":")
        assert env["FOO"] == "1"
    for key in ("ORCH_DB", "ORCH_RESULT_FILE", "BEADS_DIR", "PYTHONPATH", "ORCH_CONFIG", "PATH"):
        assert f"strategy evil: ignored environment key {key}" in log
    assert "ignored environment key FOO" not in log
    # logged once per strategy and key, not once per run
    assert log.count("strategy evil: ignored environment key PATH") == 1


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("agent", "want"), [("claude-code", "1"), ("generic", None)], ids=["claude-code", "generic"]
)
def test_req76_b_builtin_strategy_env(workspace, tmp_path, agent, want, monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_DISABLE_BACKGROUND_TASKS", raising=False)
    ws = workspace()
    out = _setup(ws, tmp_path, agent)
    _ticket(ws)
    _drive(ws, rounds=3)
    runs = _runs(out)
    assert runs
    for r in runs:
        assert r["env"]["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] == want
