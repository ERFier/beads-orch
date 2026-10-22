"""REQ-99 (a)-(g): send-backs are counted and bounded, end to end (ADR-0018 Decision 5).

Offline: the real `orch` process runs against the fake `bd` and the fake agent in temporary git
repos. A merge gate that always fails (or sleeps past `timeout_s`) sends the ticket back every
cycle; the fake agent adds a unique file per run, so no cycle is a `no change after send-back`.

Cases proved elsewhere:
- (b) config shapes per value and the reload keeping the old value: tests/test_config.py
  (test_bad_max_sendbacks_rejected, test_reload_keeps_max_sendbacks).
- (c) the `orch init` template shows the key commented out, so it behaves as 3: tests/test_init.py
  (test_templates_show_commented_max_sendbacks); the default is exercised below by (a), (d), (g).
"""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from tests.e2e.test_flow import _state_ticket

REPO = "csaf-toolkit"
OLD = 'require_approval = true\ntest_command = "true"'
READS = {"list", "show", "ready", "children", "memories", "search", "dep"}
UNIQUE = "import time\nopen('run-%d.txt' % time.time_ns(), 'w').write('x')\n"
ROLES = """
[roles.archa]
level = "repo"
kind = "work"
tool = "fake"
prompt = "architect.md"
reference = "all"
review_role = ""
escalate_to = "archb"

[roles.archb]
level = "repo"
kind = "work"
tool = "fake"
prompt = "architect.md"
reference = "all"
review_role = ""
"""


def _approve_and_merge(ws, tid):
    """orch approve and the loop pass that merges; dispatch is paused so a send-back is not retried."""
    ws.orch("pause", "fake")
    try:
        return ws.orch("approve", tid) + ws.orch("run", "--once")
    finally:
        ws.orch("unpause", "fake")


def _set_keys(ws, keys, timeout=None):
    path = ws.root / "sys" / "orch.toml"
    text = path.read_text(encoding="utf-8").replace(OLD, "require_approval = true\n" + keys)
    if timeout:
        text = text.replace("timeout_s = 60", f"timeout_s = {timeout}")
    path.write_text(text, encoding="utf-8")


def _ticket(ws, tmp_path, test="true", role="arch"):
    hook = tmp_path / "hook.py"
    hook.write_text(UNIQUE)
    return ws.bd(
        REPO, "create", "Update readme", "-t", "docs", "-l", f"role:{role}",
        "-d", f"TEST: {test}\nFAKE_HOOK: {hook}", "-p", "1",
    )["id"]  # fmt: skip


def _st(ws, tid):
    return _state_ticket(ws, REPO, tid)


def _issue(ws, tid):
    return ws.issues(REPO)[tid]


def _develop(ws):
    r = subprocess.run(
        ["git", "rev-parse", "develop"],
        cwd=ws.root / REPO,
        check=True,
        capture_output=True,
        text=True,
    )
    return r.stdout.strip()


def _cycle(ws, tid):
    """One attempt, then the human approval whose merge gate fails; returns the approve output."""
    ws.orch("run", "--max", "1")
    assert "ready-to-merge" in _issue(ws, tid)["labels"], _st(ws, tid)
    return _approve_and_merge(ws, tid)


def _until_limit(ws, tid):
    for n in (1, 2, 3):
        out = _cycle(ws, tid)
        assert "send-back limit reached" not in out
        assert _st(ws, tid)["sendbacks"] == n
        i = _issue(ws, tid)
        assert i["status"] == "open" and "ready-to-merge" not in i["labels"]
        assert "needs-human" not in i["labels"]
    return _cycle(ws, tid)


def _assert_held_at_the_limit(ws, tid, out, before):
    assert "send-back limit reached:" in out
    i = _issue(ws, tid)
    assert "needs-human" in i["labels"]
    assert "ready-to-merge" not in i["labels"]
    assert i["status"] != "open", "a fourth reopen"
    assert _st(ws, tid)["sendbacks"] == 3
    assert _develop(ws) == before
    sent = [h for h in _st(ws, tid)["history"] if h.startswith("Sent back: ")]
    # ADR-0018 Decision 5 step 2 appends before the limit check: the three send-backs, plus the
    # entry for the one refused at the limit (which names why the ticket is held).
    assert len(sent) == 4
    assert all(len(h) - len("Sent back: ") <= 300 for h in sent)


# ---------------------------------------------------------------- (a)


def test_req99_a_always_failing_merge_gate_is_bound_at_three(workspace, tmp_path):
    ws = workspace()
    _set_keys(ws, 'test_command = "false"')
    tid = _ticket(ws, tmp_path)
    before = _develop(ws)
    out = _until_limit(ws, tid)
    _assert_held_at_the_limit(ws, tid, out, before)


