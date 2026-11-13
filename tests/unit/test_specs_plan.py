from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch.adapters import specs as adapters_specs
from beads_orch.adapters.beads import bd as beads
from beads_orch.app import agents, specs
from beads_orch.app.cli import main as app_cli_main
from beads_orch.app.cli import work
from beads_orch.app.kinds import plan as kinds_plan
from beads_orch.app.pipeline import run as pipeline
from beads_orch.core.units import PipelineRunRecord
from beads_orch.platform.config import C
from beads_orch.store.runs import runs, stored
from tests.kinds_modules import patch_kinds


def fake_git(tree=(), listing=()):
    """Stand-in for `git`: `tree` are existing paths on base, `listing` the ls-tree answers."""

    def run(*args, **kw):
        if args[0] == "ls-tree":
            hit = args[-1] in listing
            return SimpleNamespace(returncode=0, stdout=args[-1] if hit else "")
        if args[0] == "cat-file":
            ok = args[2].split(":", 1)[1] in tree
            return SimpleNamespace(returncode=0 if ok else 1, stdout="")
        if args[0] == "show":
            return SimpleNamespace(returncode=0, stdout="# Change\n")
        raise AssertionError(args)

    return run


class Created(list):
    calls: list
    existing: list


@pytest.fixture
def env(monkeypatch):
    created = Created()
    monkeypatch.setattr(
        "beads_orch.adapters.specs.git", fake_git(tree={"openspec/changes/x/proposal.md"})
    )
    monkeypatch.setattr("beads_orch.app.specs.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.specs.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.specs.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.specs.integration_branches", lambda db: False)
    monkeypatch.setattr("beads_orch.app.specs.is_system_level", lambda db: False)

    def fake_bd(db, *args, js=False):
        assert args[0] == "create"
        flags = args[2:]

        def opt(name):
            return flags[flags.index(name) + 1] if name in flags else None

        lbls = (opt("-l") or "").split(",") if opt("-l") else []
        created.append((args[1], opt("-d"), lbls, opt("--parent")))
        calls.append(args)
        return [{"id": "x-c" if args[1].startswith("Change ") else "t-1"}]

    calls: list = []
    created.calls = calls
    created.existing = []
    monkeypatch.setattr("beads_orch.app.specs.all_issues", lambda db: created.existing)
    monkeypatch.setattr("beads_orch.adapters.specs.all_issues", lambda db: created.existing)
    monkeypatch.setattr(beads, "bd", fake_bd)
    monkeypatch.setattr(beads, "all_issues", lambda db: [])
    monkeypatch.setattr(beads, "open_issues", lambda db: [])
    return created


def test_plan_change_creates_ticket_and_sets_open_plan(env):
    s: dict = {}
    assert specs.plan_change(s, "r", "openspec/changes/x", intro="Hello") == "t-1"
    key = "r:openspec/changes/x"
    assert s["specs"][key]["open_plan"] == "t-1"
    title, desc, lbls, parent = env[1]
    assert title.startswith("Plan: x") and desc.startswith("Hello\n\nPlan the openspec folder")
    assert lbls == ["role:plan", "spec", "spec:openspec"] and parent == "x-c"


def test_plan_change_system_and_integration_flags(env, monkeypatch):
    monkeypatch.setattr("beads_orch.app.specs.is_system_level", lambda db: True)
    monkeypatch.setattr("beads_orch.app.specs.integration_branches", lambda db: True)
    s: dict = {}
    specs.plan_change(s, "r", "openspec/changes/x")
    assert s["specs"]["r:openspec/changes/x"]["integration"] is True
    assert env[1][2][0] == "role:system-plan" and env[1][1].startswith("Plan the")


@pytest.mark.parametrize(
    ("folder", "text"),
    [("/abs", "relative path"), ("openspec/changes/none", "has no")],
)
def test_req244_plan_change_rejects_bad_folder(env, folder, text):
    s: dict = {}
    with pytest.raises(adapters_specs.PlanError, match=text):
        specs.plan_change(s, "r", folder)
    assert env.calls == [] and "change_ticket" not in s.get("specs", {}).get(f"r:{folder}", {})


