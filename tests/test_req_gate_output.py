"""REQ-96 (a)-(e) and REQ-95 (a)-(g): the timeout tail and the failing-test ids from gate output.

REQ-95 (a)-(e) are unit cases that tests/test_gate.py already proves (`gate_test_ids` and the
failure finding); they are referenced below, with two finding-level additions here. (f) and (g)
and all of REQ-96 live here. Unit cases run `gitops.run_gate` on a temporary git repo with
`subprocess` spies; flow cases run the real `orch` against the fakes.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import pytest

from beads_orch import gitops
from beads_orch.config import C

e2e = pytest.mark.e2e
POSIX = pytest.mark.skipif(sys.platform == "win32", reason="POSIX only")

# Markers never appear literally in the command text: printf expands `%s`.
START = "printf 'STA%sRT' 1"
END = "printf 'EN%sD' 2"
START_OUT, END_OUT = "STA1RT", "EN2D"
BIG = "head -c 10000 /dev/zero | tr '\\0' x"
HEAD = "Acceptance gate timed out ("


def _git(path, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@e", *args],
        cwd=path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    p = tmp_path / "r"
    p.mkdir()
    _git(p, "init", "-q")
    (p / "a.txt").write_text("a\n")
    _git(p, "add", "a.txt")
    _git(p, "commit", "-qm", "init")
    return p


@pytest.fixture
def cfg(monkeypatch):
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {"timeout_s": 1}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    return C.repos["db"]


def _issue(cmd):
    return {"id": "t-1", "description": f"TEST: {cmd}"}


def _spy(monkeypatch):
    """Record the argv of every Popen and subprocess.run (git, gate shell, ...)."""
    calls = []
    real_popen, real_run = subprocess.Popen, subprocess.run

    class Spy(real_popen):
        def __init__(self, args, *a, **kw):
            calls.append(list(args) if isinstance(args, (list, tuple)) else [args])
            super().__init__(args, *a, **kw)

    def run(args, *a, **kw):
        calls.append(list(args) if isinstance(args, (list, tuple)) else [args])
        return real_run(args, *a, **kw)

    monkeypatch.setattr(subprocess, "Popen", Spy)
    monkeypatch.setattr(subprocess, "run", run)
    return calls


def _gate_starts(calls):
    return [c for c in calls if os.path.basename(c[0]) == "bash"]


def _set_keys(ws, keys, timeout=None):
    path = ws.root / "sys" / "orch.toml"
    text = path.read_text(encoding="utf-8").replace(
        'require_approval = true\ntest_command = "true"',
        "require_approval = true\n" + keys,
    )
    if timeout:
        text = text.replace("timeout_s = 60", f"timeout_s = {timeout}")
    path.write_text(text, encoding="utf-8")


def _ticket(ws, test_line):
    return ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "-d",
        f"TEST: {test_line}",
        "-p",
        "1",
    )["id"]


def _state(ws, tid):
    f = ws.sys / ".orchestra" / "state.json"
    return json.loads(f.read_text(encoding="utf-8"))["tickets"][f"csaf-toolkit:{tid}"]


def _failure_text(st):
    """What a failed attempt recorded: the finding if any, else the history entries."""
    return "\n".join([st.get("findings") or "", *st["history"]])


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:  # a zombie counts as gone
        with open(f"/proc/{pid}/stat", encoding="utf-8") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return True


# ------------------------------------------------------------------ REQ-96 (a)-(e)


@POSIX
def test_req96_a_timeout_keeps_end_of_output_within_cap(repo, cfg):
    cmd = f"{START}; {BIG}; {END}; sleep 30"
    start = time.monotonic()
    ok, why, kind = gitops.run_gate("db", _issue(cmd), str(repo))
    assert time.monotonic() - start < 25
    assert (ok, kind) == (False, "code")
    assert why.startswith(HEAD) and cmd in why and "after 1 s" in why
    assert END_OUT in why and START_OUT not in why
    assert len(why.split("last output:\n", 1)[1]) <= 2500


@e2e
@POSIX
def test_req96_a_flow_merge_finding_has_tail_not_head(workspace):
    # The attempt's history keeps only 1500 characters (d); the merge send-back finding is whole.
    ws = workspace()
    cmd = f"{START}; {BIG}; {END}; sleep 30"
    _set_keys(ws, f"test_command = '''{cmd}'''")
    tid = _ticket(ws, "true")
    ws.orch("run", "--once")
    _set_keys(ws, "", timeout=1)
    ws.orch("approve", tid)
    f = _state(ws, tid)["findings"]
    assert HEAD in f and cmd in f and "after 1 s" in f
    assert END_OUT in f and START_OUT not in f
    assert len(f.split("last output:\n", 1)[1]) <= 2500


@POSIX
def test_req96_b_silent_gate_reason_ends_with_last_output(repo, cfg):
    ok, why, kind = gitops.run_gate("db", _issue("sleep 30"), str(repo))
    assert (ok, kind) == (False, "code")
    assert why.startswith(HEAD) and why.endswith("last output:\n")


@POSIX
def test_req96_c_one_gate_start_and_grandchild_gone(repo, cfg, monkeypatch, tmp_path):
    cfg["gate_rerun"] = "true"  # a timeout must not use it
    pidfile = tmp_path / "pid"
    calls = _spy(monkeypatch)
    cmd = f"sleep 30 & echo $! > {pidfile}; wait"
    ok, why, kind = gitops.run_gate("db", _issue(cmd), str(repo))
    assert not ok and why.startswith(HEAD)
    assert len(_gate_starts(calls)) == 1
    pid = int(pidfile.read_text().strip())
    for _ in range(50):
        if not _alive(pid):
            break
        time.sleep(0.1)
    assert not _alive(pid), "the gate's sleep grandchild survived the timeout"


@e2e
@POSIX
def test_req96_d_history_entry_is_at_most_1500_characters(workspace):
    ws = workspace()
    _set_keys(ws, 'test_command = "true"', timeout=1)
    tid = _ticket(ws, f"{START}; {BIG}; {END}; sleep 30")
    ws.orch("run", "--once")
    entries = [h for h in _state(ws, tid)["history"] if h.startswith("Attempt with")]
    assert entries
    for e in entries:
        body = e.split(": ", 1)[1]
        assert len(body) <= 1500
        assert END_OUT in body


@e2e
@POSIX
def test_req96_e_merge_timeout_is_a_send_back_finding(workspace):
    ws = workspace()
    _set_keys(ws, 'test_command = "sleep 30"')
    tid = _ticket(ws, "true")
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    _set_keys(ws, "", timeout=1)
    ws.orch("approve", tid)
    st = _state(ws, tid)
    assert _failure_text(st).startswith("After merging develop: " + HEAD)
    assert ws.issues("csaf-toolkit")[tid]["status"] != "closed"


# ------------------------------------------------------------------ REQ-95
# (a)-(e): tests/test_gate.py (gate_test_ids unit cases, test ids around line 690-725) cover the
# extraction, the dropped ids, the cap of 10, non-pytest output and the linear-time inputs.
# Finding-level checks for (a) and (d) are added here.


@POSIX
def test_req95_a_finding_names_ids_before_tail(repo, cfg):
    cmd = "printf 'FAILED tests/test_a.py::test_x - E\\nERROR tests/test_b.py::test_y\\n'; exit 1"
    ok, why, _ = gitops.run_gate("db", _issue(cmd), str(repo))
    assert not ok
    ids = "Failing tests: tests/test_a.py::test_x, tests/test_b.py::test_y."
    assert ids in why and f"Reproduce with: {cmd}." in why
    assert why.index(ids) < why.index("Reproduce with") < why.index("\nFAILED tests/test_a")


@POSIX
def test_req95_d_finding_without_ids_has_no_failing_tests_sentence(repo, cfg):
    ok, why, _ = gitops.run_gate("db", _issue("echo boom; exit 1"), str(repo))
    assert not ok and "Failing tests:" not in why
    assert "Reproduce with: echo boom; exit 1." in why and why.endswith("boom\n")


FORGED = "printf 'FAILED tests/t.py::test_a\\nFAILED $(touch pwned)\\nFAILED --help\\n'; exit 1"


@POSIX
def test_req95_f_ids_never_reach_a_subprocess_argv(repo, cfg, monkeypatch, tmp_path):
    cfg["gate_rerun"] = "printf 'FAILED tests/t.py::test_a\\n'; exit 1"
    calls = _spy(monkeypatch)
    ok, why, _ = gitops.run_gate("db", _issue(FORGED), str(repo))
    assert not ok and "Failing tests: tests/t.py::test_a." in why
    assert "$(touch pwned)" not in why.split("Failing tests:")[1].split("Reproduce")[0]
    assert not (repo / "pwned").exists() and not (tmp_path / "pwned").exists()
    assert len(_gate_starts(calls)) == 2  # gate and rerun
    for argv in calls:
        for arg in argv:
            assert not arg.startswith("tests/t.py::test_a"), argv
            assert arg != "--help", argv


@e2e
@POSIX
def test_req95_f_flow_forged_ids_are_text_only(workspace, tmp_path, monkeypatch):
    ws = workspace()
    _set_keys(ws, 'test_command = "true"')
    tid = _ticket(ws, FORGED)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws.orch("run", "--once")
    assert log.read_text(encoding="utf-8").strip()
    for line in log.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        for a in json.loads(line)["argv"]:
            assert not a.startswith("tests/t.py::test_a"), line
            assert a != "--help", line
    assert not list(ws.root.rglob("pwned"))
    st = _state(ws, tid)
    assert "Failing tests: tests/t.py::test_a." in _failure_text(st)
    named = _failure_text(st).split("Failing tests:")[1].split("Reproduce")[0]
    assert "pwned" not in named and "--help" not in named
    assert st["attempts"] >= 1


@e2e
@POSIX
def test_req95_g_history_holds_ids_before_tail_and_is_bounded(workspace):
    ws = workspace()
    _set_keys(ws, 'test_command = "true"')
    cmd = "printf 'FAILED tests/t.py::test_a\\n'; head -c 9000 /dev/zero | tr '\\0' z; exit 1"
    tid = _ticket(ws, cmd)
    ws.orch("run", "--once")
    entries = [h for h in _state(ws, tid)["history"] if h.startswith("Attempt with")]
    assert entries
    for e in entries:
        body = e.split(": ", 1)[1]
        assert len(body) <= 1500
        assert "Failing tests: tests/t.py::test_a." in body
        assert body.index("Failing tests:") < body.index("zzzz")