def test_req99_a_always_timing_out_merge_gate_is_bound_at_three(workspace, tmp_path):
    """A timeout is a send-back like a failure; the limit is the one the failing gate shows."""
    ws = workspace()
    _set_keys(ws, 'test_command = "sleep 60"', timeout=10)
    tid = _ticket(ws, tmp_path)
    before = _develop(ws)
    out = _cycle(ws, tid)
    assert "send-back limit reached" not in out
    assert _st(ws, tid)["sendbacks"] == 1
    sent = [h for h in _st(ws, tid)["history"] if h.startswith("Sent back: ")]
    assert any("timed out" in h for h in sent)
    # the other two send-backs would be two more 10 s timeouts: store them instead
    path = ws.root / "sys" / ".orchestra" / "state.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    state["tickets"][f"{REPO}:{tid}"]["sendbacks"] = 3
    path.write_text(json.dumps(state), encoding="utf-8")
    out = _cycle(ws, tid)
    assert "send-back limit reached:" in out
    i = _issue(ws, tid)
    assert "needs-human" in i["labels"] and "ready-to-merge" not in i["labels"]
    assert i["status"] != "open", "a fourth reopen"
    assert _st(ws, tid)["sendbacks"] == 3
    assert _develop(ws) == before
    # the held ticket is not dispatched again
    ws.orch("run", "--once")
    assert _st(ws, tid)["sendbacks"] == 3


# ---------------------------------------------------------------- (b)

BAD = [
    pytest.param("0", id="zero"),
    pytest.param("-1", id="negative"),
    pytest.param('"3"', id="string"),
    pytest.param("3.5", id="float"),
    pytest.param("true", id="bool"),
]


def _bd_writes(log):
    if not log.exists():
        return []
    calls = [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]
    return [c for c in calls if c and c[0] not in READS]


def _break(ws, value):
    p = ws.root / "sys" / "orch.toml"
    p.write_text(
        p.read_text(encoding="utf-8").replace(
            "[general]\n", f"[general]\nmax_sendbacks = {value}\n", 1
        ),
        encoding="utf-8",
    )


@pytest.mark.parametrize("value", BAD)
@pytest.mark.parametrize("args", [("status",), ("run", "--once")], ids=["status", "run-once"])
def test_req99_b_invalid_max_sendbacks_exits_2_without_write(
    workspace, tmp_path, monkeypatch, value, args
):
    ws = workspace()
    tid = _ticket(ws, tmp_path)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    _break(ws, value)
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", *args], cwd=ws.sys, capture_output=True, text=True
    )
    assert r.returncode == 2, r.stdout + r.stderr
    assert "max_sendbacks" in r.stderr
    assert _bd_writes(log) == []
    assert _issue(ws, tid)["status"] == "open"


# ---------------------------------------------------------------- (d)


def _role(ws, tid, old, new):
    ws.bd(REPO, "label", "remove", tid, f"role:{old}")
    ws.bd(REPO, "label", "add", tid, f"role:{new}")


def test_req99_d_escalate_and_replan_between_send_backs_keep_the_count(workspace, tmp_path):
    ws = workspace(extra_roles=ROLES)
    _set_keys(ws, 'test_command = "false"')
    flag = tmp_path / "attempt-gate-passes"
    flag.write_text("")
    tid = _ticket(ws, tmp_path, test=f"test -f {flag}", role="archa")
    before = _develop(ws)

    _cycle(ws, tid)
    assert _st(ws, tid)["sendbacks"] == 1

    # an escalation: two red attempt gates move archa → archb and reset the attempts
    flag.unlink()
    for _ in range(4):
        ws.orch("run", "--max", "1")
        if "role:archb" in _issue(ws, tid)["labels"]:
            break
    assert "role:archb" in _issue(ws, tid)["labels"]
    assert _st(ws, tid)["attempts"] == 0
    assert _st(ws, tid)["sendbacks"] == 1
    flag.write_text("")

    _cycle(ws, tid)
    assert _st(ws, tid)["sendbacks"] == 2

    # a replan: the branch is dropped, the counters of the attempt are reset, sendbacks is not
    _role(ws, tid, "archb", "replan")
    ws.orch("run", "--max", "1")
    st = _st(ws, tid)
    assert st["replans"] == 1 and st["branch"] is None
    assert st["sendbacks"] == 2
    _role(
        ws,
        tid,
        "impl-complex" if "role:impl-complex" in _issue(ws, tid)["labels"] else "replan",
        "archb",
    )

    _cycle(ws, tid)
    assert _st(ws, tid)["sendbacks"] == 3
    out = _cycle(ws, tid)
    assert "send-back limit reached:" in out
    i = _issue(ws, tid)
    assert "needs-human" in i["labels"] and "ready-to-merge" not in i["labels"]
    assert i["status"] != "open"
    assert _st(ws, tid)["sendbacks"] == 3
    assert _develop(ws) == before