def test_req244_plan_change_open_plan_refused(env):
    s = {"specs": {"r:openspec/changes/x": {"open_plan": "t-0"}}}
    with pytest.raises(adapters_specs.PlanError, match="already has an open planning ticket: t-0"):
        specs.plan_change(s, "r", "openspec/changes/x")
    assert env.calls == [] and "change_ticket" not in s["specs"]["r:openspec/changes/x"]


def test_req244_plan_change_unchanged_and_replan(env, monkeypatch):
    s = {"specs": {"r:openspec/changes/x": {"commit": "abcdef0123456789", "epic": "e-1"}}}
    monkeypatch.setattr("beads_orch.app.specs.changed_since", lambda ref, r: " \n")
    monkeypatch.setattr("beads_orch.adapters.specs.changed_since", lambda ref, r: " \n")
    with pytest.raises(adapters_specs.PlanError, match="has not changed since it was planned"):
        specs.plan_change(s, "r", "openspec/changes/x")
    assert env.calls == [] and "change_ticket" not in s["specs"]["r:openspec/changes/x"]
    monkeypatch.setattr("beads_orch.app.specs.changed_since", lambda ref, r: "diff")
    monkeypatch.setattr("beads_orch.adapters.specs.changed_since", lambda ref, r: "diff")
    monkeypatch.setattr("beads_orch.app.specs.issue", lambda db, i: {"status": "open"})
    monkeypatch.setattr("beads_orch.adapters.specs.issue", lambda db, i: {"status": "open"})
    assert specs.plan_change(s, "r", "openspec/changes/x") == "t-1"
    title, _, lbls, parent = env[0]
    assert title.startswith("Replan:") and "spec-delta" in lbls and parent == "e-1"
    s["specs"]["r:openspec/changes/x"].pop("open_plan")
    monkeypatch.setattr("beads_orch.app.specs.issue", lambda db, i: {"status": "closed"})
    monkeypatch.setattr("beads_orch.adapters.specs.issue", lambda db, i: {"status": "closed"})
    specs.plan_change(s, "r", "openspec/changes/x")
    assert env[1][0].startswith("Change x") and env[2][3] == "x-c"


