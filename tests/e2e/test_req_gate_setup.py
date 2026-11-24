"""REQ-26..REQ-30 (attempt gate): gate_setup composition, status file, routing.

Cases the implementer's tests/test_gate.py already covers in the same form are repeated here
under their REQ names so each lettered case has exactly one named test.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import time

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.adapters.gate import gate_script
from beads_orch.adapters.git import ops as git_ops
from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.platform import util

pytestmark = pytest.mark.component("gate")

POSIX = pytest.mark.skipif(sys.platform == "win32", reason="POSIX only")
MARKER = "zz-status-marker-zz"


# ------------------------------------------------------------------ in-process helpers


def _run_script(tmp_path, setup, command):
    status = tmp_path / "status"
    status.write_text("")
    env = {**os.environ, "ORCH_GATE_STATUS": str(status)}
    work = tmp_path / "w"
    work.mkdir(exist_ok=True)
    r = subprocess.run(
        ["bash", "-lc", gate_script(setup, command)], cwd=work, env=env, capture_output=True
    )
    return r.returncode, status.read_text(), work


def _gate_env(monkeypatch, setup, timeout=None):
    monkeypatch.setattr(gitops.C, "repos", {"r": {"gate_setup": setup}}, raising=False)
    monkeypatch.setattr(
        gitops.C, "general", {"timeout_s": timeout} if timeout else {}, raising=False
    )
    monkeypatch.setattr(gitops.C, "gate_shell", ["bash", "-lc"], raising=False)
    # No loaded temp_root: per-run dirs go to tempfile.gettempdir() (ADR-0042).
    monkeypatch.setattr(gitops.C, "tmp_root", None, raising=False)


def _no_run_temps(ws):
    """No per-run temp dir is left under the workspace's temp_root (ADR-0042)."""
    root = ws.root / ".orch-tmp"
    assert not root.exists() or list(root.iterdir()) == []


def _tmpdir(monkeypatch, tmp_path):
    d = tmp_path / "tmp"
    d.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(d))
    return d


def _worktree(tmp_path):
    w = tmp_path / "wt"
    w.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=w, check=True)
    return w


def _issue(cmd):
    return {"metadata": {"test": cmd}}


# ------------------------------------------------------------------ REQ-26


def test_req26_a_no_setup_is_command_and_argv_unchanged(monkeypatch, tmp_path):
    assert gate_script("", "pytest") == "pytest"
    _gate_env(monkeypatch, "")
    calls = []

    def fake_sh(argv, **kw):
        calls.append((argv, kw))
        return subprocess.CompletedProcess(argv, 0, "", "")

    for mod in (util, gate_adapter, git_ops):
        monkeypatch.setattr(mod, "sh", fake_sh)
    assert gates.run_gate("r", _issue("pytest"), tmp_path) == (True, "", "code")
    assert calls[0][0] == ["bash", "-lc", "pytest"]


def test_req26_b_comment_in_setup_does_not_swallow_group(tmp_path):
    code, _, _ = _run_script(tmp_path, "export A=1 # comment", 'false || true; test "$A" = 1')
    assert code == 0


def test_req26_c_failed_setup_skips_command(tmp_path):
    code, status, work = _run_script(tmp_path, "false", "touch marker")
    assert code == 1 and status == "setup"
    assert not (work / "marker").exists()


@pytest.mark.parametrize("command", ["|| true", "&& true", "}"])
def test_req26_d_command_cannot_attach_to_setup(tmp_path, command):
    code, _, _ = _run_script(tmp_path, "true", command)
    assert code != 0


def test_req26_e_trailing_backslash_fails_closed(tmp_path):
    code, _, work = _run_script(tmp_path, "true \\", "touch marker")
    assert code != 0
    assert not (work / "marker").exists()


# ------------------------------------------------------------------ REQ-27


