"""REQ-53: `$GATE_RESULT` is built from orch state only (ADR-0013 Decision 5)."""

from __future__ import annotations

import json

import pytest

from beads_orch.app.agents import render
from beads_orch.app.gate import gate_result
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("gate")

NO_GATE = "No acceptance gate ran for this ticket (role without tests or repo without a gate)."
COMMIT = "abc1234" + "0" * 33


def _load(ws):
    C.__init__()
    C.load(ws.sys / "orch.toml")


def _prompts(ws, text):
    (ws.sys / "p").mkdir(exist_ok=True)
    (ws.sys / "p" / "reviewer.md").write_text(text, encoding="utf-8")
    toml = ws.sys / "orch.toml"
    if "prompts_dir" in toml.read_text(encoding="utf-8"):
        return
    toml.write_text(
        toml.read_text(encoding="utf-8").replace(
            'system_repo = "sys"', 'system_repo = "sys"\nprompts_dir = "p"', 1
        ),
        encoding="utf-8",
    )


def _last(command="pytest tests/test_a.py", rerun=False, passed=True, commit=COMMIT):
    return {"last_gate": {"command": command, "commit": commit, "passed": passed, "rerun": rerun}}


def _review_prompt(ws, st):
    _prompts(ws, "Review of $TICKET\nGate: $GATE_RESULT\nOrch: $ORCH\n")
    _load(ws)
    return render(
        {"prompt": "reviewer.md"}, "csaf-toolkit", TICKET="x-1", GATE_RESULT=gate_result(st)
    )


def test_req53_a_passed_gate_names_command_commit_and_passed(workspace):
    ws = workspace()
    out = _review_prompt(ws, _last())
    assert "`pytest tests/test_a.py`" in out
    assert "abc1234" in out and COMMIT[:8] not in out
    assert "passed" in out
    assert "rerun" not in out


def test_req53_b_rerun_pass_uses_the_rerun_wording(workspace):
    ws = workspace()
    out = _review_prompt(ws, _last(rerun=True))
    assert "passed on rerun after a failure on abc1234" in out
    assert "flaky-tests ticket" in out
    assert out != _review_prompt(ws, _last())


def test_req53_c_role_without_tests_gets_the_no_gate_wording(workspace):
    ws = workspace(
        extra_roles='\n[roles.no-gate-impl]\nlevel = "repo"\nkind = "work"\ntool = "fake"\n'
        'prompt = "worker.md"\nrun_tests = false\nreview_role = "review"\n'
    )
    _prompts(ws, "You are the **code reviewer** for $TICKET.\nGate: $GATE_RESULT\n")
    captured = ws.sys / "captured.txt"
    hook = ws.sys / "hook.py"
    hook.write_text(
        "if '**code reviewer**' in p.splitlines()[0]:\n"
        f"    open({str(captured)!r}, 'w', encoding='utf-8').write(p)\n",
        encoding="utf-8",
    )
    ws.bd(
        "csaf-toolkit",
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:no-gate-impl",
        "--metadata",
        json.dumps({"test": "true"}),
        "-d",
        f"FAKE_HOOK: {hook}",
        "-p",
        "0",
    )
    ws.orch("run", "--max", "2")
    text = captured.read_text(encoding="utf-8")
    assert f"Gate: {NO_GATE}" in text
    assert "$GATE_RESULT" not in text


def test_req53_d_malformed_last_gate_gets_the_no_gate_wording(workspace):
    ws = workspace()
    ok = _last()["last_gate"]
    bad = [
        {},
        {"last_gate": "x"},
        {"last_gate": None},
        {"last_gate": ["command"]},
        {"last_gate": {k: v for k, v in ok.items() if k != "rerun"}},
        {"last_gate": {k: v for k, v in ok.items() if k != "command"}},
        _last(command=""),
        _last(command=5),
        _last(commit=""),
        _last(commit=None),
        _last(passed=False),
        _last(passed="yes"),
        _last(rerun="yes"),
        _last(rerun=None),
    ]
    for st in bad:
        assert gate_result(st) == NO_GATE, st
        assert f"Gate: {NO_GATE}" in _review_prompt(ws, st)


def test_req53_e_dollar_names_in_the_test_line_stay_literal(workspace):
    ws = workspace()
    for rerun in (False, True):
        out = _review_prompt(ws, _last(command="pytest $TICKET $ORCH", rerun=rerun))
        gate_line = next(ln for ln in out.splitlines() if ln.startswith("Gate: "))
        assert "`pytest $TICKET $ORCH`" in gate_line
        assert "x-1" not in gate_line and "orch-agent" not in gate_line
        assert out.splitlines()[0] == "Review of x-1"
        assert out.splitlines()[2] == f"Orch: {C.orch_cmd}"


def test_req53_f_prompt_without_placeholder_is_unchanged(workspace):
    ws = workspace()
    _prompts(ws, "Review of $TICKET with $ORCH\nNo gate placeholder.\n")
    _load(ws)
    plain = render({"prompt": "reviewer.md"}, "csaf-toolkit", TICKET="x-1")
    for st in ({}, _last(), _last(rerun=True), {"last_gate": "x"}):
        out = render(
            {"prompt": "reviewer.md"}, "csaf-toolkit", TICKET="x-1", GATE_RESULT=gate_result(st)
        )
        assert out == plain
    assert "Review of x-1 with " in plain and "GATE" not in plain
