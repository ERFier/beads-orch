"""REQ-96 (a)-(e) and REQ-95 (a)-(g): the timeout tail and the failing-test ids from gate output.

REQ-95 (a)-(e) are unit cases that tests/test_gate.py already proves (`gate_test_ids` and the
failure finding); they are referenced below, with two finding-level additions here. (f) and (g)
and all of REQ-96 live here. Unit cases run `gates.run_gate` on a temporary git repo with
`subprocess` spies; flow cases run the real `orch` against the fakes.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.app import gate as gates
from beads_orch.platform import schedule, util
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("gate")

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
    monkeypatch.setattr(C, "general", {"timeout_s": 10}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    return C.repos["db"]


def _issue(cmd):
    return {"id": "t-1", "metadata": {"test": cmd}}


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
        "--metadata",
        json.dumps({"test": test_line}),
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
    C.general["timeout_s"] = 3
    cmd = f"{START}; {BIG}; {END}; sleep 60"
    start = time.monotonic()
    ok, why, kind = gates.run_gate("db", _issue(cmd), str(repo))
    assert time.monotonic() - start < 40
    assert (ok, kind) == (False, "code")
    assert why.startswith(HEAD) and cmd in why and "after 3 s" in why
    assert END_OUT in why and START_OUT not in why
    assert len(why.split("last output:\n", 1)[1]) <= 2500


@POSIX
def test_req96_b_silent_gate_reason_ends_with_last_output(repo, cfg):
    C.general["timeout_s"] = 1  # nothing must finish first, only the timeout is under test
    ok, why, kind = gates.run_gate("db", _issue("sleep 30"), str(repo))
    assert (ok, kind) == (False, "code")
    assert why.startswith(HEAD) and why.endswith("last output:\n")


@POSIX
def test_req96_c_one_gate_start_and_grandchild_gone(repo, cfg, monkeypatch, tmp_path):
    cfg["gate_rerun"] = "true"  # a timeout must not use it
    C.general["timeout_s"] = 3
    pidfile = tmp_path / "pid"
    calls = _spy(monkeypatch)
    cmd = f"sleep 60 & echo $! > {pidfile}; wait"
    ok, why, kind = gates.run_gate("db", _issue(cmd), str(repo))
    assert not ok and why.startswith(HEAD)
    assert len(_gate_starts(calls)) == 1
    pid = int(pidfile.read_text().strip())
    for _ in range(50):
        if not _alive(pid):
            break
        time.sleep(0.1)
    assert not _alive(pid), "the gate's sleep grandchild survived the timeout"


# ------------------------------------------------------------------ REQ-95
# (a)-(e): tests/test_gate.py (gate_test_ids unit cases, test ids around line 690-725) cover the
# extraction, the dropped ids, the cap of 10, non-pytest output and the linear-time inputs.
# Finding-level checks for (a) and (d) are added here.


@POSIX
def test_req95_a_finding_names_ids_before_tail(repo, cfg):
    cmd = "printf 'FAILED tests/test_a.py::test_x - E\\nERROR tests/test_b.py::test_y\\n'; exit 1"
    ok, why, _ = gates.run_gate("db", _issue(cmd), str(repo))
    assert not ok
    ids = "Failing tests: tests/test_a.py::test_x, tests/test_b.py::test_y."
    assert ids in why and f"Reproduce with: {cmd}." in why
    assert why.index(ids) < why.index("Reproduce with") < why.index("\nFAILED tests/test_a")


@POSIX
def test_req95_d_finding_without_ids_has_no_failing_tests_sentence(repo, cfg):
    ok, why, _ = gates.run_gate("db", _issue("echo boom; exit 1"), str(repo))
    assert not ok and "Failing tests:" not in why
    assert "Reproduce with: echo boom; exit 1." in why and why.endswith("boom\n")


FORGED = "printf 'FAILED tests/t.py::test_a\\nFAILED $(touch pwned)\\nFAILED --help\\n'; exit 1"


@POSIX
def test_req95_f_ids_never_reach_a_subprocess_argv(repo, cfg, monkeypatch, tmp_path):
    cfg["gate_rerun"] = "printf 'FAILED tests/t.py::test_a\\n'; exit 1"
    calls = _spy(monkeypatch)
    ok, why, _ = gates.run_gate("db", _issue(FORGED), str(repo))
    assert not ok and "Failing tests: tests/t.py::test_a." in why
    assert "$(touch pwned)" not in why.split("Failing tests:")[1].split("Reproduce")[0]
    assert not (repo / "pwned").exists() and not (tmp_path / "pwned").exists()
    assert len(_gate_starts(calls)) == 2  # gate and rerun
    for argv in calls:
        for arg in argv:
            assert not arg.startswith("tests/t.py::test_a"), argv
            assert arg != "--help", argv


# ------------------------------------------------------------------ attempt check (ADR-0040)


@POSIX
def test_req236_check_runs_before_a_test_line_after_setup(repo, cfg, tmp_path, monkeypatch):
    # Check before a TEST line; setup applies to the check
    cfg["gate_setup"] = "export GATE_MARK=1"
    cfg["attempt_check_command"] = 'test "$GATE_MARK" = 1'
    seen = []
    monkeypatch.setattr(gates, "journal_gate", lambda **f: seen.append(f))
    ok, _, _ = gates.run_gate("db", _issue("true"), str(repo))
    assert ok
    assert seen[0]["command"] == 'test "$GATE_MARK" = 1 && true'


@POSIX
def test_req237_lint_failure_is_named(repo, cfg):
    check = "printf 'Would reformat: src/a.py\\n'; false"
    cfg["attempt_check_command"] = check
    ok, why, kind = gates.run_gate("db", _issue("true"), str(repo))
    assert not ok and kind == "code"
    assert why.startswith("Attempt check failed (")
    assert "Would reformat: src/a.py" in why
    assert "Acceptance gate failed (" not in why


@POSIX
def test_req237_missing_checker_is_an_environment_failure(repo, cfg):
    cfg["attempt_check_command"] = "orch-no-such-checker"
    ok, _, kind = gates.run_gate("db", _issue("true"), str(repo))
    assert (ok, kind) == (False, "env")


_CHECK_SCRIPT = (
    '[ -z "${ORCH_GATE_PHASES:-}" ] || printf \'begin check\\n\' >> "$ORCH_GATE_PHASES"\n'
    "{ true\n} && s=0 || s=$?\n"
    '[ -z "${ORCH_GATE_PHASES:-}" ] || printf \'end check %s\\n\' "$s" >> "$ORCH_GATE_PHASES"\n'
    '[ "$s" = 0 ] || { printf check > "$ORCH_GATE_STATUS"; exit "$s"; }\n'
    "true"
)
_CHECK_TAIL = '} || { s=$?; printf check > "$ORCH_GATE_STATUS"; exit "$s"; }'


def _gate_with_check(repo, cfg, check, command):
    cfg["attempt_check_command"] = check
    return gates.run_gate("db", _issue(command), str(repo))


@POSIX
def test_req26_g_failed_check_runs_no_command(repo, cfg, tmp_path):
    # also REQ-236's failing-check scenario: the attempt command never runs
    marker = tmp_path / "marker"
    ok, why, kind = _gate_with_check(repo, cfg, "false", f"touch {marker}")
    assert (ok, kind) == (False, "code") and why.startswith("Attempt check failed (")
    assert not marker.exists()


@POSIX
@pytest.mark.parametrize("command", ["|| true", "&& true", "}"])
def test_req26_h_command_cannot_attach_to_the_check(repo, cfg, command):
    ok, _, _ = _gate_with_check(repo, cfg, "true", command)
    assert not ok


@POSIX
def test_req26_check_with_trailing_backslash_fails_closed(repo, cfg, tmp_path):
    marker = tmp_path / "marker"
    ok, _, _ = _gate_with_check(repo, cfg, "true \\", f"touch {marker}")
    assert not ok
    assert not marker.exists()


@POSIX
def test_req26_i_failed_setup_runs_no_check(tmp_path):
    marker = tmp_path / "m2"
    status = tmp_path / "status"
    script = gate_adapter.gate_script("false", f"touch {tmp_path / 'cmd'}", f"touch {marker}")
    r = subprocess.run(
        ["bash", "-c", script],
        env={**os.environ, "ORCH_GATE_STATUS": str(status)},
        capture_output=True,
    )
    assert r.returncode != 0
    assert status.read_text().strip() == "setup"
    assert not marker.exists()


@POSIX
def test_req27_f_check_status_file_is_in_the_temp_dir_and_removed(repo, cfg, tmp_path):
    rec = tmp_path / "rec"
    check = f'test -n "$ORCH_GATE_STATUS" && printf %s "$ORCH_GATE_STATUS" > {rec}'
    ok, _, _ = _gate_with_check(repo, cfg, check, "true")
    assert ok
    path = rec.read_text()
    # ADR-0042: in the run's own temp dir under temp_root, removed with it.
    run_dir = os.path.dirname(path)
    assert os.path.dirname(run_dir) == str(gate_adapter.run_root())
    assert os.path.basename(run_dir).startswith("gate-")
    assert not os.path.exists(run_dir)
    assert not path.startswith(str(repo))


@POSIX
def test_req236_b_ticket_text_and_result_file_never_choose_the_check(
    repo, cfg, tmp_path, monkeypatch
):
    pwned = tmp_path / "pwned"
    cfg["attempt_check_command"] = "true"
    issue = {
        "id": "t-1",
        "description": f'attempt_check_command = "touch {pwned}"',
        "metadata": {"test": "true"},
    }
    (repo / ".orch-result.json").write_text(
        json.dumps({"status": "done", "check": f"touch {pwned}"})
    )
    seen = []
    real = util.sh
    monkeypatch.setattr(util, "sh", lambda argv, **kw: (seen.append(argv), real(argv, **kw))[1])
    ok, _, _ = gates.run_gate("db", issue, str(repo))
    assert ok and not pwned.exists()
    assert [a[2] for a in seen if a[0] == "bash"] == [_CHECK_SCRIPT]


@POSIX
def test_req237_e_test_line_writing_check_passes_on_exit_0(repo, cfg):
    cfg["attempt_check_command"] = "true"
    ok, _, kind = gates.run_gate("db", _issue('printf check > "$ORCH_GATE_STATUS"'), str(repo))
    assert (ok, kind) == (True, "code")


# ------------------------------------------------------------------ REQ-260, REQ-261


def _gate_text(repo, cmd, act, monkeypatch):
    """Output of a failing gate `cmd` run through `run_gate` under the active profile `act`."""
    monkeypatch.setattr(schedule, "current", lambda: act)
    return gates.run_gate("db", _issue(f"{cmd}; exit 1"), str(repo))[1]


def test_req260_gate_reads_worker_count(repo, cfg, monkeypatch):
    cmd = 'echo "w=${ORCH_GATE_WORKERS:-auto}"'
    assert "w=2" in _gate_text(repo, cmd, schedule.Active(gate_workers=2), monkeypatch)
    assert "w=auto" in _gate_text(repo, cmd, schedule.Active(), monkeypatch)


NICE_CMD = f'{sys.executable} -c "import os; print(os.getpriority(os.PRIO_PROCESS, 0))"'


@POSIX
def test_req261_gate_and_child_niceness(repo, cfg, monkeypatch):
    base = os.getpriority(os.PRIO_PROCESS, 0)
    out = _gate_text(repo, NICE_CMD, schedule.Active(nice=10), monkeypatch)
    assert out.strip().splitlines()[-1] == str(max(base, 10))


@POSIX
def test_req261_next_gate_after_switch(repo, cfg, monkeypatch):
    base = os.getpriority(os.PRIO_PROCESS, 0)
    first = _gate_text(repo, NICE_CMD, schedule.Active(), monkeypatch)
    assert first.strip().splitlines()[-1] == str(base)
    second = _gate_text(repo, NICE_CMD, schedule.Active(nice=10), monkeypatch)
    assert second.strip().splitlines()[-1] == str(max(base, 10))


def _sh_spy(monkeypatch):
    """Record the kwargs and argv of every gate-shell `util.sh` call."""
    seen = []
    real = util.sh

    def spy(cmd, **kw):
        if os.path.basename(cmd[0]) == "bash":
            seen.append((list(cmd), kw))
        return real(cmd, **kw)

    monkeypatch.setattr(util, "sh", spy)
    return seen


@POSIX
def test_req261_orch_keeps_its_priority(repo, cfg, monkeypatch):
    before = os.getpriority(os.PRIO_PROCESS, 0)
    out = _gate_text(repo, NICE_CMD, schedule.Active(nice=10), monkeypatch)
    assert out.strip().splitlines()[-1] == str(max(before, 10))
    assert os.getpriority(os.PRIO_PROCESS, 0) == before


@POSIX
def test_req260_probe_gate_gets_no_profile(repo, cfg, monkeypatch):
    seen = _sh_spy(monkeypatch)
    monkeypatch.setattr(schedule, "current", lambda: schedule.Active(gate_workers=2, nice=10))
    cmd = f'echo "w=${{ORCH_GATE_WORKERS:-unset}}"; {NICE_CMD}'
    rc, _setup_failed = gate_adapter.probe_gate("db", str(repo), cmd, 10)
    assert rc == 0
    [(_, kw)] = seen
    assert "ORCH_GATE_WORKERS" not in (kw["extra_env"] or {})
    assert kw["nice"] is None


def test_req260_worker_count_is_a_plain_integer(repo, cfg, monkeypatch):
    seen = _sh_spy(monkeypatch)
    _gate_text(repo, "true", schedule.Active(gate_workers=2), monkeypatch)
    [(argv, kw)] = seen
    assert kw["extra_env"]["ORCH_GATE_WORKERS"] == "2"
    assert type(kw["extra_env"]["ORCH_GATE_WORKERS"]) is str
    assert not any("ORCH_GATE_WORKERS" in a for a in argv)


@pytest.mark.req("REQ-540")
@pytest.mark.skipif(not os.path.isdir("/proc/self"), reason="needs /proc")
def test_req540_normal_gate_records_idle_max(repo, cfg, monkeypatch, tmp_path):
    from beads_orch.platform import journal

    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "tmp_root", None, raising=False)
    ok, _, kind = gates.run_gate("db", {"id": "t-1", "metadata": {"test": "sleep 2.5"}}, str(repo))
    assert (ok, kind) == (True, "code")
    gate = [e for e in journal.read() if e.get("type") == "gate"]
    assert len(gate) == 1 and gate[0]["outcome"] == "passed"
    idle = gate[0]["idle_max_s"]
    assert isinstance(idle, int) and not isinstance(idle, bool) and idle >= 0
    assert "hang" not in gate[0]
