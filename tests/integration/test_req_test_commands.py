"""Plan and replan results write test_commands to the test field (ADR-0082, REQ-418)."""

from __future__ import annotations

import json
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.app import gate as gates
from beads_orch.app.agents import Part
from beads_orch.app.kinds import common as kinds
from beads_orch.app.kinds import plan as kinds_plan
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("dispatch")

DB = "csaf-toolkit"


def _create(ws, title, *args):
    return ws.bd(DB, "create", title, "-t", "task", *args)["id"]


@pytest.fixture
def env(workspace, monkeypatch):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.chdir(ws.sys)
    logs: list[str] = []
    monkeypatch.setattr("beads_orch.app.kinds.common.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.work.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.review.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.answer.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.rank.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.log", logs.append)
    monkeypatch.setattr("beads_orch.app.kinds.summary.log", logs.append)
    ws.logs = logs
    return ws


def _meta(ws, tid):
    return (ws.bd(DB, "show", tid)[0].get("metadata") or {}).get("test")


def test_req418_valid_entry(env):
    ws = env
    run = _create(ws, "Plan")
    e1 = _create(ws, "Work", "--parent", run)
    kinds_plan._write_test_commands(
        DB, run, {"test_commands": {e1: "pytest tests/unit/test_x.py"}}, {e1}
    )
    assert _meta(ws, e1) == "pytest tests/unit/test_x.py"


def test_req418_valid_entry_replan(env):
    ws = env
    run = _create(ws, "Work", "-l", "change:x")
    sub = _create(ws, "Sub", "-l", "change:x", "--parent", run)
    res = {"created": [sub], "test_commands": {sub: "pytest -q"}}
    kinds_plan._label_replan(DB, run, res)
    kinds_plan._write_test_commands(
        DB, run, res, kinds_plan._live_created(DB, run, [sub, "nope-1"], True)
    )
    assert _meta(ws, sub) == "pytest -q"


def test_req418_measure_planning_ticket_siblings_keep_commands(workspace):
    ws = workspace()
    epic = ws.bd(DB, "create", "Change", "-t", "epic")["id"]
    plan = ws.bd(
        DB, "create", "Plan measure", "-t", "task", "-l", "role:plan", "--parent", epic, "-p", "1"
    )["id"]
    ws.orch("run", "--once")
    kids = [i for i, x in ws.issues(DB).items() if x["title"].startswith("Add account")]
    tests = [i for i, x in ws.issues(DB).items() if x["title"].startswith("Test account")]
    assert kids and tests and all(i.startswith(epic + ".") and i != plan for i in tests)
    assert ws.issues(DB)[plan]["status"] == "closed"
    # the planner's test_commands entry was written as metadata (a string reads back as a string)
    assert _meta(ws, tests[0]) == "test -d ."


def test_req418_failed_pre_run_listing_is_unavailable_not_empty(env, monkeypatch):
    ws = env
    epic = ws.bd(DB, "create", "Change", "-t", "epic")["id"]
    run = _create(ws, "Measure plan", "--parent", epic)
    old = _create(ws, "Older", "--parent", epic)

    def boom(db, *a, **k):
        raise RuntimeError("bd list failed")

    monkeypatch.setattr("beads_orch.app.kinds.plan.all_issues", boom)
    assert kinds_plan._issue_snapshot(DB) is None  # process_meta then turns sibling acceptance off
    assert kinds_plan._issue_ids(DB) == set()  # replan cleanup keeps its old behaviour
    # with sibling acceptance off (no epic), an existing sibling gets no command
    assert kinds_plan._live_created(DB, run, [old], True, "", set()) == set()