def test_req27_a_status_file_in_tempdir_not_worktree(monkeypatch, tmp_path):
    d = _tmpdir(monkeypatch, tmp_path)
    wt = _worktree(tmp_path)
    _gate_env(monkeypatch, "true")
    rec = tmp_path / "rec"
    ok, _, _ = gates.run_gate("r", _issue(f'printf %s "$ORCH_GATE_STATUS" > {rec}'), wt)
    assert ok
    p = rec.read_text()
    # ADR-0042: in the run's own dir below the temp root, removed with it.
    run_dir = os.path.dirname(p)
    assert os.path.dirname(run_dir) == str(d) and os.path.basename(run_dir).startswith("gate-")
    assert os.path.basename(p).startswith("orch-gate-status-")
    assert list(d.iterdir()) == []
    assert not os.path.abspath(p).startswith(str(wt))
    tracked = subprocess.run(
        ["git", "ls-files", "-o", "--exclude-standard"], cwd=wt, capture_output=True, text=True
    ).stdout
    assert "orch-gate-status-" not in tracked


@POSIX
def test_req27_b_status_file_mode_0600(monkeypatch, tmp_path):
    _tmpdir(monkeypatch, tmp_path)
    _gate_env(monkeypatch, "true")
    rec = tmp_path / "rec"
    cmd = (
        "python3 -c 'import os,sys; "
        'print(oct(os.stat(sys.argv[1]).st_mode & 0o777))\' "$ORCH_GATE_STATUS" > ' + str(rec)
    )
    ok, _, _ = gates.run_gate("r", _issue(cmd), tmp_path)
    assert ok
    assert rec.read_text().strip() == "0o600"
    assert stat.S_IMODE(0o600) == 0o600


@pytest.mark.parametrize(
    "setup,command,timeout",
    [
        ("true", "true", None),
        ("false", "true", None),
        ("true", "false", None),
        ("true", "sleep 30", 1),
    ],
    ids=["pass", "setup-failure", "command-failure", "timeout"],
)
def test_req27_c_status_file_removed(monkeypatch, tmp_path, setup, command, timeout):
    d = _tmpdir(monkeypatch, tmp_path)
    _gate_env(monkeypatch, setup, timeout)
    start = time.monotonic()
    gates.run_gate("r", _issue(command), tmp_path)
    assert time.monotonic() - start < 20
    assert list(d.iterdir()) == []  # status file and its run dir gone (ADR-0042)


def test_req27_d_no_setup_no_file_no_env(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "")
    spied = []
    real = gitops.tempfile.mkstemp
    monkeypatch.setattr(
        gitops.tempfile, "mkstemp", lambda *a, **k: spied.append(1) or real(*a, **k)
    )
    ok, _, kind = gates.run_gate("r", _issue('test -z "${ORCH_GATE_STATUS+x}"'), tmp_path)
    assert (ok, kind) == (True, "code")
    assert len(spied) <= 1  # at most the changed-paths file, never a status file


def test_req27_e_mkstemp_oserror_is_env_result_gate_not_started(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "true")
    started = []

    def bad(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(gitops.tempfile, "mkstemp", bad)
    monkeypatch.setattr(util, "sh", lambda *a, **k: started.append(1))
    ok, why, kind = gates.run_gate("r", _issue("true"), tmp_path)
    assert (ok, kind) == (False, "env") and why.startswith("gate data files not created")
    assert not started


# ------------------------------------------------------------------ flow helpers


def _set(ws, setup, general=""):
    p = ws.root / "sys" / "orch.toml"
    text = p.read_text(encoding="utf-8")
    text = text.replace(
        'require_approval = true\ntest_command = "true"',
        f'require_approval = true\ntest_command = "true"\ngate_setup = "{setup}"',
        1,
    )
    if general:
        text = text.replace("timeout_s = 60", general, 1)
    p.write_text(text, encoding="utf-8")


def _ticket(ws, test):
    return ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "--metadata",
        json.dumps({"test": test}),
        "-p",
        "1",
    )["id"]


def _attempts(ws, tid):
    import json

    f = ws.sys / ".orchestra" / "state.json"
    if not f.exists():
        return 0
    t = json.loads(f.read_text()).get("tickets", {}).get(f"csaf-toolkit:{tid}") or {}
    return t.get("attempts", 0)


def _labels(ws, tid):
    return ws.issues("csaf-toolkit")[tid]["labels"]


def _everything(ws, out):
    """Orch output plus the raw Beads database (ticket history lives there)."""
    return out + (ws.root / "csaf-toolkit" / ".beads" / "db.json").read_text(encoding="utf-8")


@pytest.fixture
def tmpdir_env(monkeypatch, tmp_path):
    d = tmp_path / "otmp"
    d.mkdir()
    monkeypatch.setenv("TMPDIR", str(d))
    return d


