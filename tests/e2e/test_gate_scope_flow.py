"""Gate scopes, the report summary, the debt ticket and `orch metrics --tests` end to end
(ADR-0028, tasks.md 6.2): a two-ticket integration change with fake gates."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from beads_orch.platform import journal
from tests.e2e.test_flow_change_integration import (
    BRANCH,
    KEY,
    REPO,
    _git,
    _plan,
    _state,
    _titled,
)
from tests.e2e.test_openspec import add_change

pytestmark = pytest.mark.component("gate")

FOLDER = "add-json-export"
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
    assert "openspec-candidate" in debt["labels"] and not any(
        lb.startswith("role:") for lb in debt["labels"]
    )
    assert not any(
        ln.lower().startswith("test:") for ln in (debt.get("description") or "").splitlines()
    )
    assert _state(ws)["debt"]["gate-debt"][REPO]["-"]["ticket"] == debt["id"]

    # more passes never file a second debt ticket
    ws.orch("run", "--once")
    ws.orch("run", "--once")
    assert len([x for x in ws.issues(REPO).values() if "gate-debt" in x["labels"]]) == 1

    out = ws.orch("metrics", "--tests")
    assert TEST_NAME in out


def _budget_gate(ws):
    """A full gate whose report and duration depend on a file the change's tickets add."""
    base = '<testsuite><testcase classname="t" name="a" file="tests/unit/test_a.py" time="0.1"/></testsuite>'
    cases = "".join(
        f'<testcase classname="t" name="e{n}" file="tests/e2e/test_e.py" time="0.1"/>'
        for n in range(4)
    )
    more = f"<testsuite>{cases}</testsuite>"
    full = (
        f"if [ -f 1.1.py ]; then R='{more}'; sleep 2; else R='{base}'; fi; "
        'if [ -n "$ORCH_GATE_REPORT" ]; then printf %s "$R" > "$ORCH_GATE_REPORT/r.xml"; fi'
    )
    path = ws.sys / "orch.toml"
    text = path.read_text(encoding="utf-8")
    old = 'require_approval = true\ntest_command = "true"\nadr_dir = "docs/adr"'
    assert old in text
    text = text.replace(
        old,
        "require_approval = false\nintegration_branches = true\ntest_budget_s = 1\n"
        "test_budget_e2e = 0\n"
        f"test_command = {json.dumps(full)}\n"
        'adr_dir = "docs/adr"',
        1,
    )
    path.write_text(text, encoding="utf-8")


@pytest.mark.req("REQ-177")
@pytest.mark.req("REQ-178")
def test_over_budget_change_files_one_undispatched_test_debt_candidate(workspace):
    ws = workspace()
    _budget_gate(ws)
    add_change(ws)  # commits before the fake bd's db.json exists, so the checkout stays clean
    plain = ws.bd(
        REPO,
        "create",
        "Plain task",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        '{"test": "true"}',
    )["id"]
    for _ in range(12):
        ws.orch("run", "--once")
        if ws.issues(REPO)[plain]["status"] == "closed":
            break
    assert ws.issues(REPO)[plain]["status"] == "closed"

    ws.orch("plan", "--repo", REPO, "--change", FOLDER)
    for _ in range(40):
        ws.orch("run", "--once")
        if _state(ws)["specs"][KEY].get("done"):
            break
    rec = _state(ws)["specs"][KEY]
    assert rec["done"] is True
    assert rec["test_budget"]["added_s"] > 1
    assert rec["test_budget"]["added_e2e"] == 4

    ws.orch("run", "--once")
    ws.orch("run", "--once")
    debts = [x for x in ws.issues(REPO).values() if "test-debt" in x["labels"]]
    assert len(debts) == 1
    debt = debts[0]
    assert debt["title"] == f"Pay test debt of change {FOLDER}"
    assert "openspec-candidate" in debt["labels"]
    assert not any(x.startswith("role:") for x in debt["labels"])
    assert debt["status"] != "closed"
    assert not any(
        x["ticket"] == debt["id"]
        for x in journal.read(ws.sys / ".orchestra" / journal.FILE_NAME)
        if x.get("type") == "agent"
    )
    epic = ws.issues(REPO)[rec["epic"]]
    assert "Test budget exceeded:" in json.dumps(epic)

    out = ws.orch("metrics", "--tests")
    row = next(x for x in out.splitlines() if "added_e2e" in x)
    assert "added_s" in row
    assert FOLDER in out and "+4" in out