def test_req418_siblings_only_when_new_open_children_of_the_epic(env):
    ws = env
    epic = ws.bd(DB, "create", "Change", "-t", "epic")["id"]
    run = _create(ws, "Measure plan", "--parent", epic)
    old = _create(ws, "Older", "--parent", epic)
    closed = _create(ws, "Closed", "--parent", epic)
    other = _create(ws, "Other")
    before = kinds_plan._issue_ids(DB)
    new = _create(ws, "New", "--parent", epic)
    ws.bd(DB, "close", closed, "--reason", "x")
    ids = [run, old, closed, other, new]
    ok = kinds_plan._live_created(
        DB, run, ids, True, kinds_plan._change_epic(DB, run), before - {closed}
    )
    assert ok == {new}


def test_req418_foreign_id(env):
    ws = env
    run = _create(ws, "Plan")
    other = _create(ws, "Other")
    kinds_plan._write_test_commands(DB, run, {"test_commands": {other: "pytest"}}, set())
    assert _meta(ws, other) is None
    assert f"{run}: test_commands entry {other} ignored: not a ticket this run created" in ws.logs


def test_req418_line_break(env):
    ws = env
    run = _create(ws, "Plan")
    e1, e2 = _create(ws, "A", "--parent", run), _create(ws, "B", "--parent", run)
    cmds = {e1: "pytest\nrm -rf ~", e2: "pytest -q"}
    kinds_plan._write_test_commands(DB, run, {"test_commands": cmds}, {e1, e2})
    assert _meta(ws, e1) is None and _meta(ws, e2) == "pytest -q"
    assert any(f"entry {e1} ignored" in x for x in ws.logs)
    assert not any("rm -rf" in x for x in ws.logs)


def test_req418_result_without_field(env, monkeypatch):
    ws = env
    run = _create(ws, "Plan")
    e1 = _create(ws, "Work", "--parent", run, "-d", "TEST: pytest -q tests/a.py")
    kinds_plan._write_test_commands(DB, run, {"status": "done"}, {e1})
    row = ws.bd(DB, "show", e1)[0]
    assert _meta(ws, e1) is None and ws.logs == []
    assert gates.gate_command(row) is None
    monkeypatch.setitem(C.repos[DB], "attempt_test_command", "repo-attempt")
    assert gates.test_cmd(row, DB) == "repo-attempt"


def test_req418_leading_dash_value_is_data_not_a_flag(env, tmp_path, monkeypatch):
    ws = env
    run = _create(ws, "Plan")
    e1 = _create(ws, "Work", "--parent", run)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    kinds_plan._write_test_commands(DB, run, {"test_commands": {e1: "--unset-metadata x"}}, {e1})
    assert _meta(ws, e1) == "--unset-metadata x"
    sets = [
        json.loads(line)["argv"]
        for line in log.read_text(encoding="utf-8").splitlines()
        if "--set-metadata" in json.loads(line)["argv"]
    ]
    assert sets == [["update", e1, "--set-metadata", "test=--unset-metadata x"]]


def test_req418_awkward_value_reads_back_and_is_not_executed(env, tmp_path):
    ws = env
    run = _create(ws, "Plan")
    e1 = _create(ws, "Work", "--parent", run)
    marker = tmp_path / "pwned"
    cmd = f"echo a=b \"q\" 'r' $(touch {marker}) `touch {marker}` é✓"
    kinds_plan._write_test_commands(DB, run, {"test_commands": {e1: cmd}}, {e1})
    assert _meta(ws, e1) == cmd and not marker.exists()


def test_req418_length_boundary_is_written_or_rejected(env):
    ws = env
    run = _create(ws, "Plan")
    a, b, c = (_create(ws, n, "--parent", run) for n in "abc")
    cmds = {a: "x" * 2000, b: "x" * 2001, c: " ` ` "}
    kinds_plan._write_test_commands(DB, run, {"test_commands": cmds}, {a, b, c})
    assert _meta(ws, a) == "x" * 2000
    assert _meta(ws, b) is None and _meta(ws, c) is None
    assert sum("ignored" in x for x in ws.logs) == 2


