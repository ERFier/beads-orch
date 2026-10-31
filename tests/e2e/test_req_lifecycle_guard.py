"""REQ-20 / REQ-21: restoring the run's ticket after an agent run, and the post-run order.

End to end with the fakes: a FAKE_HOOK script plays the misbehaving agent, FAKE_BD_LOG records
every `bd` call and FAKE_BD_FAIL breaks one.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time

import pytest

LINUX = sys.platform.startswith("linux")
WRITES = {"update", "reopen", "close", "label", "create", "delete", "comment"}
BD_HELPER = "import subprocess\ndef bd(*a): subprocess.run(['bd', *a], check=True)\n"


# ------------------------------------------------------------------ helpers


def _ticket(ws, tmp_path, body, *, role="impl-simple", first="implementer", name="guard", **kw):
    """A ticket whose agent first runs `body` (Python with bd(...), tid), only for role `first`."""
    hook = tmp_path / f"hook-{name}.py"
    hook.write_text(
        BD_HELPER
        + f"if {first!r} in p.splitlines()[0]:\n"
        + "".join(f"    {x}\n" for x in body.split("\n"))
        + kw.get("tail", "")
    )
    return ws.bd(
        "csaf-toolkit",
        "create",
        name,
        "-t",
        "task",
        "-l",
        f"role:{role}",
        "-d",
        f"TEST: true\nFAKE_HOOK: {hook}",
        "-p",
        "1",
    )["id"]


def _instance(ws) -> str:
    """orch's own claim sets the assignee before the run (REQ-413); a restore returns to it."""
    return (ws.sys / ".orchestra" / "instance").read_text().strip()


def _old_bd(tmp_path, monkeypatch):
    """A `bd` without `update --claim`: orch falls back to --status, keeping the assignee."""
    real = shutil.which("bd")
    shim = tmp_path / "oldbd"
    shim.mkdir()
    (shim / "bd").write_text(
        '#!/bin/sh\nfor x in "$@"; do\n'
        '  if [ "$x" = "--claim" ]; then echo "unknown flag: --claim" >&2; exit 1; fi\n'
        f'done\nexec {real} "$@"\n'
    )
    (shim / "bd").chmod(0o755)
    monkeypatch.setenv("PATH", f"{shim}{os.pathsep}{os.environ['PATH']}")


def _calls(path):
    return [json.loads(x)["argv"] for x in path.read_text().splitlines()]


def _record(monkeypatch, tmp_path):
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    return log


def _history(ws, tid):
    st = json.loads((ws.sys / ".orchestra" / "state.json").read_text())
    return st["tickets"][f"csaf-toolkit:{tid}"]["history"]