@pytest.mark.req("REQ-169")
def test_member_attempt_gate_gets_changed_paths_against_the_integration_branch(workspace):
    """A member ticket's attempt gate: scope attempt, ORCH_GATE_CHANGED lists what the member
    changed against feature/<change> (not the base-only commit), no report dir, file removed.
    Member tickets carry their own gate command, so a gate_shell wrapper records the env."""
    ws = workspace()
    marks = ws.root / "attempt-marks"
    marks.mkdir()
    wrapper = ws.root / "gate-shell.sh"
    wrapper.write_text(
        "#!/bin/bash\n"
        'if [ "$ORCH_GATE_SCOPE" = attempt ] && [ -n "$ORCH_GATE_CHANGED" ]; then\n'
        f'  n=$(ls "{marks}" | wc -l); d="{marks}/$((n + 1))"; mkdir "$d"\n'
        '  printf %s "$ORCH_GATE_CHANGED" > "$d/path"\n'
        '  cat "$ORCH_GATE_CHANGED" > "$d/contents"\n'
        '  if [ -n "${ORCH_GATE_REPORT+x}" ]; then echo set > "$d/report"; fi\n'
        '  echo ok > "$d/done"\n'
        # after the first member's gate the base branch gains a commit no member touched
        f'  if [ "$n" = 0 ]; then cd "{ws.root / REPO}" && echo b > base-only.py && '
        "env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE git add base-only.py && "
        "env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE git -c user.name=t -c user.email=t@t "
        'commit -qm "Base-only commit" || echo fail > "$d/commit-failed"; cd - >/dev/null; fi\n'
        "fi\n"
        'exec bash "$@"\n',
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    path = ws.sys / "orch.toml"
    text = path.read_text(encoding="utf-8")
    old = 'require_approval = true\ntest_command = "true"\nadr_dir = "docs/adr"'
    assert old in text
    text = text.replace(
        old,
        "require_approval = false\nintegration_branches = true\n"
        'test_command = "true"\nadr_dir = "docs/adr"',
        1,
    )
    text = text.replace("[general]\n", f'[general]\ngate_shell = ["{wrapper}", "-lc"]\n', 1)
    path.write_text(text, encoding="utf-8")
    add_change(ws)
    ws.orch("plan", "--repo", REPO, "--change", FOLDER)
    for _ in range(40):
        ws.orch("run", "--once")
        if (marks / "2" / "done").exists():
            break
    assert (marks / "1" / "done").exists() and (marks / "2" / "done").exists()
    assert not (marks / "1" / "commit-failed").exists()
    assert "base-only.py" in _git(ws, "ls-tree", "--name-only", "develop")
    # the second member ran on feature/<change> holding the first member's work, after develop
    # diverged: a diff against develop would add base-only.py and the first member's paths
    run = marks / "2"
    listed = (run / "contents").read_bytes().decode().split("\0")[:-1]  # NUL-separated
    members = _titled(ws, "Implement spec task").values()
    member_files = {x["title"].split()[-1] + ".py" for x in members}
    # exactly the member's own paths from the fake agent, never the base-only commit's file
    assert "base-only.py" not in listed
    # only this member's own paths (the fake agent's file and its change marker), not the
    # earlier member's files that a base-branch diff would add
    assert len(listed) == 2 and len(set(listed) & member_files) == 1, listed
    assert all(x in member_files or x.startswith("fake-change-") for x in listed), listed
    assert not (run / "report").exists()
    assert not Path((run / "path").read_text(encoding="utf-8")).exists()


@pytest.mark.req("REQ-748")
def test_req748_ticket_merge_into_base_runs_the_standalone_command(workspace):
    ws = workspace()
    runs = ws.root / "gate-runs"
    runs.mkdir()
    path = ws.sys / "orch.toml"
    text = path.read_text(encoding="utf-8")
    old = 'require_approval = true\ntest_command = "true"\nadr_dir = "docs/adr"'
    assert old in text
    standalone = f'echo "$ORCH_GATE_SCOPE" >> "{runs}/standalone"'
    text = text.replace(
        old,
        'require_approval = false\ntest_command = "true"\n'
        f"standalone_test_command = {json.dumps(standalone)}\n"
        'adr_dir = "docs/adr"',
        1,
    )
    path.write_text(text, encoding="utf-8")
    plain = ws.bd(
        REPO,
        "create",
        "Plain task",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        '{"test": "true"}',
    )["id"]
    for _ in range(12):
        ws.orch("run", "--once")
        if ws.issues(REPO)[plain]["status"] == "closed":
            break
    assert ws.issues(REPO)[plain]["status"] == "closed"
    merges = [g for g in _gates(ws) if g["ticket"] == plain]
    assert [g["scope"] for g in merges] == ["standalone"]
    assert (runs / "standalone").read_text(encoding="utf-8").split() == ["standalone"]


@pytest.mark.req("REQ-749")
def test_req749_loop_runs_the_base_gate_after_a_standalone_merge_and_merges_go_on(workspace):
    ws = workspace()
    runs = ws.root / "gate-runs"
    runs.mkdir()
    path = ws.sys / "orch.toml"
    text = path.read_text(encoding="utf-8")
    old = 'require_approval = true\ntest_command = "true"\nadr_dir = "docs/adr"'
    assert old in text
    # the full command is slow: merges of later passes must not wait for the base gate
    full = f'echo "$ORCH_GATE_SCOPE" >> "{runs}/full"; sleep 1'
    standalone = f'echo "$ORCH_GATE_SCOPE" >> "{runs}/standalone"'
    text = text.replace(
        old,
        "require_approval = false\n"
        f"test_command = {json.dumps(full)}\n"
        f"standalone_test_command = {json.dumps(standalone)}\nbase_gate_every = 2\n"
        'adr_dir = "docs/adr"',
        1,
    )
    path.write_text(text, encoding="utf-8")
    ids = [
        ws.bd(
            REPO,
            "create",
            f"Plain {n}",
            "-t",
            "task",
            "-l",
            "role:impl-simple",
            "--metadata",
            '{"test": "true"}',
        )["id"]
        for n in range(3)
    ]
    for _ in range(40):
        ws.orch("run", "--once")
        if all(ws.issues(REPO)[i]["status"] == "closed" for i in ids) and (runs / "full").exists():
            break
    assert all(ws.issues(REPO)[i]["status"] == "closed" for i in ids)
    lines = journal.read(ws.sys / ".orchestra" / journal.FILE_NAME)
    base = [x for x in lines if x.get("type") == "gate" and x.get("stage") == "base"]
    assert base and {(x["ticket"], x["scope"]) for x in base} == {(f"base:{REPO}", "full")}
    assert set((runs / "full").read_text(encoding="utf-8").split()) == {"full"}
    merged = [g for g in _gates(ws) if g["ticket"] in ids]
    assert {g["scope"] for g in merged} == {"standalone"} and len(merged) == 3
    assert _state(ws)["base_gate"][REPO]["last"]["passed"] is True


@pytest.mark.req("REQ-749")
def test_req749_docs_only_ticket_merge_by_a_base_rule_counts_one_more_and_never_resets(workspace):
    ws = workspace()
    runs = ws.root / "gate-runs"
    runs.mkdir()
    path = ws.sys / "orch.toml"
    text = path.read_text(encoding="utf-8")
    old = 'require_approval = true\ntest_command = "true"\nadr_dir = "docs/adr"'
    assert old in text
    docs = f'echo docs >> "{runs}/docs"'
    text = text.replace(
        old,
        "require_approval = false\n"
        f'test_command = "echo full >> \\"{runs}/full\\""\n'
        'standalone_test_command = "true"\n'
        'adr_dir = "docs/adr"',
        1,
    )
    text += (
        f'\n[[repos.{REPO}.gate_rules]]\nname = "docs"\npaths = ["README"]\n'
        f'stages = ["base"]\ncommand = {json.dumps(docs)}\n'
    )
    path.write_text(text, encoding="utf-8")

    def merge(title, desc=""):
        tid = ws.bd(
            REPO, "create", title, "-t", "task", "-l", "role:impl-simple",
            "--metadata", '{"test": "true"}', "-d", desc,
        )["id"]  # fmt: skip
        for _ in range(12):
            ws.orch("run", "--once")
            if ws.issues(REPO)[tid]["status"] == "closed":
                return tid
        raise AssertionError(f"{title} not merged")

    first = [merge(f"Plain {n}") for n in range(2)]
    assert _state(ws)["base_gate"][REPO]["count"] == 2
    docs_id = merge("Update readme", "FAKE_NO_CHANGE")
    assert (runs / "docs").read_text(encoding="utf-8").split() == ["docs"]  # the rule's command
    assert not (runs / "full").exists()
    entry = _state(ws)["base_gate"][REPO]
    # a rule-chosen standalone merge is a counted standalone merge: +1, never a reset
    assert entry["count"] == 3 and entry["since"] == [*first, docs_id]