@pytest.mark.parametrize("before", [0, 1])
def test_req245_b_c_spec_gap_outside_finding_and_attempts(monkeypatch, before):
    tid = "x-c.4"
    s = {"index": {}, "tickets": {f"x:{tid}": {"attempts": before}}}
    outside = [f"x-o{n:02d}" for n in range(25)]
    status_calls = []
    human_calls = []
    monkeypatch.setattr("beads_orch.app.kinds.common.set_status", lambda *a: status_calls.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.work.set_status", lambda *a: status_calls.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.review.set_status", lambda *a: status_calls.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.plan.set_status", lambda *a: status_calls.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.rank.set_status", lambda *a: status_calls.append(a))
    patch_kinds(monkeypatch, "needs_human", lambda *a, **k: human_calls.append(a), raising=False)
    monkeypatch.setattr("beads_orch.app.kinds.common.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.answer.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.log", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.summary.log", lambda *a, **k: None)
    monkeypatch.setattr(C, "general", {"max_attempts": 2}, raising=False)

    kinds_plan._spec_gap(
        "x", {"id": tid}, "plan", {}, s, {}, adapters_specs.Gap([], [], [], outside, "x-c"), []
    )

    st = s["tickets"][f"x:{tid}"]
    assert st["attempts"] == before + 1
    assert st["findings"].startswith(
        "These tickets are not below the change ticket x-c: "
        + ", ".join(outside[:20])
        + ", … and 5 more"
    )
    assert "--parent x-c" in st["findings"]
    assert not any(ticket in st["findings"] for ticket in outside[20:])
    assert status_calls == [("x", tid, "open")]
    if before == 0:
        assert human_calls == []
    else:
        assert human_calls == [("x", tid, "plan keeps tickets outside the change ticket x-c")]


KEY = "r:openspec/changes/x"


def test_req244_plan_by_hand_creates_change_ticket(env):
    s: dict = {}
    assert specs.plan_change(s, "r", "openspec/changes/x") == "t-1"
    change, plan = env.calls
    assert change[1] == "Change x" and "epic" in change and "change:x" in change
    assert "--parent" not in change
    assert plan[plan.index("--parent") + 1] == "x-c" and "--no-inherit-labels" in plan
    assert s["specs"][KEY]["change_ticket"] == s["specs"][KEY]["epic"] == "x-c"


def test_req244_pipeline_plan_uses_open_given_ticket(env, monkeypatch):
    monkeypatch.setattr("beads_orch.app.specs.issue", lambda db, i: {"status": "open"})
    monkeypatch.setattr("beads_orch.adapters.specs.issue", lambda db, i: {"status": "open"})
    s: dict = {}
    specs.plan_change(s, "r", "openspec/changes/x", change_ticket="x-given")
    assert [c[1] for c in env.calls] == ["Plan: x"] and env[0][3] == "x-given"
    assert s["specs"][KEY]["change_ticket"] == "x-given"


def test_req244_closed_given_ticket_is_replaced(env, monkeypatch):
    monkeypatch.setattr("beads_orch.app.specs.issue", lambda db, i: {"status": "closed"})
    monkeypatch.setattr("beads_orch.adapters.specs.issue", lambda db, i: {"status": "closed"})
    specs.plan_change({}, "r", "openspec/changes/x", change_ticket="x-given")
    assert env[0][0] == "Change x" and env[1][3] == "x-c"


def test_req244_unchanged_folder_creates_nothing(env, monkeypatch):
    s = {"specs": {KEY: {"commit": "abcdef0123456789", "epic": "x-c", "change_ticket": "x-c"}}}
    monkeypatch.setattr("beads_orch.app.specs.changed_since", lambda ref, r: "")
    monkeypatch.setattr("beads_orch.adapters.specs.changed_since", lambda ref, r: "")
    with pytest.raises(adapters_specs.PlanError):
        specs.plan_change(s, "r", "openspec/changes/x", change_ticket="x-other")
    assert env.calls == []


@pytest.mark.parametrize("given", ["-x", "--db=y", 7])
def test_req244_hostile_given_ticket_never_reaches_bd(env, monkeypatch, given):
    def no_show(db, i):
        raise AssertionError(f"bd show {i!r}")

    monkeypatch.setattr("beads_orch.app.specs.issue", no_show)
    monkeypatch.setattr("beads_orch.adapters.specs.issue", no_show)
    s: dict = {}
    specs.plan_change(s, "r", "openspec/changes/x", change_ticket=given)
    assert [c[1] for c in env.calls] == ["Change x", "Plan: x"]
    assert not any(given in c for c in env.calls)
    assert s["specs"][KEY]["change_ticket"] == "x-c" and env[1][3] == "x-c"


def test_req250_record_from_earlier_version(env, monkeypatch):
    s = {"specs": {KEY: {"commit": "abcdef0123456789", "epic": "x-e"}}}
    monkeypatch.setattr("beads_orch.app.specs.changed_since", lambda ref, r: "diff")
    monkeypatch.setattr("beads_orch.adapters.specs.changed_since", lambda ref, r: "diff")
    monkeypatch.setattr("beads_orch.app.specs.issue", lambda db, i: {"status": "open"})
    monkeypatch.setattr("beads_orch.adapters.specs.issue", lambda db, i: {"status": "open"})
    specs.plan_change(s, "r", "openspec/changes/x")
    assert [c[1] for c in env.calls] == ["Replan: x"] and env[0][3] == "x-e"
    assert "change_ticket" not in s["specs"][KEY]
    assert not any(c[0] == "update" for c in env.calls)  # REQ-250 (c): no re-parenting


def test_req250_legacy_record_adopts_an_existing_open_replan_child(env, monkeypatch):
    s = {"specs": {KEY: {"commit": "abcdef0123456789", "epic": "x-e"}}}
    monkeypatch.setattr("beads_orch.app.specs.changed_since", lambda ref, r: "diff")
    monkeypatch.setattr("beads_orch.adapters.specs.changed_since", lambda ref, r: "diff")
    monkeypatch.setattr("beads_orch.app.specs.issue", lambda db, i: {"status": "open"})
    monkeypatch.setattr("beads_orch.adapters.specs.issue", lambda db, i: {"status": "open"})
    env.existing = [
        {"id": "x-e.1", "title": "Replan: x", "status": "open", "labels": ["role:plan"]}
    ]
    assert specs.plan_change(s, "r", "openspec/changes/x") == "x-e.1"
    assert env.calls == [] and s["specs"][KEY]["open_plan"] == "x-e.1"
    assert "change_ticket" not in s["specs"][KEY]


@pytest.mark.parametrize(
    ("listing", "expected"),
    [(("openspec",), "openspec"), ((".specify",), "speckit"), ((), None)],
)
def test_repo_format(env, monkeypatch, listing, expected):
    monkeypatch.setattr("beads_orch.adapters.specs.git", fake_git(listing=listing))
    assert adapters_specs.repo_format("r") == expected


def test_req244_d_free_text_plan_creates_no_change_ticket(monkeypatch, capsys):
    created = []

    def bd_create(db, title, desc, labels, prio, **kw):
        created.append((db, title, desc, labels, prio, kw))
        return "t-9"

    def no_plan_change(*a, **kw):
        raise AssertionError("plan_change called")

    monkeypatch.setattr("beads_orch.app.cli.questions.bd_create", bd_create)
    monkeypatch.setattr("beads_orch.app.cli.work.bd_create", bd_create)
    monkeypatch.setattr("beads_orch.app.specs.plan_change", no_plan_change)
    monkeypatch.setattr(app_cli_main.C, "repos", {"r": {}}, raising=False)
    monkeypatch.setattr(app_cli_main.C, "system", "r", raising=False)
    monkeypatch.setattr("beads_orch.app.cli.work.is_system_level", lambda db: False)
    args = SimpleNamespace(file=None, text="Add an export", repo="r", spec=None, change=None)
    work.cmd_plan(args)
    assert [c[:5] for c in created] == [
        ("r", "Plan: Add an export", "Add an export", ["role:plan"], 1)
    ]
    assert created[0][5].get("parent") is None  # top level, no change ticket
    assert capsys.readouterr().out.strip() == "t-9"


def test_unrecorded_change_epic_is_adopted_after_a_crash(env):
    env.existing = [
        {
            "id": "x-c0",
            "title": "Change x",
            "issue_type": "epic",
            "status": "closed",
            "labels": ["change:x"],
        },
        {
            "id": "x-c",
            "title": "Change x",
            "issue_type": "epic",
            "status": "open",
            "labels": ["change:x"],
        },
    ]
    s: dict = {}
    specs.plan_change(s, "r", "openspec/changes/x")
    assert [c[1] for c in env.calls] == ["Plan: x"]
    assert s["specs"][KEY]["change_ticket"] == s["specs"][KEY]["epic"] == "x-c"


def test_unrecorded_open_plan_ticket_is_adopted_but_a_closed_one_is_not(env):
    plan = {"id": "x-c.1", "title": "Plan: x", "status": "open", "labels": ["role:plan"]}
    epic = {
        "id": "x-c",
        "title": "Change x",
        "issue_type": "epic",
        "status": "open",
        "labels": ["change:x"],
    }
    env.existing = [epic, {**plan, "id": "x-c.0", "status": "closed"}, plan]
    s: dict = {}
    assert specs.plan_change(s, "r", "openspec/changes/x") == "x-c.1"
    assert env.calls == [] and s["specs"][KEY]["open_plan"] == "x-c.1"
    env.existing = [epic, {**plan, "status": "closed"}]
    assert specs.plan_change({}, "r", "openspec/changes/x") == "t-1"


def test_new_change_reusing_an_archived_name_starts_a_fresh_record(env):
    old = {
        "done": True,
        "epic": "wi027",
        "commit": "abcdef0123456789",
        "archive_ticket": "wi027.15",
        "tickets": {"wi027.3": ["1.1"], "wi027.4": ["2.1"]},
    }
    s = {"specs": {"r:openspec/changes/x": old}}
    assert specs.plan_change(s, "r", "openspec/changes/x") == "t-1"
    fresh = s["specs"]["r:openspec/changes/x"]
    assert not fresh.get("done") and fresh["epic"] == "x-c" and not fresh.get("tickets")
    assert env[0][0].startswith("Change x") and env[1][0].startswith("Plan: x")
    assert list(s["specs"]) == ["r:openspec/changes/x"]  # the old record is dropped, no ghost


def test_new_change_reusing_an_archived_name_is_in_flight_and_planned_against_new_tasks(
    env, monkeypatch
):
    logs: list[str] = []
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", logs.append)
    key = "r:openspec/changes/x"
    old = {
        "done": True,
        "epic": "wi027",
        "commit": "abcdef0123456789",
        "archive_ticket": "wi027.15",
        "tickets": {"wi027.3": ["1.1"], "wi027.4": ["2.1"]},
    }
    s = {"specs": {key: old}}
    specs.plan_change(s, "r", "openspec/changes/x")  # the real code writes the fresh record
    entry = stored(PipelineRunRecord(db="r"))
    entry["in_flight"] = [
        {"name": "x", "key": key, "change_ticket": "x-c", "plan": "t-1", "run": "b" * 12}
    ]
    rec = runs({"pipeline": {"r": entry}, **s}).run("pipeline", "r")
    kept = pipeline._prune_in_flight(s, "r", rec, read_tickets=False)
    assert [i.key for i in kept.in_flight] == [key]
    assert not any("no longer in flight" in line for line in logs)
    ref = adapters_specs.Ref("r", "openspec/changes/x")
    gap = specs.coverage(ref, "r", {}, s, {}, view=("openspec", {"1.1": "a", "3.1": "b"}))
    assert gap.missing == ["1.1", "3.1"]  # the old record's tickets cover nothing


def test_last_line_prefers_stderr_over_stdout():
    assert agents._last_line("progress\n", "Failed to authenticate. API Error: 403\n") == (
        "Failed to authenticate. API Error: 403"
    )


def test_last_line_falls_back_to_stdout_skipping_blank_lines():
    assert agents._last_line("a\nb\n\n", "") == "b"


def test_last_line_none_when_both_streams_are_empty():
    assert agents._last_line("", None) is None


def test_last_line_is_capped_at_200_characters():
    assert len(agents._last_line("", "x" * 500)) == 200


def test_last_line_replaces_non_printable_characters():
    assert agents._last_line("", "bad\x1b[0m line\n") == "bad?[0m line"


def _agent_run(stdout="", stderr="", timed_out=False):
    return {
        "res": None,
        "returncode": 1,
        "exc": None,
        "timed_out": timed_out,
        "stdout": stdout,
        "stderr": stderr,
        "seconds": 1.0,
        "result_error": None,
    }


@pytest.mark.parametrize(
    ("run", "detail"),
    [
        (_agent_run(stderr="boom: API Error 403\n"), "no result file: boom: API Error 403"),
        (_agent_run(), "no result file"),
    ],
)
def test_classify_run_agent_detail_names_last_output_line(monkeypatch, run, detail):
    logged = []
    monkeypatch.setattr(agents, "log", logged.append)
    monkeypatch.setattr(agents, "C", SimpleNamespace(general={}))
    monkeypatch.setattr(agents, "_safe_classify", lambda *a: None)
    monkeypatch.setattr(agents, "classify_agent", lambda *a, **k: "agent")
    monkeypatch.setattr(
        agents, "question_repo", lambda: SimpleNamespace(questions=lambda db, tid: [])
    )
    kind, failure, got = agents._classify_run("db", "t-1", "/w", None, run)
    assert (kind, failure, got) == ("agent", None, detail)
    assert logged == [f"t-1: agent \u2014 {detail}"]


def _plan_run(monkeypatch, kind_name, outcomes):
    """Drive `_process_meta` over `outcomes` (one `(ok, res, meta)` per agent run)."""
    import contextlib

    calls: list = []
    monkeypatch.setattr(C, "general", {"max_attempts": 2}, raising=False)
    monkeypatch.setattr(C, "snap", "/snap", raising=False)
    monkeypatch.setattr(C, "tools", {"ta": {"cmd": ["x"]}}, raising=False)
    for name in ("needs_human", "set_status", "log"):
        patch_kinds(monkeypatch, name, lambda *a, _n=name, **k: calls.append((_n, *a[2:])))
    monkeypatch.setattr(kinds_plan, "_choose_for", lambda *a, **k: "ta")
    monkeypatch.setattr(kinds_plan, "meta_prompt_parts", lambda *a, **k: [])
    monkeypatch.setattr(kinds_plan, "_fit", lambda *a, **k: SimpleNamespace(parts=[]))
    monkeypatch.setattr(kinds_plan, "_refused_over", lambda *a, **k: False)
    monkeypatch.setattr(kinds_plan, "_prompt_info", lambda *a, **k: {})
    monkeypatch.setattr(kinds_plan, "_questions", lambda: SimpleNamespace(open_for=lambda d, t: []))
    monkeypatch.setattr(kinds_plan, "claimed", lambda db, tid: True, raising=False)
    monkeypatch.setattr(kinds_plan, "all_issues", lambda db: [])
    monkeypatch.setattr(kinds_plan, "_change_epic", lambda *a, **k: "")
    monkeypatch.setattr(kinds_plan, "_drop_inherited_labels", lambda *a, **k: None)
    monkeypatch.setattr(kinds_plan, "handle_unavailable", lambda *a, **k: False)
    monkeypatch.setattr(kinds_plan, "keep_replanned", lambda *a, **k: None)
    monkeypatch.setattr(kinds_plan, "ticket_base", lambda *a, **k: "develop")
    monkeypatch.setattr(kinds_plan, "all_dbs", lambda: [], raising=False)
    monkeypatch.setattr(kinds_plan, "result_path", lambda snap: "/snap/r.json")
    monkeypatch.setattr("beads_orch.adapters.specs.spec_ref", lambda *a, **k: None)
    monkeypatch.setattr(kinds_plan, "snapshot_lease", lambda dbs: contextlib.nullcontext("/snap"))
    runs_left = iter(outcomes)
    monkeypatch.setattr(kinds_plan, "run_agent", lambda *a, **k: next(runs_left))
    s: dict = {"tickets": {"x:t1": {"history": [], "branch": "feature/x", "attempts": 0}}}
    kind_fn = kinds_plan.process_plan if kind_name == "plan" else kinds_plan.process_replan
    rc = {"kind": kind_name, "tools": ["ta"]}
    return calls, s, lambda: kind_fn("x", {"id": "t1"}, "planner", rc, s)


NO_RESULT = (False, None, {"kind": "agent", "tool": "ta", "detail": "boom",
                            })  # fmt: skip


@pytest.mark.parametrize("kind_name", ["plan", "replan"])
def test_plan_run_without_result_file_is_retried_then_needs_human(monkeypatch, kind_name):
    calls, s, run = _plan_run(monkeypatch, kind_name, [NO_RESULT, NO_RESULT])
    run()
    assert [c for c in calls if c[0] == "needs_human"] == []  # the first run is retried
    assert s["tickets"]["x:t1"]["attempts"] == 1
    run()
    cause = [c[1] for c in calls if c[0] == "needs_human"]
    assert cause == [f"{kind_name} failed: no result file: boom"]


def test_plan_failed_with_summary_goes_to_needs_human_at_once(monkeypatch):
    failed = (
        False,
        {"status": "failed", "summary": "cannot plan"},
        {"kind": "agent", "tool": "ta"},
    )
    calls, s, run = _plan_run(monkeypatch, "plan", [failed])
    run()
    assert [c[1] for c in calls if c[0] == "needs_human"] == ["plan failed: cannot plan"]


def test_plan_unfinished_timeout_keeps_the_run_detail_in_the_cause(monkeypatch):
    timeout = (False, None, {"kind": "unfinished", "tool": "ta", "detail": "timed out, worktree changed"})  # fmt: skip
    calls, s, run = _plan_run(monkeypatch, "plan", [timeout, timeout])
    run()
    run()
    cause = [c[1] for c in calls if c[0] == "needs_human"]
    assert cause == ["plan failed: no result file: timed out, worktree changed"]


def test_plan_failed_with_summary_does_not_count_an_attempt(monkeypatch):
    failed = (
        False,
        {"status": "failed", "summary": "cannot plan"},
        {"kind": "agent", "tool": "ta"},
    )
    calls, s, run = _plan_run(monkeypatch, "plan", [failed])
    run()
    assert s["tickets"]["x:t1"]["attempts"] == 0


def test_plan_empty_result_object_is_not_a_missing_file(monkeypatch):
    calls, s, run = _plan_run(monkeypatch, "plan", [(False, {}, {"kind": "agent", "tool": "ta"})])
    run()
    assert [c[1] for c in calls if c[0] == "needs_human"] == ["plan failed: -"]


def test_last_line_skips_trailing_blank_and_whitespace_only_lines_of_stderr():
    stderr = "first\nreal error\n\n   \n\t\n \n"
    assert agents._last_line("out\n", stderr) == "real error"


@pytest.mark.parametrize("stderr", ["", None, "   \n\t\n  ", "\n\n"])
def test_last_line_falls_back_to_stdout_when_stderr_has_no_text(stderr):
    assert agents._last_line("a\nlast out\n\n", stderr) == "last out"


def test_last_line_is_none_when_both_streams_are_only_whitespace():
    assert agents._last_line(" \n\t", "  \n\n") is None


@pytest.mark.parametrize(
    ("stderr", "want"),
    [
        ("\x1b[31mred\x1b[0m", "?[31mred?[0m"),
        ("x\x00y\x07z\x7f", "x?y?z?"),
        ("tab\there", "tab?here"),
    ],
)
def test_last_line_turns_escapes_and_control_characters_into_question_marks(stderr, want):
    got = agents._last_line("", stderr)
    assert got == want
    assert got.isprintable() and "\x1b" not in got and "\n" not in got


def test_last_line_handles_crlf_line_endings():
    assert agents._last_line("", "one\r\ntwo\r\n\r\n") == "two"
    assert agents._last_line("out1\r\nout2\r\n", "\r\n") == "out2"


def test_last_line_is_one_capped_printable_line_for_hostile_input():
    hostile = "ok\n" + ("\x1b[1m\r" + "y" * 300 + "\n") * 3
    got = agents._last_line("", hostile)
    assert len(got) == 200
    assert got.isprintable() and "\n" not in got and "\r" not in got


def test_last_line_stream_choice_is_deterministic():
    results = {agents._last_line("out\n", "err\n") for _ in range(5)}
    assert results == {"err"}
    assert agents._last_line("out\n", "") == "out"


@pytest.mark.parametrize("kind_name", ["plan", "replan"])
def test_plan_cause_after_budget_names_the_line_and_never_ends_in_a_dash(monkeypatch, kind_name):
    bare = (False, None, {"kind": "agent", "tool": "ta"})
    calls, s, run = _plan_run(monkeypatch, kind_name, [bare, bare])
    run()
    run()
    cause = [c[1] for c in calls if c[0] == "needs_human"]
    assert cause == [f"{kind_name} failed: no result file"]
    assert not cause[0].endswith("-")


def test_plan_failed_without_summary_keeps_result_error_and_counts_no_attempt(monkeypatch):
    failed = (
        False,
        {"status": "failed"},
        {"kind": "agent", "tool": "ta", "result_error": "result file is not valid JSON"},
    )
    calls, s, run = _plan_run(monkeypatch, "plan", [failed])
    run()
    assert [c[1] for c in calls if c[0] == "needs_human"] == [
        "plan failed: result file is not valid JSON"
    ]
    assert s["tickets"]["x:t1"]["attempts"] == 0


def test_plan_with_one_attempt_goes_to_needs_human_at_the_first_no_result_run(monkeypatch):
    calls, s, run = _plan_run(monkeypatch, "plan", [NO_RESULT])
    monkeypatch.setattr(C, "general", {"max_attempts": 1}, raising=False)
    run()
    assert [c[1] for c in calls if c[0] == "needs_human"] == ["plan failed: no result file: boom"]
    assert s["tickets"]["x:t1"]["attempts"] == 1


@pytest.mark.parametrize("stderr", ["a\rb", "a\x0bb", "a\x0cb", "a\x85b", "a\u2028b"])
def test_last_line_embedded_line_breaks_leave_one_clean_line(stderr):
    # str.splitlines() treats these as line breaks, so the last segment is the line.
    assert agents._last_line("", stderr) == "b"
