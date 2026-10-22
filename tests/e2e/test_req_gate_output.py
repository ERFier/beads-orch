"""REQ-96 (a)-(e) and REQ-95 (a)-(g): the timeout tail and the failing-test ids from gate output.

REQ-95 (a)-(e) are unit cases that tests/test_gate.py already proves (`gate_test_ids` and the
failure finding); they are referenced below, with two finding-level additions here. (f) and (g)
and all of REQ-96 live here. Unit cases run `gitops.run_gate` on a temporary git repo with
`subprocess` spies; flow cases run the real `orch` against the fakes.
"""

from __future__ import annotations

import json

from tests.integration.test_req_gate_output import (
    BIG,
    END,
    END_OUT,
    FORGED,
    HEAD,
    POSIX,
    START,
    START_OUT,
    _failure_text,
    _set_keys,
    _state,
    _ticket,
)


@POSIX
def test_req96_a_flow_merge_finding_has_tail_not_head(workspace):
    # The attempt's history keeps only 1500 characters (d); the merge send-back finding is whole.
    ws = workspace()
    cmd = f"{START}; {BIG}; {END}; sleep 30"
    _set_keys(ws, f"test_command = '''{cmd}'''")
    tid = _ticket(ws, "true")
    ws.orch("run", "--once")
    _set_keys(ws, "", timeout=10)
    ws.approve_and_run(tid)
    f = _state(ws, tid)["findings"]
    assert HEAD in f and cmd in f and "after 10 s" in f
    assert END_OUT in f and START_OUT not in f
    assert len(f.split("last output:\n", 1)[1]) <= 2500


@POSIX
def test_req96_d_history_entry_is_at_most_1500_characters(workspace):
    ws = workspace()
    _set_keys(ws, 'test_command = "true"', timeout=10)
    tid = _ticket(ws, f"{START}; {BIG}; {END}; sleep 30")
    ws.orch("run", "--max", "1")  # one attempt: a second one would wait for another timeout
    entries = [h for h in _state(ws, tid)["history"] if h.startswith("Attempt with")]
    assert entries
    for e in entries:
        body = e.split(": ", 1)[1]
        assert len(body) <= 1500
        assert END_OUT in body


@POSIX
def test_req96_e_merge_timeout_is_a_send_back_finding(workspace):
    ws = workspace()
    _set_keys(ws, 'test_command = "sleep 30"')
    tid = _ticket(ws, "true")
    ws.orch("run", "--once")
    assert "ready-to-merge" in ws.issues("csaf-toolkit")[tid]["labels"]
    _set_keys(ws, "", timeout=10)
    ws.approve_and_run(tid)
    st = _state(ws, tid)
    assert _failure_text(st).startswith("After merging develop: " + HEAD)
    assert ws.issues("csaf-toolkit")[tid]["status"] != "closed"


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