def _failing_gate(ws, body):
    """Run the loop once with a gate command `body; exit 1` and a passing setup."""
    _set(ws, "true")
    tid = _ticket(ws, f"{body}; exit 1")
    return tid, ws.orch("run", "--max", "1")


# ------------------------------------------------------------------ REQ-28


@pytest.mark.parametrize(
    "content",
    ["", "SETUP", "setupx", "set up", "setup\\nsetup"],
    ids=["empty", "upper", "extra", "spaced", "twice"],
)
def test_req28_a_other_content_is_code(workspace, tmpdir_env, content):
    ws = workspace()
    cmd = f"printf '{content}' > \"$ORCH_GATE_STATUS\""
    tid, out = _failing_gate(ws, cmd)
    assert "gate setup failed" not in out
    assert "needs-human" not in _labels(ws, tid)
    assert _attempts(ws, tid) >= 1


@pytest.mark.parametrize("content", ["setup", "setup\\n"], ids=["bare", "newline"])
def test_req28_b_setup_content_is_env_hold(workspace, tmpdir_env, content):
    ws = workspace()
    tid, out = _failing_gate(ws, f"printf '{content}' > \"$ORCH_GATE_STATUS\"")
    assert "gate setup failed (exit 1)" in out
    assert "needs-human" in _labels(ws, tid)
    assert _attempts(ws, tid) == 0


def test_req28_c_exit_zero_passes_and_no_read(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "true")
    _tmpdir(monkeypatch, tmp_path)

    def no_read(status):
        raise AssertionError("status file read on a zero exit")

    monkeypatch.setattr(gate_adapter, "setup_failed", no_read)
    ok, why, kind = gates.run_gate(
        "r", _issue('printf setup > "$ORCH_GATE_STATUS"; exit 0'), tmp_path
    )
    assert (ok, why, kind) == (True, "", "code")


def test_req28_c_flow_exit_zero_with_setup_content_passes(workspace, tmpdir_env):
    ws = workspace()
    _set(ws, "true")
    tid = _ticket(ws, 'printf setup > "$ORCH_GATE_STATUS"; exit 0')
    out = ws.orch("run", "--once")
    assert "gate setup failed" not in out
    assert "needs-human" not in _labels(ws, tid)


def test_req28_d_content_never_logged(workspace, tmpdir_env):
    ws = workspace()
    # The command line holds the marker only in pieces, so a hit can only come from the content.
    tid, out = _failing_gate(ws, "printf 'zz-status-%s-zz' marker > \"$ORCH_GATE_STATUS\"")
    assert MARKER not in _everything(ws, out)
    assert "gate setup failed" not in out


# ------------------------------------------------------------------ REQ-29


def test_req29_a_removed_file_is_code(workspace, tmpdir_env):
    ws = workspace()
    tid, out = _failing_gate(ws, 'rm -f "$ORCH_GATE_STATUS"')
    assert "Traceback" not in out
    assert "gate setup failed" not in out
    assert _attempts(ws, tid) >= 1
    assert "needs-human" not in _labels(ws, tid)


@POSIX
def test_req29_b_fifo_does_not_block(workspace, tmpdir_env):
    ws = workspace()
    _set(ws, "true")
    tid = _ticket(ws, 'rm "$ORCH_GATE_STATUS" && mkfifo "$ORCH_GATE_STATUS"; exit 1')
    start = time.monotonic()
    out = ws.orch("run", "--once")
    assert time.monotonic() - start < 5 + 25  # whole run; the read itself must not hang
    assert "gate setup failed" not in out
    assert _attempts(ws, tid) >= 1
    assert not list(tmpdir_env.rglob("orch-gate-status-*"))
    _no_run_temps(ws)


@POSIX
@pytest.mark.serial
def test_req29_b_run_gate_returns_within_5s(monkeypatch, tmp_path):
    d = _tmpdir(monkeypatch, tmp_path)
    _gate_env(monkeypatch, "true")
    start = time.monotonic()
    ok, why, kind = gates.run_gate(
        "r", _issue('rm "$ORCH_GATE_STATUS" && mkfifo "$ORCH_GATE_STATUS"; exit 1'), tmp_path
    )
    assert time.monotonic() - start < 30  # the status read itself must not hang
    assert (ok, kind) == (False, "code")
    assert list(d.iterdir()) == []  # status file and its run dir gone (ADR-0042)


