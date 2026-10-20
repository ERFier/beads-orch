"""Gate scopes, the report summary, the debt ticket and `orch metrics --tests` end to end
(ADR-0028, tasks.md 6.2): a two-ticket integration change with fake gates."""

from __future__ import annotations

import json

import pytest

from beads_orch import journal
from tests.e2e.test_flow_change_integration import (
    BRANCH,
    KEY,
    REPO,
    _plan,
    _state,
    _titled,
)

TEST_NAME = "test_slow_export"

REPORT = f'<testsuite><testcase classname="tests.test_export" name="{TEST_NAME}" time="1.5"/></testsuite>'


def _configure(ws):
    """Scoped gates: the full gate (slow, writes a JUnit report) and a distinct integration
    gate that leaves a marker per run; a debt target of 1 s over a window of one gate."""
    runs = ws.root / "gate-runs"
    runs.mkdir()
    full = (
        f'echo full >> "{runs}/full"; '
        f'if [ -n "$ORCH_GATE_REPORT" ]; then printf %s \'{REPORT}\' > "$ORCH_GATE_REPORT/r.xml"; fi; '
        "sleep 1.2"
    )
    integration = f'echo "$ORCH_GATE_SCOPE" >> "{runs}/integration"'
    path = ws.sys / "orch.toml"
    text = path.read_text(encoding="utf-8")
    old = 'require_approval = true\ntest_command = "true"\nadr_dir = "docs/adr"'
    assert old in text
    text = text.replace(
        old,
        "require_approval = false\nintegration_branches = true\n"
        f"test_command = {json.dumps(full)}\n"
        f"integration_test_command = {json.dumps(integration)}\n"
        "gate_target_s = 1\ngate_target_window = 1\n"
        'adr_dir = "docs/adr"',
        1,
    )
    path.write_text(text, encoding="utf-8")
    return runs


def _gates(ws):
    path = ws.sys / ".orchestra" / journal.FILE_NAME
    lines = journal.read(path)
    return [x for x in lines if x.get("type") == "gate" and x.get("stage") == "merge"]


@pytest.mark.req("REQ-169")
@pytest.mark.req("REQ-174")
def test_scoped_change_journals_scopes_files_one_debt_ticket_and_lists_tests(workspace):
    ws = workspace()
    runs = _configure(ws)
    _plan(ws)
    for _ in range(40):
        ws.orch("run", "--once")
        if _state(ws)["specs"][KEY].get("done"):
            break
    assert _state(ws)["specs"][KEY]["done"] is True
    assert BRANCH == _state(ws)["specs"][KEY]["integration_branch"]

    members = [x for x in _titled(ws, "Implement spec task").values() if x["status"] == "closed"]
    assert len(members) >= 2
    epic = _state(ws)["specs"][KEY]["epic"]
    member_ids = {x["id"] for x in members}
    merges = _gates(ws)
    # every member merge gated on the integration branch, the change merge once as full
    ticket_merges = [g for g in merges if g["ticket"] in member_ids]
    assert {g["ticket"] for g in ticket_merges} == member_ids
    assert {g["scope"] for g in ticket_merges} == {"integration"}
    assert all("tests" not in g for g in ticket_merges)
    change_merges = [g for g in merges if g["ticket"] == epic]
    assert [g["scope"] for g in change_merges] == ["full"]
    # the integration command ran for each ticket merge (attempt gates use test_command)
    ran = (runs / "integration").read_text(encoding="utf-8").split()
    assert ran and set(ran) == {"integration"} and len(ran) >= len(ticket_merges)

    change = change_merges[0]
    assert change["duration_s"] > 1
    assert isinstance(change["tests"], dict)
    assert TEST_NAME in json.dumps(change["tests"])

    # the loop dispatches the debt ticket like any other, so it may be closed by now
    debts = [x for x in ws.issues(REPO).values() if "gate-debt" in x["labels"]]
    assert len(debts) == 1
    debt = debts[0]
    assert debt["title"] == f"Reduce gate time of {REPO}"
    assert "role:test" in debt["labels"]
    assert not any(
        ln.lower().startswith("test:") for ln in (debt.get("description") or "").splitlines()
    )
    assert _state(ws)["gate_debt"][REPO]["ticket"] == debt["id"]

    # more passes never file a second debt ticket
    ws.orch("run", "--once")
    ws.orch("run", "--once")
    assert len([x for x in ws.issues(REPO).values() if "gate-debt" in x["labels"]]) == 1

    out = ws.orch("metrics", "--tests")
    assert TEST_NAME in out