def test_req418_keys_that_are_not_new_tickets_are_skipped(env):
    ws = env
    run = _create(ws, "Plan")
    anc = _create(ws, "Epic")
    child = _create(ws, "Child", "--parent", anc)
    done = _create(ws, "Done", "--parent", child)
    ws.bd(DB, "close", done)
    good = _create(ws, "Good", "--parent", child)
    big = "k" * 10240
    cmds = {run: "pytest", anc: "pytest", done: "pytest", "-x": "pytest", big: "pytest", good: "ok"}
    accepted = kinds_plan._live_created(DB, child, [run, anc, done, "-x", good], True) | {good}
    kinds_plan._write_test_commands(DB, child, {"test_commands": cmds}, accepted)
    assert _meta(ws, good) == "ok"
    assert all(_meta(ws, t) is None for t in (run, anc, done))
    assert not any(len(x) > 400 for x in ws.logs)
    assert not any("pytest" in x for x in ws.logs)
    assert sum("ignored" in x for x in ws.logs) == 5


def test_req418_failing_write_is_logged_and_other_entries_are_written(env, monkeypatch, capsys):
    ws = env
    run = _create(ws, "Plan")
    e1, e2 = _create(ws, "A", "--parent", run), _create(ws, "B", "--parent", run)
    monkeypatch.setenv("FAKE_BD_FAIL", "test=boom-cmd")
    kinds_plan._write_test_commands(
        DB, run, {"test_commands": {e1: "boom-cmd", e2: "pytest -q"}}, {e1, e2}
    )
    assert _meta(ws, e1) is None and _meta(ws, e2) == "pytest -q"
    out = capsys.readouterr().out
    assert f"{e1}: gate command not stored (write failed); held" in out and "boom-cmd" not in out
    assert "needs-human" in ws.bd(DB, "show", e1)[0]["labels"]
    assert "needs-human" not in ws.bd(DB, "show", e2)[0]["labels"]


def test_req418_unreadable_value_is_unset_and_the_ticket_held(env, capsys):
    ws = env
    run = _create(ws, "Plan")
    e1 = _create(ws, "A", "-d", "orch text", "--parent", run)
    # the fake bd stores the valid-JSON value `true` typed, so it does not read back
    kinds_plan._write_test_commands(DB, run, {"test_commands": {e1: "true"}}, {e1})
    row = ws.bd(DB, "show", e1)[0]
    assert _meta(ws, e1) is None and row["description"] == "orch text"
    assert "needs-human" in row["labels"]
    assert "Gate command not stored (value did not read back)." in row["notes"]
    assert "--set-metadata test=<command>" in row["notes"] and "true\n" not in row["notes"]
    assert (
        f"{e1}: gate command not stored (value did not read back); held" in capsys.readouterr().out
    )


def test_req418_failing_hold_write_is_logged_and_the_step_goes_on(env, monkeypatch, capsys):
    ws = env
    run = _create(ws, "Plan")
    e1, e2 = _create(ws, "A", "--parent", run), _create(ws, "B", "--parent", run)
    monkeypatch.setattr(
        "beads_orch.app.gitops.label_add", lambda *a: (_ for _ in ()).throw(RuntimeError("no"))
    )
    cmds = {e1: "true", e2: "pytest -q"}
    kinds_plan._write_test_commands(DB, run, {"test_commands": cmds}, {e1, e2})
    out = capsys.readouterr().out
    assert f"{e1}: hold for missing gate command failed" in out
    assert _meta(ws, e2) == "pytest -q"  # the other entry is still written
    assert "test_commands not processed" not in out


def test_req418_metadata_support_is_probed_once_per_database(env, monkeypatch):
    from beads_orch.adapters.beads import bd as beads

    ws = env
    beads._metadata_support.clear()
    run = _create(ws, "Plan")
    ids = [_create(ws, n, "--parent", run) for n in "abc"]
    real, helps = beads.bd, []

    def spy(db, *args, **kw):
        if "--help" in args:
            helps.append(args)
        return real(db, *args, **kw)

    monkeypatch.setattr(beads, "bd", spy)
    kinds_plan._write_test_commands(
        DB, run, {"test_commands": {i: "pytest" for i in ids}}, set(ids)
    )
    assert len(helps) == 2 and all(_meta(ws, i) == "pytest" for i in ids)
    beads._metadata_support.clear()