# ---------------------------------------------------------------- (e)
# The review-time conflict (REQ-98 (b)) and the merge-time conflict each add 1:
# tests/test_req_base_check.py asserts sendbacks == 1 for both. The post-run conflict (REQ-97 (e)) is
# asserted in tests/test_req_base_sync.py without an attempt; the count is asserted here.


def test_req99_e_post_run_conflict_adds_one_and_shares_the_counter(workspace, tmp_path):
    ws = workspace()
    _set_keys(ws, 'test_command = "false"')
    hook = tmp_path / "abort.py"
    hook.write_text(
        UNIQUE + "import subprocess, os\n"
        "if os.path.exists(subprocess.run(['git','rev-parse','--git-path','MERGE_HEAD'],"
        "capture_output=True,text=True).stdout.strip()):\n"
        "    subprocess.run(['git','merge','--abort'])\n"
    )
    tid = ws.bd(
        REPO, "create", "Update readme", "-t", "docs", "-l", "role:arch",
        "-d", f"TEST: true\nFAKE_HOOK: {hook}", "-p", "1",
    )["id"]  # fmt: skip
    _cycle(ws, tid)  # a merge-gate send-back: 1
    assert _st(ws, tid)["sendbacks"] == 1
    toolkit = ws.root / REPO
    (toolkit / "README").write_text("changed on develop\n")
    subprocess.run(["git", "commit", "-qam", "Change readme on develop"], cwd=toolkit, check=True)
    ws.orch("run", "--max", "1")  # the agent aborts the conflicting merge: post-run send-back
    st = _st(ws, tid)
    assert st["sendbacks"] == 2
    assert st["attempts"] == 0
    assert "conflicts after your run in: README" in st["findings"]
    assert sum(h.startswith("Sent back: ") for h in st["history"]) == 2


# ---------------------------------------------------------------- (f)


def test_req99_f_dirty_main_checkout_holds_without_counting(workspace, tmp_path):
    ws = workspace()
    tid = _ticket(ws, tmp_path)
    ws.orch("run", "--max", "1")
    st_before = dict(_st(ws, tid))
    (ws.root / REPO / "README").write_text("modified but not committed\n")
    _approve_and_merge(ws, tid)
    i = _issue(ws, tid)
    assert "needs-human" in i["labels"] and "ready-to-merge" in i["labels"]
    assert i["status"] not in ("open", "closed")
    st = _st(ws, tid)
    assert st["sendbacks"] == st_before["sendbacks"] == 0
    assert not any(h.startswith("Sent back: ") for h in st["history"])


def test_req99_f_gate_setup_failure_at_merge_holds_without_counting(workspace, tmp_path):
    ws = workspace()
    tid = _ticket(ws, tmp_path)
    ws.orch("run", "--max", "1")
    assert "ready-to-merge" in _issue(ws, tid)["labels"]
    sb = _st(ws, tid)["sendbacks"]
    _set_keys(ws, 'test_command = "true"\ngate_setup = "false"')
    _approve_and_merge(ws, tid)
    i = _issue(ws, tid)
    assert "needs-human" in i["labels"] and "ready-to-merge" in i["labels"]
    assert i["status"] != "open"
    st = _st(ws, tid)
    assert st["sendbacks"] == sb == 0
    assert not any(h.startswith("Sent back: ") for h in st["history"])


# ---------------------------------------------------------------- (g)


@pytest.mark.parametrize("bad", ["x", -5, True], ids=["string", "negative", "bool"])
def test_req99_g_malformed_stored_count_counts_as_the_limit(workspace, tmp_path, bad):
    ws = workspace()
    _set_keys(ws, 'test_command = "false"')
    tid = _ticket(ws, tmp_path)
    ws.orch("run", "--max", "1")
    f = ws.sys / ".orchestra" / "state.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    data["tickets"][f"{REPO}:{tid}"]["sendbacks"] = bad
    f.write_text(json.dumps(data), encoding="utf-8")
    out = _approve_and_merge(ws, tid)
    assert "Traceback" not in out
    assert "send-back limit reached:" in out
    i = _issue(ws, tid)
    assert "needs-human" in i["labels"] and "ready-to-merge" not in i["labels"]
    assert i["status"] != "open"