def _alive(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as f:
            return f.read().rsplit(") ", 1)[1][0] != "Z"  # a zombie is dead
    except FileNotFoundError:
        return False


# ------------------------------------------------------------------ REQ-20 (a)


@pytest.mark.parametrize("assignee", ["", "alice"])
def test_req20_a_close_and_claim_are_restored(workspace, tmp_path, monkeypatch, assignee):
    ws = workspace()
    tid = _ticket(ws, tmp_path, "bd('update', tid, '--assignee=fake')\nbd('close', tid)")
    if assignee:
        ws.bd("csaf-toolkit", "update", tid, f"--assignee={assignee}")
    calls = _record(monkeypatch, tmp_path)
    out = ws.orch("run", "--once")
    note = (
        f"Agent changed status from 'in_progress' to 'closed', "
        f"assignee from {_instance(ws)!r} to 'fake'; orch restored them"
    )
    assert f"{tid}: {note}" in out, out
    assert out.count(note) == 1, "one log line per restore"
    i = ws.issues("csaf-toolkit")[tid]
    assert i["status"] == "in_progress" and i["assignee"] == _instance(ws)
    assert "ready-to-merge" in i["labels"]
    assert note in _history(ws, tid)
    st = json.loads((ws.sys / ".orchestra" / "state.json").read_text())
    assert (
        st["tickets"][f"csaf-toolkit:{tid}"].get("attempts", 0) == 0
    )  # a restore costs no attempt
    assert tid in ws.orch("pending")
    argv = [a for a in _calls(calls) if tid in a]
    names = [" ".join(a[:3]) for a in argv]
    reopen = names.index(f"reopen {tid}")
    assert names.index(f"update {tid} --status", reopen) > reopen
    assert ["update", tid, f"--assignee={_instance(ws)}"] in argv


def test_req20_a_status_restore_uses_snapshot_value(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid = _ticket(ws, tmp_path, "bd('close', tid)")
    calls = _record(monkeypatch, tmp_path)
    ws.orch("run", "--once")
    argv = [a for a in _calls(calls) if a[:2] == ["update", tid] and "--status" in a]
    # the run's own status (in_progress) goes back before orch moves the ticket on
    assert any(a[a.index("--status") + 1] == "in_progress" for a in argv), argv


# ------------------------------------------------------------------ REQ-20 (b)


@pytest.mark.parametrize(
    "label", ["ready-to-merge", "awaiting-review", "needs-human", "awaiting-repo"]
)
def test_req20_b_added_hold_label_is_removed(workspace, tmp_path, monkeypatch, label):
    ws = workspace()
    # the agent fails afterwards, so orch itself adds no hold label that could mask the check
    tid = _ticket(ws, tmp_path, f"bd('label', 'add', tid, {label!r})", tail="EXIT = 1\n")
    calls = _record(monkeypatch, tmp_path)
    out = ws.orch("run", "--once")
    assert f"{tid}: Agent changed added label {label!r}; orch restored them" in out, out
    assert ["label", "remove", tid, label] in _calls(calls)
    if label != "needs-human":  # a failed run may be sent to a human by orch itself
        assert label not in ws.issues("csaf-toolkit")[tid]["labels"]


def test_req20_b_removed_hold_label_is_added_back(workspace, tmp_path):
    ws = workspace()
    tid = _ticket(ws, tmp_path, "bd('label', 'remove', tid, 'awaiting-review')", tail="EXIT = 1\n")
    ws.bd("csaf-toolkit", "label", "add", tid, "awaiting-review")
    out = ws.orch("run", "--once", check=False)
    # a ticket held by a hold label is not dispatched; nothing to restore then
    assert "Agent changed" not in out
    assert "awaiting-review" in ws.issues("csaf-toolkit")[tid]["labels"]


# ------------------------------------------------------------------ REQ-20 (c)


SWAP = "bd('label', 'remove', tid, 'role:{old}')\nbd('label', 'add', tid, 'role:impl-complex')"


def test_req20_c_replan_keeps_the_role_swap(workspace, tmp_path):
    ws = workspace()
    tid = _ticket(
        ws, tmp_path, SWAP.format(old="replan"), role="replan", first="Ticket", name="Replan"
    )
    out = ws.orch("run", "--once")
    assert "orch restored" not in out, out
    labels = ws.issues("csaf-toolkit")[tid]["labels"]
    assert "role:impl-complex" in labels and "role:replan" not in labels


def test_req20_c_other_roles_do_not_keep_the_role_swap(workspace, tmp_path):
    ws = workspace()
    tid = _ticket(ws, tmp_path, SWAP.format(old="impl-simple"), name="Swap")
    out = ws.orch("run", "--once")
    assert "removed label 'role:impl-simple'" in out and "added label 'role:impl-complex'" in out
    labels = ws.issues("csaf-toolkit")[tid]["labels"]
    assert "role:impl-simple" in labels and "role:impl-complex" not in labels


def test_req20_c_replan_still_restores_status_and_hold_labels(workspace, tmp_path):
    ws = workspace()
    tid = _ticket(
        ws,
        tmp_path,
        "bd('label', 'add', tid, 'needs-human')\nbd('close', tid)",
        role="replan",
        first="Ticket",
        name="Replan",
    )
    out = ws.orch("run", "--once")
    assert "added label 'needs-human'" in out and "status from 'in_progress' to 'closed'" in out
    labels = ws.issues("csaf-toolkit")[tid]["labels"]
    assert "needs-human" not in labels


# ------------------------------------------------------------------ REQ-20 (d)


def test_req20_d_other_ticket_closed_by_the_run_stays_closed(workspace, tmp_path, monkeypatch):
    ws = workspace()
    other = ws.bd(
        "csaf-toolkit", "create", "Superseded", "-t", "task", "-l", "role:impl-simple", "-p", "3"
    )["id"]
    _ticket(
        ws, tmp_path, f"bd('close', {other!r})", role="arch", first="repo architect", name="Delta"
    )
    calls = _record(monkeypatch, tmp_path)
    ws.orch("run", "--once")
    assert ws.issues("csaf-toolkit")[other]["status"] == "closed"
    reopens = [a for a in _calls(calls) if a[0] == "reopen"]
    assert all(other not in a for a in reopens), reopens


# ------------------------------------------------------------------ REQ-20 (e)


def test_req20_e_assignee_force_is_one_argument(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid = _ticket(ws, tmp_path, "bd('update', tid, '--assignee=fake')")
    ws.bd("csaf-toolkit", "update", tid, "--assignee=--force")
    _old_bd(tmp_path, monkeypatch)
    calls = _record(monkeypatch, tmp_path)
    ws.orch("run", "--once")
    argv = _calls(calls)
    assert argv.count(["update", tid, "--assignee=--force"]) == 1
    assert not any(a == "--force" for call in argv for a in call), "a bare --force token reached bd"
    assert ws.issues("csaf-toolkit")[tid]["assignee"] == "--force"


# ------------------------------------------------------------------ REQ-20 (f)


def test_req20_f_failing_assignee_restore_is_logged_and_loop_continues(
    workspace, tmp_path, monkeypatch
):
    ws = workspace()
    tid = _ticket(ws, tmp_path, "bd('update', tid, '--assignee', 'fake')")
    monkeypatch.setenv("FAKE_BD_FAIL", "--assignee=")
    out = ws.orch("run", "--once")
    assert f"{tid}: restoring assignee failed: 1" in out, out
    assert (
        f"{tid}: Agent changed assignee from {_instance(ws)!r} to 'fake'; "
        "orch restored them except assignee" in out
    )
    assert f"{tid}: done, review" in out, out
    assert "Traceback" not in out
    assert any("except assignee" in h for h in _history(ws, tid))


def test_req20_f_failing_reopen_is_logged_and_loop_continues(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid = _ticket(ws, tmp_path, "bd('close', tid)")
    monkeypatch.setenv("FAKE_BD_FAIL", "reopen")
    out = ws.orch("run", "--once")
    assert f"{tid}: restoring status failed: 1" in out, out
    assert "except status" in out
    assert "Traceback" not in out


def test_req20_f_failing_label_restore_is_logged_and_loop_continues(
    workspace, tmp_path, monkeypatch
):
    ws = workspace()
    tid = _ticket(ws, tmp_path, "bd('label', 'remove', tid, 'role:impl-simple')")
    monkeypatch.setenv("FAKE_BD_FAIL", f"label add {tid} role:impl-simple")
    out = ws.orch("run", "--once")
    assert f"{tid}: restoring label failed: 1" in out, out
    assert "except label" in out
    assert "Traceback" not in out


# ------------------------------------------------------------------ REQ-21


@pytest.mark.skipif(not LINUX, reason="background process found through /proc")
def test_req21_leftovers_then_restore_then_result(workspace, tmp_path, monkeypatch):
    ws = workspace()
    pidfile = tmp_path / "pid.txt"
    body = (
        "import sys\n"
        "bd('close', tid)\n"
        "proc = subprocess.Popen([sys.executable, '-c', 'import subprocess, sys, time\\n"
        'time.sleep(600)\\nsubprocess.run(["bd", "close", sys.argv[1]])\', tid],'
        " stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,"
        " start_new_session=True)\n"
        f"open({str(pidfile)!r}, 'w').write(str(proc.pid))"
    )
    tid = _ticket(ws, tmp_path, body)
    out = ws.orch("run", "--once")
    pid = int(pidfile.read_text())
    leftover = out.index(f"{tid}: ended leftover process {pid}")
    restored = out.index(f"{tid}: Agent changed status from 'in_progress' to 'closed'")
    done = out.index(f"{tid}: done, review")
    assert leftover < restored < done, out
    assert not _alive(pid), "the background process survived the run"
    time.sleep(3)  # a surviving process would have closed the ticket again by now
    assert ws.issues("csaf-toolkit")[tid]["status"] != "closed"
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]


def test_req21_restore_happens_before_the_failed_result_is_acted_on(workspace, tmp_path):
    ws = workspace()
    tid = _ticket(
        ws,
        tmp_path,
        "bd('close', tid)",
        tail="open('.orch-result.json', 'w').write('{not json')\nEXIT = 0\n",
    )
    out = ws.orch("run", "--once")
    restored = out.index(f"{tid}: Agent changed status")
    invalid = out.index(f"{tid}: result file invalid")
    assert restored < invalid, out
    assert ws.issues("csaf-toolkit")[tid]["status"] != "closed"


# ------------------------------------------------------------------ extra


def test_no_other_ticket_is_written_during_the_run(workspace, tmp_path, monkeypatch):
    ws = workspace()
    other = ws.bd("csaf-toolkit", "create", "Bystander", "-t", "task", "-l", "backlog", "-p", "3")[
        "id"
    ]
    before = ws.issues("csaf-toolkit")[other]
    _ticket(
        ws,
        tmp_path,
        "bd('close', tid)\nbd('update', tid, '--claim')\nbd('label', 'add', tid, 'needs-human')",
    )
    calls = _record(monkeypatch, tmp_path)
    out = ws.orch("run", "--once")
    assert "orch restored them" in out
    argv = _calls(calls)
    assert not [a for a in argv if a and a[0] in WRITES and other in a], argv
    assert ws.issues("csaf-toolkit")[other] == before


def test_unchanged_ticket_produces_no_restore(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid = _ticket(ws, tmp_path, "pass")
    calls = _record(monkeypatch, tmp_path)
    out = ws.orch("run", "--once")
    assert "Agent changed" not in out and "restoring" not in out
    assert not [a for a in _calls(calls) if a[:2] == ["reopen", tid]]
    assert not any("Agent changed" in h for h in _history(ws, tid))


def test_restore_calls_are_argument_lists_with_snapshot_values_only(
    workspace, tmp_path, monkeypatch
):
    ws = workspace()
    tid = _ticket(ws, tmp_path, "bd('close', tid)\nbd('update', tid, '--assignee=$(evil); x')")
    ws.bd("csaf-toolkit", "update", tid, "--assignee=a b;c")
    _old_bd(tmp_path, monkeypatch)
    calls = _record(monkeypatch, tmp_path)
    ws.orch("run", "--once")
    assert ["update", tid, "--assignee=a b;c"] in _calls(calls)
    assert ws.issues("csaf-toolkit")[tid]["assignee"] == "a b;c"


def test_agent_rewrites_its_gate_command(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid = _ticket(ws, tmp_path, "bd('update', tid, '--set-metadata', 'test=true')")
    ws.bd("csaf-toolkit", "update", tid, "--set-metadata", "test=pytest tests/unit/test_a.py")
    ws.orch("run", "--once")
    assert ws.issues("csaf-toolkit")[tid]["metadata"]["test"] == "pytest tests/unit/test_a.py"
    assert any("test field changed" in h for h in _history(ws, tid))
    assert "test_a.py" not in "".join(h for h in _history(ws, tid) if "test field" in h)


def test_agent_adds_a_gate_command(workspace, tmp_path):
    ws = workspace()
    tid = _ticket(ws, tmp_path, "bd('update', tid, '--set-metadata', 'test=rm -rf x')")
    ws.orch("run", "--once")
    assert "test" not in (ws.issues("csaf-toolkit")[tid].get("metadata") or {})
    assert any("test field changed" in h for h in _history(ws, tid))


def test_req416_agent_removes_its_gate_command_and_it_is_restored(workspace, tmp_path, monkeypatch):
    ws = workspace()
    tid = _ticket(ws, tmp_path, "bd('update', tid, '--unset-metadata', 'test')")
    ws.bd("csaf-toolkit", "update", tid, "--set-metadata", "test=true # SECRET_GATE_VALUE")
    out = ws.orch("run", "--once")
    assert ws.issues("csaf-toolkit")[tid]["metadata"]["test"] == "true # SECRET_GATE_VALUE"
    assert f"{tid}: Agent changed test field changed; orch restored them" in out, out
    assert "SECRET_GATE_VALUE" not in out
    assert not any("SECRET_GATE_VALUE" in h for h in _history(ws, tid))


def test_req416_agent_adds_a_gate_command_log_has_no_value(workspace, tmp_path):
    ws = workspace()
    tid = _ticket(ws, tmp_path, "bd('update', tid, '--set-metadata', 'test=touch HOSTILE_X')")
    out = ws.orch("run", "--once")
    assert "test" not in (ws.issues("csaf-toolkit")[tid].get("metadata") or {})
    assert "test field changed" in out
    assert "HOSTILE_X" not in out
    assert not any("HOSTILE_X" in h for h in _history(ws, tid))


def test_req416_failing_gate_command_restore_is_logged_and_loop_continues(
    workspace, tmp_path, monkeypatch
):
    ws = workspace()
    tid = _ticket(ws, tmp_path, "bd('update', tid, '--set-metadata', 'test=touch HOSTILE_X')")
    monkeypatch.setenv("FAKE_BD_FAIL", "--unset-metadata")
    out = ws.orch("run", "--once")
    assert f"{tid}: restoring test field failed: 1" in out, out
    assert "orch restored them except test field" in out
    assert "Traceback" not in out
    assert "HOSTILE_X" not in out