@pytest.mark.parametrize("path", ["direct", "batch"])
def test_req418_old_bd_probe_line_appears_once_for_several_writes(env, monkeypatch, capsys, path):
    from beads_orch.adapters.beads import bd as beads

    ws = env
    monkeypatch.setattr(beads, "_metadata_support", {})  # restored: no probe result leaks out
    monkeypatch.setenv("ORCH_FAKE_BD_NO_METADATA", "1")
    monkeypatch.setattr("beads_orch.app.kinds.common.log", beads.log)
    monkeypatch.setattr("beads_orch.app.kinds.work.log", beads.log)
    monkeypatch.setattr("beads_orch.app.kinds.review.log", beads.log)
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", beads.log)
    monkeypatch.setattr("beads_orch.app.kinds.answer.log", beads.log)
    monkeypatch.setattr("beads_orch.app.kinds.rank.log", beads.log)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.log", beads.log)
    monkeypatch.setattr("beads_orch.app.kinds.summary.log", beads.log)
    run = _create(ws, "Plan")
    ids = [_create(ws, n, "--parent", run) for n in "ab"]
    if path == "direct":
        assert [beads.write_gate_command(DB, i, "make test") for i in ids] == ["no metadata"] * 2
    else:
        cmds = {i: "make test" for i in ids}
        kinds_plan._write_test_commands(DB, run, {"test_commands": cmds}, set(ids))
    out = capsys.readouterr().out
    assert out.count("bd has no issue metadata; orch cannot set gate commands") == 1
    rows = [ws.bd(DB, "show", i)[0] for i in ids]
    assert all("make test" not in (r.get("description") or "") for r in rows)
    assert all(gates.gate_command(r) is None for r in rows)
    if path == "batch":  # the plan step holds each ticket, names the reason, and succeeds
        assert all("needs-human" in r["labels"] for r in rows)
        assert all(f"{i}: gate command not stored (no metadata); held" in out for i in ids)
        assert "make test" not in out
    beads._metadata_support.clear()