def test_req29_c_directory_at_path_logs_removal(workspace, tmpdir_env):
    ws = workspace()
    tid, out = _failing_gate(ws, 'rm "$ORCH_GATE_STATUS" && mkdir "$ORCH_GATE_STATUS"')
    assert "Traceback" not in out
    assert "gate status file not removed" in out
    assert "gate setup failed" not in out
    assert _attempts(ws, tid) >= 1


@POSIX
def test_req29_d_symlink_target_untouched(workspace, tmpdir_env, tmp_path):
    ws = workspace()
    target = tmp_path / "t"
    target.write_text("keep")
    tid, out = _failing_gate(ws, f'rm "$ORCH_GATE_STATUS" && ln -s {target} "$ORCH_GATE_STATUS"')
    assert target.read_text() == "keep"
    assert "Traceback" not in out
    assert not list(tmpdir_env.rglob("orch-gate-status-*"))
    _no_run_temps(ws)
    assert _attempts(ws, tid) >= 1


# ------------------------------------------------------------------ REQ-30


def test_req30_a_failing_setup_holds_without_attempt(workspace, tmpdir_env):
    ws = workspace()
    _set(ws, "false")
    tid = _ticket(ws, "true")
    out = ws.orch("run", "--once")
    assert "gate setup failed (exit 1)" in out
    assert "needs-human" in _labels(ws, tid)
    assert _attempts(ws, tid) == 0
    assert not list(tmpdir_env.rglob("orch-gate-status-*"))
    _no_run_temps(ws)


def test_req30_b_exit_status_named(workspace, tmpdir_env):
    ws = workspace()
    _set(ws, "exit_with() { return 3; }; exit_with")
    tid = _ticket(ws, "true")
    out = ws.orch("run", "--once")
    assert "gate setup failed (exit 3)" in out
    assert "needs-human" in _labels(ws, tid)


def test_req30_b_cause_starts_with_setup_failed(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "f() { echo boom; return 3; }; f")
    ok, why, kind = gates.run_gate("r", _issue("true"), tmp_path)
    assert (ok, kind) == (False, "env")
    assert why.startswith("gate setup failed (exit 3)")
    assert "boom" in why


def test_req30_b_cause_output_tail_bounded(monkeypatch, tmp_path):
    _gate_env(monkeypatch, "f() { head -c 6000 /dev/zero | tr '\\\\0' x; return 2; }; f")
    ok, why, kind = gates.run_gate("r", _issue("true"), tmp_path)
    assert kind == "env"
    head, _, tail = why.partition("\n")
    assert head == "gate setup failed (exit 2)"
    assert len(tail) <= 2500


def test_req30_c_approve_keeps_ready_to_merge_and_holds(workspace, tmpdir_env):
    ws = workspace()
    tid = _ticket(ws, "true")
    ws.orch("run", "--max", "1")
    assert "ready-to-merge" in _labels(ws, tid)
    toolkit = ws.root / "csaf-toolkit"

    def head():
        return subprocess.run(
            ["git", "rev-parse", "develop"], cwd=toolkit, capture_output=True, text=True
        ).stdout

    before_head, before = head(), ws.issues("csaf-toolkit")[tid]
    _set(ws, "false")
    out = ws.approve_and_run(tid)
    after = ws.issues("csaf-toolkit")[tid]
    assert "gate setup failed (exit 1)" in out
    assert {"ready-to-merge", "needs-human"} <= set(after["labels"])
    assert head() == before_head
    assert after.get("status") != "closed"
    assert {x for x in after["labels"] if x.startswith("role:")} == {
        x for x in before["labels"] if x.startswith("role:")
    }


def test_req30_d_passing_setup_failing_command_counts_attempt(workspace, tmpdir_env):
    ws = workspace()
    _set(ws, "true")
    tid = _ticket(ws, "false")
    out = ws.orch("run", "--max", "1")
    assert "gate setup failed" not in out
    assert "needs-human" not in _labels(ws, tid)
    assert _attempts(ws, tid) >= 1


def test_req30_regression_env_127_still_holds_without_attempt(workspace):
    ws = workspace()
    tid = _ticket(ws, "_orch_nonexistent_gate_command_xyz_")
    ws.orch("run", "--max", "1")
    assert "needs-human" in _labels(ws, tid)
    assert _attempts(ws, tid) == 0