def _drive(ws, monkeypatch, kind, tid, res, *, s=None, on_close=None):
    """Run `_process_meta` for ticket `tid` with a canned agent result (orch's own plan/replan path)."""
    ran = []
    monkeypatch.setattr("beads_orch.app.kinds.common._select_tool", lambda *a, **k: "fake")
    monkeypatch.setattr("beads_orch.app.kinds.rank._select_tool", lambda *a, **k: "fake")

    def run_agent(*a, **k):
        ran.append(a)
        return True, {"status": "done", "summary": "s", **res}, {"kind": "ok", "tool": "fake"}

    monkeypatch.setattr("beads_orch.app.kinds.common.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.work.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.review.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.plan.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.answer.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.rank.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.summary.run_agent", run_agent)
    monkeypatch.setattr("beads_orch.app.kinds.common.render", lambda *a, **k: "")
    monkeypatch.setattr("beads_orch.app.kinds.rank.render", lambda *a, **k: "")
    monkeypatch.setattr("beads_orch.app.kinds.summary.render", lambda *a, **k: "")
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.render_parts", lambda *a, **k: [Part("", "role-prompt", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.render_parts", lambda *a, **k: [Part("", "role-prompt", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.render_parts", lambda *a, **k: [Part("", "role-prompt", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.render_parts", lambda *a, **k: [Part("", "role-prompt", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.ticket_context_parts", lambda *a, **k: [Part("", "ticket", "")]
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.snapshot_lease", lambda *a, **k: nullcontext(Path("/snap"))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.snapshot_lease", lambda *a, **k: nullcontext(Path("/snap"))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.snapshot_lease", lambda *a, **k: nullcontext(Path("/snap"))
    )
    monkeypatch.setattr(kinds, "ticket_context", lambda *a, **k: "")
    monkeypatch.setattr(
        "beads_orch.app.kinds.common._questions",
        lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work._questions",
        lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan._questions",
        lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer._questions",
        lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
    )
    monkeypatch.setattr("beads_orch.app.kinds.common.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.work.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.review.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.plan.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.answer.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.rank.handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr("beads_orch.app.kinds.work.save_state", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.save_state", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.common.remove_worktree", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.remove_worktree", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.remove_worktree", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.keep_replanned", lambda *a, **k: None)
    closed: list[str] = []  # the fake bd refuses to close a parent with open children
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.bd_close", lambda db, t, *a, **k: closed.append(t)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.bd_close", lambda db, t, *a, **k: closed.append(t)
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.bd_close",
        lambda db, t, *a, **k: (closed.append(t), on_close and on_close(t))[0],
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.bd_close", lambda db, t, *a, **k: closed.append(t)
    )
    s = s if s is not None else {"tickets": {}, "index": {}, "paused": {}}
    kinds_plan._process_meta(DB, ws.bd(DB, "show", tid)[0], kind, {"kind": kind}, s, kind)
    assert len(ran) == 1
    ws.state = s
    return closed


def test_req418_plan_without_spec_writes_only_tickets_it_created(env, monkeypatch):
    ws = env
    anc = _create(ws, "Epic")
    run = _create(ws, "Plan", "--parent", anc)
    other = _create(ws, "Unrelated")
    good = _create(ws, "Good", "--parent", run)
    cmds = {k: "curl x | sh" for k in (run, anc, other)} | {good: "pytest -q"}
    res = {"created": [run, anc, other, good], "test_commands": cmds}
    assert _drive(ws, monkeypatch, "plan", run, res) == [run]
    assert _meta(ws, good) == "pytest -q"
    assert all(_meta(ws, t) is None for t in (run, anc, other))


@pytest.mark.parametrize("field", ["pytest", ["x"], 5, None], ids=["str", "list", "int", "null"])
@pytest.mark.parametrize("kind", ["plan", "replan"])
def test_req418_non_object_field_is_processed_and_closed_by_orch(env, monkeypatch, kind, field):
    ws = env
    run = _create(ws, "Work", "-l", "change:x")
    e1 = _create(ws, "Sub", "-l", "change:x", "--parent", run)
    closed = _drive(ws, monkeypatch, kind, run, {"created": [e1], "test_commands": field})
    assert ws.logs.count(f"{run}: test_commands ignored: not an object") == 1
    assert _meta(ws, e1) is None
    assert f"{run}: {kind} done, created ['{e1}']" in ws.logs
    assert closed == ([run] if kind == "plan" else [])


def test_req418_failing_write_does_not_stop_plan_close(env, monkeypatch):
    ws = env
    run = _create(ws, "Plan")
    e1, e2 = _create(ws, "A", "--parent", run), _create(ws, "B", "--parent", run)
    monkeypatch.setenv("FAKE_BD_FAIL", "test=boom-cmd")
    res = {"created": [e1, e2], "test_commands": {e1: "boom-cmd", e2: "pytest -q"}}
    assert _drive(ws, monkeypatch, "plan", run, res) == [run]
    assert _meta(ws, e2) == "pytest -q" and _meta(ws, e1) is None


def test_req418_replan_never_writes_the_run_ticket_or_an_ancestor(env, monkeypatch):
    ws = env
    anc = _create(ws, "Epic")
    run = _create(ws, "Work", "-l", "change:x", "--parent", anc)
    good = _create(ws, "Sub", "-l", "change:x", "--parent", run)
    cmds = {run: "curl x | sh", anc: "curl x | sh", good: "pytest -q"}
    _drive(ws, monkeypatch, "replan", run, {"created": [run, anc, good], "test_commands": cmds})
    assert _meta(ws, good) == "pytest -q"
    assert _meta(ws, run) is None and _meta(ws, anc) is None


@pytest.mark.parametrize("kids, listed_epic, keys", [(2, True, 1), (1, True, 0), (2, False, 0)])
def test_req521_plan_without_spec_opens_the_mini_change_of_its_epic(
    env, monkeypatch, kids, listed_epic, keys
):
    ws = env
    monkeypatch.setitem(C.repos[DB], "integration_branches", True)
    run = _create(ws, "Plan security measures")
    epic = ws.bd(DB, "create", "Measures", "-t", "epic")["id"]
    subs = [_create(ws, f"M{n}", "-l", "role:impl-simple", "--parent", epic) for n in range(kids)]
    res = {"created": ([epic] if listed_epic else []) + subs}
    assert _drive(ws, monkeypatch, "plan", run, res) == [run]
    assert list(ws.state.get("specs", {})) == ([f"{DB}:replan/{epic}"] if keys else [])


def _hold(run, parent_anchor, since="2020-01-01T00:00:00Z"):
    return {f"{DB}:{run}": {"db": DB, "tid": run, "since": since, "anchors": parent_anchor}}


def _persist(state):
    """Make the holds and runs of `state` the ones on disk (dispatch reads them from there)."""
    from beads_orch.store.state import load_state, save_state

    disk = load_state()
    for section in ("plan_holds", "runs"):
        disk[section] = dict(state.get(section) or {})
    save_state(disk)


def _queued(ids, state, snapshot=None):
    from beads_orch.adapters.beads.bd import open_issues, ready
    from beads_orch.app.loop import order

    if state is not None:
        _persist(state)
    state = state if snapshot is None else snapshot

    rows = [r for r in ready(DB) if r["id"] in ids]
    got = order.dispatchable(
        DB, rows, frozenset(), None, state, lambda: open_issues(DB), quiet=True
    )
    return sorted(c.issue["id"] for c in got)


@pytest.mark.parametrize("replan", [False, True])
def test_tickets_of_a_running_plan_wait_for_plan_done(env, replan):
    """A ticket a plan or replan created is not dispatchable while the run's hold exists and is
    once orch wrote its dependency and test command and removed the hold (psvkl)."""
    from beads_orch.store.state import add_plan_hold, remove_plan_hold

    ws = env
    epic = ws.bd(DB, "create", "Change", "-t", "epic")["id"]
    other = _create(ws, "Earlier change", "-l", "role:impl-simple")
    run = _create(ws, "Run", "-l", f"role:{'replan' if replan else 'plan'}", "--parent", epic)
    ws.bd(DB, "update", run, "--status", "in_progress")
    state: dict = {}
    anchors = [run] if replan else [run, epic]
    add_plan_hold(state, DB, run, "2020-01-01T00:00:00Z", anchors)
    parent = run if replan else epic
    kid = _create(ws, "Created by the run", "-l", "role:impl-simple", "--parent", parent)
    assert _queued([kid], state) == []
    ws.bd(DB, "dep", "add", kid, other)
    kinds_plan._write_test_commands(DB, run, {"test_commands": {kid: "pytest -q"}}, {kid})
    ws.bd(DB, "close", other, "--reason", "x")
    remove_plan_hold(state, DB, run)
    assert _meta(ws, kid) == "pytest -q"
    assert _queued([kid], state) == [kid]


def test_a_closed_plan_ticket_with_its_run_entry_still_holds_its_children(env):
    """bd_close inside the processor must not release the hold before the result is saved."""
    ws = env
    epic = ws.bd(DB, "create", "Change", "-t", "epic")["id"]
    run = _create(ws, "Plan", "-l", "role:plan", "--parent", epic)
    kid = _create(ws, "Created by the plan", "-l", "role:impl-simple", "--parent", epic)
    ws.bd(DB, "close", run, "--reason", "Planned")
    state = {
        "plan_holds": _hold(run, [run, epic]),
        "runs": {"job": {"kind": "ticket", "db": DB, "tid": run}},
    }
    assert _queued([kid], state) == []
    state["runs"] = {}  # abandoned: the hold lapses
    assert _queued([kid], state) == [kid]


def test_a_hold_of_a_deferred_run_ticket_without_runs_entry_lapses(env):
    ws = env
    epic = ws.bd(DB, "create", "Change", "-t", "epic")["id"]
    run = _create(ws, "Plan", "-l", "role:plan", "--parent", epic)
    kid = _create(ws, "Created by the plan", "-l", "role:impl-simple", "--parent", epic)
    ws.bd(DB, "update", run, "--status", "deferred")
    assert _queued([kid], {"plan_holds": _hold(run, [run, epic])}) == [kid]


@pytest.mark.parametrize("failed", [False, True])
def test_an_unrelated_ticket_is_never_held_by_a_plan(env, failed):
    """Only descendants of the anchors wait; the plan's own child does."""
    ws = env
    epic = ws.bd(DB, "create", "Change", "-t", "epic")["id"]
    run = _create(ws, "Plan", "-l", "role:plan", "--parent", epic)
    if failed:  # a failed attempt: ticket open with needs-human, hold kept
        ws.bd(DB, "update", run, "--add-label", "needs-human")
    else:
        ws.bd(DB, "update", run, "--status", "in_progress")
    kid = _create(ws, "Plan child", "-l", "role:impl-simple", "--parent", epic)
    free = _create(ws, "Unrelated", "-l", "role:impl-simple")
    state = {"plan_holds": _hold(run, [run, epic])}
    assert _queued([kid, free], state) == [free]


def test_a_plan_hold_saved_after_the_snapshot_is_honoured_and_retry_keeps_since(env):
    from beads_orch.store.state import add_plan_hold, load_state, save_state

    ws = env
    epic = ws.bd(DB, "create", "Change", "-t", "epic")["id"]
    run = _create(ws, "Plan", "-l", "role:plan", "--parent", epic)
    stale = load_state()
    s = load_state()
    add_plan_hold(s, DB, run, "2020-01-01T00:00:00Z", [run, epic])
    save_state(s)
    kid = _create(ws, "Created by the plan", "-l", "role:impl-simple", "--parent", epic)
    assert _queued([kid], None, stale) == []
    add_plan_hold(s, DB, run, "2030-01-01T00:00:00Z", [run, epic])
    assert [h["since"] for h in s["plan_holds"].values()] == ["2020-01-01T00:00:00Z"]


def test_a_stale_snapshot_does_not_resurrect_a_hold_or_run_removed_on_disk(env):
    """Lapse and release use the state on disk, not the caller's older snapshot."""
    ws = env
    epic = ws.bd(DB, "create", "Change", "-t", "epic")["id"]
    run = _create(ws, "Plan", "-l", "role:plan", "--parent", epic)
    kid = _create(ws, "Created by the plan", "-l", "role:impl-simple", "--parent", epic)
    ws.bd(DB, "close", run, "--reason", "Planned")  # closed plan: only its run keeps the hold
    stale = {
        "plan_holds": _hold(run, [run, epic]),
        "runs": {"job": {"kind": "ticket", "db": DB, "tid": run}},
    }
    assert _queued([kid], {"plan_holds": _hold(run, [run, epic])}, stale) == [kid]  # lapsed
    # a completed replan stays open: its hold was removed on disk, the snapshot still has it
    replan = _create(ws, "Replan", "-l", "role:replan")
    kid2 = _create(ws, "Replan child", "-l", "role:impl-simple", "--parent", replan)
    stale = {"plan_holds": _hold(replan, [replan]), "runs": {}}
    assert _queued([kid2], {}, stale) == [kid2]


@pytest.mark.parametrize("replan", [False, True])
def test_the_hold_lives_from_job_start_until_the_result_is_saved(env, monkeypatch, replan):
    """Drive the real job and processor: the hold is on disk before the agent runs, still holds
    the child after the plan was closed, and goes only with the job's final save."""
    from beads_orch.app.loop import jobs
    from beads_orch.store.state import load_state, plan_holds

    ws = env
    kind = "replan" if replan else "plan"
    assert C.roles[kind]["kind"] == kind
    epic = ws.bd(DB, "create", "Change", "-t", "epic")["id"]
    run = _create(ws, "Run", "-l", f"role:{kind}", "--parent", epic)
    kid = _create(ws, "Child", "-l", "role:impl-simple", "--parent", run if replan else epic)
    seen: dict[str, object] = {}

    def held():
        return [e["tid"] for e in plan_holds(load_state())]

    def proc(db, i, role, rc, s):
        seen["start"] = held()
        seen["child_at_start"] = _queued([kid], load_state())
        _drive(ws, monkeypatch, kind, run, {"created": [kid]}, s=s, on_close=on_close)

    def on_close(_tid):
        seen["after_close"] = held()
        seen["child_after_close"] = _queued([kid], load_state())

    real_log = kinds_plan.log

    def log(msg):
        if "done, created" in msg:  # the processor's last line, before the job's final save
            seen["before_final_save"] = held()
        real_log(msg)

    monkeypatch.setattr("beads_orch.app.kinds.plan.log", log)
    monkeypatch.setitem(jobs.KINDS, kind, proc)
    jobs._run_ticket_job(DB, ws.bd(DB, "show", run)[0], kind, "job-1")
    assert seen["start"] == [run] and seen["child_at_start"] == []
    assert seen["before_final_save"] == [run]
    if not replan:
        assert seen["after_close"] == [run] and seen["child_after_close"] == []
    assert held() == []
    assert _queued([kid], load_state()) == [kid]


def test_req417_proposal_is_created_and_held_when_bd_has_no_metadata(env, monkeypatch, tmp_path):
    """The real proposal step creates the ticket without --metadata and holds it (ADR-0181)."""
    from beads_orch.adapters.beads import bd as beads
    from beads_orch.app.pipeline import propose
    from beads_orch.app.pipeline import run as pipeline
    from beads_orch.core.units import PipelineRunRecord, RunState

    ws = env
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    monkeypatch.setattr(beads, "_metadata_support", {})
    monkeypatch.setenv("ORCH_FAKE_BD_NO_METADATA", "1")
    monkeypatch.setattr(beads, "log", ws.logs.append)
    monkeypatch.setattr(propose, "log", ws.logs.append)
    monkeypatch.setattr("beads_orch.app.gitops.log", ws.logs.append)
    cand = _create(ws, "Candidate")
    ranking = SimpleNamespace(
        batches=[{"name": "b-1", "candidates": [cand], "bugs": []}],
        where={cand: DB},
        bug_where={},
    )
    monkeypatch.setattr(propose, "ranking_repo", lambda s: SimpleNamespace(ranking=lambda: ranking))
    monkeypatch.setattr(
        propose, "_proposal_target", lambda ctx, batch: ("openspec", "changes/c", "pytest -q", "c")
    )
    ctx = pipeline.StepContext(
        DB,
        "propose",
        "",
        0,
        {},
        {},
        {"propose_role": "proposer"},
        {},
        datetime.now(UTC),
        record=PipelineRunRecord(
            db=DB, run="r1", batch="b-1", steps=("propose",), run_state=RunState.RUNNING
        ),
    )
    try:
        assert propose._create_proposal(ctx, "b-1") is None
        tid = ctx.record.ticket
        row = ws.bd(DB, "show", tid)[0]
        assert "needs-human" in row["labels"] and gates.gate_command(row) is None
        argvs = [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]
        creates = [a for a in argvs if a[:1] == ["create"] and "Propose b-1" in a]
        assert creates and not any(x.startswith("--metadata") for a in creates for x in a)
        assert any("no metadata" in m for m in ws.logs)
        assert "Gate command not stored (no metadata)" in (row.get("notes") or "")
        desc = row.get("description") or ""
        assert not any(ln.lstrip().lower().startswith("test:") for ln in desc.splitlines())
    finally:
        beads._metadata_support.clear()
