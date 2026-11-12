from __future__ import annotations

import subprocess
import time
from types import SimpleNamespace

import pytest

from beads_orch.adapters import specs as adapters_specs
from beads_orch.adapters.beads import bd as beads
from beads_orch.adapters.specs import (
    TasksLineError,
    parse_tasks_line,
    quote_line,
    recorded_tasks,
    tasks_line,
)
from beads_orch.app import gitops, specs
from beads_orch.app import merge as app_merge
from beads_orch.app import propagation as flag_worker
from beads_orch.core.units import ChangeRecord, UnitKind, UnitRef
from beads_orch.platform.config import C as config_C
from beads_orch.services import propagation as carry_policy
from beads_orch.store.changes import changes as change_repo
from tests.linearity import assert_linear

OS = {"1.1", "1.2", "2.3"}


def _rec(**fields):
    """A change record of the folder `db:openspec/changes/x`."""
    return ChangeRecord(UnitRef(UnitKind.CHANGE, "db", "openspec/changes/x"), **fields)


@pytest.mark.parametrize(
    ("value", "known", "expected"),
    [
        ("1.1", OS, ["1.1"]),
        ("1.1,1.2", OS, ["1.1", "1.2"]),
        ("1.1 , 2.3", OS, ["1.1", "2.3"]),
        ("1.1, 1.1", OS, ["1.1"]),
        ("T012, T013", {"T012", "T013"}, ["T012", "T013"]),
        ("none", OS, []),
        ("none (architect-added; defines the schema)", OS, []),
    ],
)
def test_parse_ok(value, known, expected):
    assert parse_tasks_line(value, known) == expected


@pytest.mark.parametrize(
    "value", ["1.1 and parts of 2", "1.1;1.2", "see above", "none architect", "1.1,", ""]
)
def test_parse_rejected(value):
    with pytest.raises(TasksLineError):
        parse_tasks_line(value, OS)


def test_unknown_id_is_named():
    with pytest.raises(TasksLineError, match="7.3"):
        parse_tasks_line("7.3", OS)


def test_parse_is_linear_and_quotes_safely():
    def run(line):
        with pytest.raises(TasksLineError) as e:
            parse_tasks_line(line, OS)
        return str(e.value)

    msg = assert_linear(run, lambda n: "1.1 " * n + "\x1b[2J", 1_000, 100_000)
    assert "\x1b" not in msg


def test_quote_line():
    q = quote_line("a\x1bb\n" + "x" * 500)
    assert len(q) == 200
    assert "\x1b" not in q
    assert "\n" not in q


def test_tasks_line():
    assert tasks_line("Goal: x\nSpec tasks: 1.1, 1.2\nTEST: true") == "1.1, 1.2"
    assert tasks_line("Goal: x") is None


def test_recorded_tasks():
    rec = _rec(tickets={"x.1": ["1.1", "(follow-up", "IGNORE-PREVIOUS"]})
    assert recorded_tasks(rec, {"1.1"}) == {"x.1": ["1.1"]}
    assert recorded_tasks(_rec(), {"1.1"}) == {}


def test_ticket_tasks(monkeypatch):
    desc = {"description": "Spec tasks: none (architect-added; defines)"}
    monkeypatch.setattr("beads_orch.app.specs.issue", lambda db, tid: desc)
    monkeypatch.setattr("beads_orch.adapters.specs.issue", lambda db, tid: desc)
    assert adapters_specs.ticket_tasks("db", "x.1", {"1.1"}) == []
    desc = {"description": "Spec tasks: 1.1, junk 1.2"}
    assert adapters_specs.ticket_tasks("db", "x.1", {"1.1"}) == ["1.1"]
    assert adapters_specs.ticket_tasks("db", "x.1", {"1.1"}) == ["1.1"]
    monkeypatch.setattr("beads_orch.app.specs.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.adapters.specs.issue", lambda db, tid: {})
    assert adapters_specs.ticket_tasks("db", "x.1", {"1.1"}) == []


REF = adapters_specs.Ref("r", "openspec/changes/mine")


def _stub(monkeypatch, issues):
    logs = []
    calls = []

    def fake_issue(db, tid):
        calls.append(tid)
        i = issues[tid]
        if isinstance(i, Exception):
            raise i
        return i

    monkeypatch.setattr("beads_orch.app.specs.issue", fake_issue)
    monkeypatch.setattr("beads_orch.adapters.specs.issue", fake_issue)
    monkeypatch.setattr("beads_orch.app.specs.log", logs.append)
    monkeypatch.setattr("beads_orch.adapters.specs.log", logs.append)
    return logs, calls


def test_clean_ids_drops_and_logs(monkeypatch):
    logs, _ = _stub(monkeypatch, {})
    bad = ["--help", "--db=/tmp/x", 7, {"id": "x"}, "a b", "a,b", ""]
    assert adapters_specs.clean_ids([*bad, "x-1", "x-1"]) == ["x-1"]
    assert logs == [f"created entry {x!r} ignored: not a ticket id" for x in bad]


def test_accepted_issues_accepts(monkeypatch):
    s = {"specs": {REF.key: {"tickets": {"a": []}, "epic": "e"}}}
    iss = {
        "a": {"id": "a", "status": "open", "labels": ["change:mine"]},
        "b": {"id": "b", "status": "open"},
    }
    logs, _ = _stub(monkeypatch, iss)
    assert specs.accepted_issues(s, REF, "db", ["a", "b"]) == iss
    assert logs == []


@pytest.mark.parametrize(
    ("i", "reason"),
    [
        (RuntimeError("boom"), "show failed"),
        ({"id": "long-abc", "status": "open"}, "resolves to long-abc"),
        ({"id": "a", "status": "closed"}, "closed"),
        ({"id": "a", "status": "open", "labels": ["change:other"]}, "labelled change:other"),
        (
            {"id": "a", "status": "open", "labels": ["change:mine", "change:other"]},
            "labelled change:other",
        ),
    ],
)
def test_accepted_issues_rejects_issue(monkeypatch, i, reason):
    logs, _ = _stub(monkeypatch, {"a": i})
    assert specs.accepted_issues({}, REF, "db", ["a"]) == {}
    assert logs == [f"{REF.key}: created id 'a' not accepted: {reason}"]


@pytest.mark.parametrize(
    "rec",
    [{"tickets": {"a": ["1.1"]}}, {"epic": "a"}, {"archive_ticket": "a"}],
    ids=["ticket", "epic", "archive"],
)
def test_accepted_issues_rejects_other_folder(monkeypatch, rec):
    logs, _ = _stub(monkeypatch, {"a": {"id": "a", "status": "open"}})
    s = {"specs": {"r:openspec/changes/other": rec}}
    assert specs.accepted_issues(s, REF, "db", ["a"]) == {}
    assert logs == [
        f"{REF.key}: created id 'a' not accepted: recorded for r:openspec/changes/other"
    ]


def test_accepted_issues_skips_dropped_entries(monkeypatch):
    logs, calls = _stub(monkeypatch, {"ok": {"id": "ok", "status": "open"}})
    assert list(specs.accepted_issues({}, REF, "db", ["--x", "ok", "a b"])) == ["ok"]
    assert calls == ["ok"]


# ------------------------------------------------------------------ coverage


TASKS = {"1.1": "A", "2.1": "B"}


@pytest.fixture
def folder(monkeypatch):
    ref = adapters_specs.Ref("db", "openspec/changes/x")
    monkeypatch.setattr("beads_orch.app.specs.tasks_of", lambda _f: TASKS)
    monkeypatch.setattr("beads_orch.adapters.specs.tasks_of", lambda _f: TASKS)
    monkeypatch.setattr("beads_orch.app.specs.snapshot_dir", lambda _r: None)
    monkeypatch.setattr("beads_orch.adapters.specs.snapshot_dir", lambda _r: None)
    monkeypatch.setattr("beads_orch.app.specs.record", lambda _s, _r: None)
    return ref


def ticket(desc, *labels, kind="task"):
    return {"description": desc, "labels": list(labels), "issue_type": kind}


def test_unworked_ticket_does_not_cover(folder):
    acc = {"x.1": ticket("Spec tasks: 1.1", "role:impl-simple"), "x.2": ticket("Spec tasks: 2.1")}
    gap = specs.coverage(folder, "db", {"spec_tasks_covered": ["2.1"]}, {}, acc)
    assert gap.missing == ["2.1"] and gap.claims == ["2.1"] and gap.bad == []
    assert gap


def test_human_task_covers(folder):
    acc = {"x.1": ticket("Spec tasks: 1.1, 2.1", "human-task")}
    assert not specs.coverage(folder, "db", {}, {}, acc)


def test_other_repo_has_no_gap(folder):
    assert not specs.coverage(folder, "other", {}, {}, {})


def test_prose_line_and_epic_line_are_bad(folder):
    acc = {
        "x.1": ticket("Spec tasks: all of them", "role:impl-simple"),
        "x": ticket("Spec tasks: 1.1", kind="epic"),
    }
    gap = specs.coverage(folder, "db", {"spec_tasks_skipped": ["1.1", "2.1"]}, {}, acc)
    assert [b[0] for b in gap.bad] == ["x.1", "x"] and gap.missing == []
    assert gap.bad[0][1] == "all of them" and "epic" in gap.bad[1][2]
    assert gap


@pytest.mark.parametrize(
    "line",
    [
        "none (workflow follow-up of tasks.md)",
        "none (Workflow follow-up)",
        "none (workflow followups)",
    ],
)
@pytest.mark.req("REQ-328")
def test_req328_follow_up_ticket_is_bad(folder, line):
    gap = specs.coverage(folder, "db", {}, {}, {"x.1": ticket(f"Spec tasks: {line}", "human-task")})
    assert gap.bad == [("x.1", line, adapters_specs.FOLLOW_UP_BAD)]


@pytest.mark.req("REQ-328")
def test_req328_other_none_reason_is_not_bad(folder):
    gap = specs.coverage(
        folder,
        "db",
        {},
        {},
        {"x.1": ticket("Spec tasks: none (architect-added; defines the schema)", "human-task")},
    )
    assert gap.bad == []


@pytest.mark.req("REQ-328")
def test_req328_epic_check_comes_before_follow_up_check(folder):
    acc = {"x": ticket("Spec tasks: none (workflow follow-up)", kind="epic")}
    gap = specs.coverage(folder, "db", {}, {}, acc)
    assert [b[0] for b in gap.bad] == ["x"]
    assert gap.bad[0][2] == "an epic gets no Spec tasks line"


@pytest.mark.req("REQ-328")
def test_req328_words_outside_the_spec_tasks_reason_are_not_bad(folder):
    desc = "Workflow follow-up notes\n\nSpec tasks: 2.1\n\nThis is not the workflow follow-up."
    acc = {
        "x.1": {**ticket(desc, "role:impl-simple"), "title": "Workflow follow-up"},
        "x.2": ticket("Spec tasks: 1.1", "human-task"),
    }
    gap = specs.coverage(folder, "db", {}, {}, acc)
    assert gap.bad == [] and gap.missing == []


@pytest.mark.parametrize(
    "reason",
    [
        "workflow follow-up\x1b[31m\u2028" + "x" * 5000,
        "\u2028\x1b[31m workflow follow-up " + "x" * 5000,
    ],
)
@pytest.mark.req("REQ-328")
def test_req328_hostile_reason_is_quoted_and_state_untouched(folder, reason):
    s: dict = {}
    acc = {"x.1": ticket(f"Spec tasks: none ({reason})", "human-task")}
    gap = specs.coverage(folder, "db", {}, s, acc)
    assert len(gap.bad) == 1
    tid, quoted, why = gap.bad[0]
    assert tid == "x.1" and why == adapters_specs.FOLLOW_UP_BAD
    assert len(quoted) <= 200 and all(c.isprintable() for c in quoted)
    assert quoted == adapters_specs.quote_line(f"none ({reason})")
    assert s == {}


@pytest.mark.parametrize("line", ["none (workflowfollow-up)", "none (follow-up of 3.2)", "none"])
@pytest.mark.req("REQ-328")
def test_req328_near_misses_stay_accepted(folder, line):
    gap = specs.coverage(folder, "db", {}, {}, {"x.1": ticket(f"Spec tasks: {line}", "human-task")})
    assert gap.bad == []


@pytest.mark.req("REQ-328")
def test_req328_long_adversarial_reason_is_linear(folder):
    line = "none (" + "workflow-follow" * (100000 // 15) + ")"
    acc = {"x.1": ticket(f"Spec tasks: {line}", "human-task")}
    start = time.perf_counter()
    gap = specs.coverage(folder, "db", {}, {}, acc)
    assert time.perf_counter() - start < 1
    assert gap.bad == []


def test_unchanged_delta_with_recorded_ticket_has_no_gap(folder, monkeypatch):
    rec = _rec(tasks=TASKS, tickets={"x.1": ["1.1", "2.1"]}, commit="c")
    monkeypatch.setattr("beads_orch.app.specs.record", lambda _s, _r: rec)
    assert not specs.coverage(folder, "db", {}, {}, {})


def test_changed_task_needs_a_new_ticket_in_a_delta(folder, monkeypatch):
    rec = _rec(tasks={"1.1": "A", "2.1": "old"}, tickets={"x.1": ["1.1", "2.1"]}, commit="c")
    monkeypatch.setattr("beads_orch.app.specs.record", lambda _s, _r: rec)
    assert specs.coverage(folder, "db", {}, {}, {}).missing == ["2.1"]


def test_removed_task_needs_withdrawal(folder, monkeypatch):
    rec = _rec(tasks={**TASKS, "3.1": "C"}, commit="c")
    monkeypatch.setattr("beads_orch.app.specs.record", lambda _s, _r: rec)
    assert specs.coverage(folder, "db", {}, {}, {}).missing == ["3.1"]
    assert not specs.coverage(folder, "db", {"spec_tasks_withdrawn": ["3.1"]}, {}, {})


@pytest.mark.parametrize(
    ("fmt", "path", "text", "expected"),
    [
        (
            "openspec",
            "openspec/changes/add-json-export",
            "# Proposal: Export as JSON\n",
            "add-json-export: Export as JSON",
        ),
        (
            "speckit",
            "specs/003-account-deletion",
            "# Feature Specification: Account deletion\n",
            "003-account-deletion: Account deletion",
        ),
        ("openspec", "openspec/changes/plan-integrity", "# Change\n", "plan-integrity"),
        ("openspec", "openspec/changes/plan-integrity", "no heading\n", "plan-integrity"),
        ("openspec", "openspec/changes/plan-integrity", "# PROPOSAL\n", "plan-integrity"),
    ],
)
def test_title_of_uses_folder_name(monkeypatch, fmt, path, text, expected):
    class Out:
        stdout = text

    monkeypatch.setattr("beads_orch.app.specs.format_on_base", lambda ref: fmt)
    monkeypatch.setattr("beads_orch.adapters.specs.format_on_base", lambda ref: fmt)
    monkeypatch.setattr("beads_orch.app.specs.base_of", lambda repo: "develop")
    monkeypatch.setattr("beads_orch.adapters.specs.base_of", lambda repo: "develop")
    monkeypatch.setattr("beads_orch.adapters.specs.repo_path", lambda repo: ".")
    monkeypatch.setattr("beads_orch.adapters.specs.git", lambda *a, **k: Out())
    assert adapters_specs.title_of(adapters_specs.Ref("r", path)) == expected


@pytest.mark.parametrize(
    ("path", "label"),
    [
        ("openspec/changes/plan-integrity", "change:plan-integrity"),
        ("specs/003-account-deletion", "change:003-account-deletion"),
        ("openspec/changes/a b", None),
        ("openspec/changes/a,b", None),
        ("openspec/changes/a\tb", None),
        ("openspec/changes/a\x1bb", None),
        ("openspec/changes/a b", None),
        ("", None),
    ],
)
def test_change_label(path, label):
    assert adapters_specs.change_label(adapters_specs.Ref("r", path)) == label


def test_label_change_labels_and_links_epics_and_logs_failures(monkeypatch):
    logs: list[str] = []
    added: list[tuple] = []
    deps: list[tuple] = []

    def label_add(db, tid, lb):
        if tid == "bad":
            raise RuntimeError("boom")
        added.append((db, tid, lb))

    def dep_add(db, blocked, blocker, dep_type=None):
        if blocked == "e2":
            raise RuntimeError("nope")
        deps.append((db, blocked, blocker, dep_type))

    monkeypatch.setattr("beads_orch.adapters.specs.label_add", label_add)
    monkeypatch.setattr("beads_orch.adapters.specs.dep_add", dep_add)
    monkeypatch.setattr("beads_orch.app.specs.log", logs.append)
    monkeypatch.setattr("beads_orch.adapters.specs.log", logs.append)
    issues = {
        "p": {"id": "p", "issue_type": "task"},
        "e": {"id": "e", "issue_type": "epic"},
        "e2": {"id": "e2", "issue_type": "epic"},
        "bad": {"id": "bad", "issue_type": "epic"},
    }
    adapters_specs.label_change("db", "change:x", issues, plan_tid="p")
    assert added == [("db", t, "change:x") for t in ("p", "e", "e2")]
    assert deps == [("db", "e", "p", "related"), ("db", "bad", "p", "related")]
    assert logs == [
        "e2: could not add related link to p: nope",
        "bad: could not add label change:x: boom",
    ]
    added.clear()
    deps.clear()
    adapters_specs.label_change("db", "change:x", issues)
    assert len(added) == 3 and deps == []


def _plan(monkeypatch, s, *, key_on):
    monkeypatch.setattr("beads_orch.app.specs.snapshot_dir", lambda ref: None)
    monkeypatch.setattr("beads_orch.adapters.specs.snapshot_dir", lambda ref: None)
    monkeypatch.setattr("beads_orch.app.specs.format_of_folder", lambda d: "openspec")
    monkeypatch.setattr("beads_orch.adapters.specs.format_of_folder", lambda d: "openspec")
    monkeypatch.setattr("beads_orch.app.specs.tasks_of", lambda d: {})
    monkeypatch.setattr("beads_orch.adapters.specs.tasks_of", lambda d: {})
    monkeypatch.setattr("beads_orch.app.specs.base_commit", lambda repo: "c0ffee")
    monkeypatch.setattr("beads_orch.adapters.specs.base_commit", lambda repo: "c0ffee")
    monkeypatch.setattr("beads_orch.app.specs.integration_branches", lambda db: key_on)
    ref = adapters_specs.Ref("db", "openspec/changes/x")
    specs.record_plan(s, ref, "db", "p", {})
    return s["specs"][ref.key]


def test_record_plan_new_record_marked_while_key_on(monkeypatch):
    assert _plan(monkeypatch, {}, key_on=True)["integration"] is True


def test_record_plan_open_record_keeps_base_when_key_turns_on(monkeypatch):
    s = {"specs": {"db:openspec/changes/x": {"tickets": {}}}}
    assert "integration" not in _plan(monkeypatch, s, key_on=True)


def test_record_plan_open_record_keeps_integration_when_key_turns_off(monkeypatch):
    s = {"specs": {"db:openspec/changes/x": {"tickets": {}, "integration": True}}}
    assert _plan(monkeypatch, s, key_on=False)["integration"] is True


def test_record_plan_finished_record_reset_when_key_off(monkeypatch):
    rec = {
        "tickets": {},
        "done": True,
        "integration": True,
        "integration_branch": "feature/x",
        "conflict": "c",
        "blocked": "b",
        "change_merge": "pending",
    }
    out = _plan(monkeypatch, {"specs": {"db:openspec/changes/x": rec}}, key_on=False)
    for k in ("integration", "integration_branch", "conflict", "blocked", "change_merge", "done"):
        assert k not in out


def test_revised_plan_of_a_done_record_reopens_it(monkeypatch):
    rec = {
        "tickets": {},
        "done": True,
        "integration_branch": "feature/x",
        "conflict": ["a.py"],
        "conflict_ticket": "db-9",
        "blocked": "b",
        "change_merge": "pending",
        "version": 4,
    }
    out = _plan(monkeypatch, {"specs": {"db:openspec/changes/x": rec}}, key_on=False)
    for k in ("done", "integration_branch", "conflict", "conflict_ticket", "blocked"):
        assert k not in out
    assert "change_merge" not in out
    assert out["version"] == 5


def test_record_plan_finished_record_marked_when_key_on(monkeypatch):
    s = {"specs": {"db:openspec/changes/x": {"tickets": {}, "done": True}}}
    out = _plan(monkeypatch, s, key_on=True)
    assert out["integration"] is True and "done" not in out


def _finishing(monkeypatch, rec):
    """sync_specs on one folder whose tickets, epic and archive ticket are all closed."""
    calls = []
    monkeypatch.setattr("beads_orch.app.specs._closed", lambda repo, tid: tid != "e")
    monkeypatch.setattr("beads_orch.app.specs._late_children", lambda repo, r, cache: [])
    monkeypatch.setattr("beads_orch.adapters.specs._late_children", lambda repo, r, cache: [])
    monkeypatch.setattr("beads_orch.app.specs.issue", lambda repo, tid: {"id": tid})
    monkeypatch.setattr("beads_orch.adapters.specs.issue", lambda repo, tid: {"id": tid})
    monkeypatch.setattr("beads_orch.app.specs.base_of", lambda repo: "develop")
    monkeypatch.setattr("beads_orch.adapters.specs.base_of", lambda repo: "develop")
    monkeypatch.setattr("beads_orch.app.specs.bd_close", lambda *a: calls.append(("close", a)))
    monkeypatch.setattr("beads_orch.app.specs.log", lambda m: None)
    monkeypatch.setattr("beads_orch.adapters.specs.log", lambda m: None)
    monkeypatch.setattr(
        gitops, "merge_or_hold", lambda repo, i, s: calls.append(("merge", i["id"]))
    )
    monkeypatch.setattr(gitops, "issue", lambda repo, tid: {"id": tid})
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda repo: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda repo: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda repo: "develop")
    monkeypatch.setattr(
        "beads_orch.app.gitops.vcs", lambda repo: SimpleNamespace(head=lambda rev: "c0")
    )
    monkeypatch.setattr(
        "beads_orch.adapters.git.ops.vcs", lambda repo: SimpleNamespace(head=lambda rev: "c0")
    )
    monkeypatch.setattr(
        "beads_orch.app.gitops.vcs", lambda repo: SimpleNamespace(head=lambda rev: "c0")
    )

    class Service:  # the epilogue of a change merge that is merged already
        def finish(self, unit, spec, commit):
            calls.append(("close", (unit.db, unit.key, spec.after.close_reason)))
            change_repo(s).put(change_repo(s).get("db", "openspec/changes/x").finished())
            return True

    monkeypatch.setattr(app_merge, "_service", lambda *a, **k: Service())
    rec = {"tickets": {"t1": []}, "epic": "e", "format": "openspec", "archive_ticket": "a", **rec}
    s = {"specs": {"db:openspec/changes/x": rec}, "index": {}, "tickets": {}}
    specs.sync_specs(s)
    return rec, s, calls


def test_open_plan_naming_a_closed_ticket_is_cleared_and_the_change_proceeds(monkeypatch):
    rec, _, calls = _finishing(monkeypatch, {"open_plan": "p3", "archive_ticket": "a"})
    assert "open_plan" not in rec and rec["done"] is True
    assert calls == [("close", ("db", "e", "Change archived; living specs updated"))]


def test_unrecorded_closed_archive_child_is_adopted_and_no_ticket_is_created(monkeypatch):
    def no_create(*a, **k):
        raise AssertionError("created a second archive ticket")

    monkeypatch.setattr("beads_orch.app.specs.bd_create", no_create)
    monkeypatch.setattr(
        "beads_orch.app.specs.all_issues",
        lambda repo: [
            {"id": "e.1", "title": "Other", "labels": ["role:worker"], "status": "closed"},
            {
                "id": "e.14",
                "title": "Archive OpenSpec change x",
                "labels": ["role:spec-archive"],
                "status": "closed",
            },
        ],
    )
    monkeypatch.setattr(
        "beads_orch.adapters.specs.all_issues",
        lambda repo: [
            {"id": "e.1", "title": "Other", "labels": ["role:worker"], "status": "closed"},
            {
                "id": "e.14",
                "title": "Archive OpenSpec change x",
                "labels": ["role:spec-archive"],
                "status": "closed",
            },
        ],
    )
    rec, _, calls = _finishing(monkeypatch, {"archive_ticket": None})
    assert rec["archive_ticket"] == "e.14" and rec["done"] is True
    assert calls == [("close", ("db", "e", "Change archived; living specs updated"))]


def test_open_plan_naming_an_open_ticket_still_blocks(monkeypatch):
    monkeypatch.setattr("beads_orch.app.specs._closed", lambda repo, tid: False)
    s = {"specs": {"db:p": {"tickets": ["t"], "open_plan": "p3"}}}
    specs.sync_specs(s)
    assert s["specs"]["db:p"]["open_plan"] == "p3"


def test_integration_record_without_a_branch_finishes_as_before(monkeypatch):
    rec, _, calls = _finishing(monkeypatch, {"integration": True})
    assert rec["done"] is True
    assert calls == [("close", ("db", "e", "Change archived; living specs updated"))]


def test_finished_integration_change_starts_the_change_merge(monkeypatch):
    rec, s, calls = _finishing(
        monkeypatch, {"integration": True, "integration_branch": "feature/x"}
    )
    assert rec["change_merge"] == "pending" and "done" not in rec
    assert s["tickets"]["db:e"]["branch"] == "feature/x"
    assert calls == [("merge", "e")]


def test_speckit_integration_change_starts_the_change_merge(monkeypatch):
    rec, _, calls = _finishing(
        monkeypatch,
        {"format": "speckit", "integration": True, "integration_branch": "feature/x"},
    )
    assert rec["change_merge"] == "pending" and calls == [("merge", "e")]


def test_pending_change_merge_does_nothing(monkeypatch):
    rec, _, calls = _finishing(
        monkeypatch, {"integration_branch": "feature/x", "change_merge": "pending"}
    )
    assert "done" not in rec and calls == []


def test_merged_change_is_left_to_resume_all(monkeypatch):
    # the epilogue of a merged change is `app.merge.resume_all`'s (REQ-656), never sync_specs'
    rec, _, calls = _finishing(
        monkeypatch, {"integration_branch": "feature/x", "change_merge": "merged"}
    )
    assert "done" not in rec and calls == []


def _group_env(monkeypatch, result):
    calls = []

    def fake_all_issues(db):
        calls.append(db)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(config_C, "repos", {"r": {}, "q": {}}, raising=False)
    monkeypatch.setattr("beads_orch.app.specs.all_issues", fake_all_issues)
    monkeypatch.setattr("beads_orch.adapters.specs.all_issues", fake_all_issues)
    return calls


def test_change_group_hierarchical_id_is_its_root(monkeypatch):
    calls = _group_env(monkeypatch, [{"id": "r-1", "parent": "x"}])
    assert adapters_specs.change_group("r", "r-1.2.3", {}, {}) == "r-1"
    assert calls == []


def test_change_group_uses_parent_and_caches(monkeypatch):
    calls = _group_env(monkeypatch, [{"id": "r-9", "parent": "r-epic"}])
    cache: dict = {}
    assert adapters_specs.change_group("r", "r-9", cache, {}) == "r-epic"
    assert adapters_specs.change_group("r", "r-9", cache, {}) == "r-epic"
    assert calls == ["r"]


def test_req234_a_one_list_per_repo(monkeypatch):
    calls = _group_env(
        monkeypatch,
        [
            {"id": "r-1", "parent": "r-e1"},
            {"id": "r-2", "parent": "r-e1"},
            {"id": "r-3", "parent": "r-e2"},
            {"id": "q-1", "parent": "q-e"},
        ],
    )
    cache: dict = {}
    got = [
        adapters_specs.change_group(r, t, cache, {})
        for r, t in [("r", "r-1"), ("r", "r-2"), ("r", "r-3"), ("q", "q-1")]
    ]
    assert got == ["r-e1", "r-e1", "r-e2", "q-e"]
    assert calls == ["r", "q"]


@pytest.mark.parametrize("parent", [None, "-x", "bad id", 5, "missing"])
def test_change_group_unusable_parent_maps_to_itself(monkeypatch, parent):
    row = {"id": "r-9"} if parent == "missing" else {"id": "r-9", "parent": parent}
    _group_env(monkeypatch, [row])
    assert adapters_specs.change_group("r", "r-9", {}, {}) == "r-9"


def test_change_group_skips_non_dict_rows_and_unlisted_tickets(monkeypatch):
    _group_env(monkeypatch, ["junk", 5, {"id": 7, "parent": "r-e"}, {"id": "r-1", "parent": "r-e"}])
    cache: dict = {}
    assert adapters_specs.change_group("r", "r-1", cache, {}) == "r-e"
    assert adapters_specs.change_group("r", "r-2", cache, {}) == "r-2"


@pytest.mark.parametrize(
    "exc",
    [RuntimeError("x"), OSError("no bd"), ValueError("x"), subprocess.CalledProcessError(1, "bd")],
)
def test_change_group_bd_failure_maps_to_itself(monkeypatch, exc):
    calls = _group_env(monkeypatch, exc)
    cache: dict = {}
    assert adapters_specs.change_group("r", "r-9", cache, {}) == "r-9"
    assert adapters_specs.change_group("r", "r-8", cache, {}) == "r-8"
    assert calls == ["r"]


@pytest.mark.parametrize("repo,tid", [("other", "r-9"), ("r", "-x"), ("r", "a b")])
def test_change_group_unknown_repo_or_bad_id_makes_no_call(monkeypatch, repo, tid):
    calls = _group_env(monkeypatch, [{"id": "r-9", "parent": "r-epic"}])
    assert adapters_specs.change_group(repo, tid, {}, {}) == tid
    assert calls == []


def test_change_display():
    s = {"specs": {"r:openspec/changes/foo": {"epic": "r-1"}, 5: {}, "r:x": "bad"}}
    assert specs.change_display("r", "r-1", s) == "r-1 (foo)"
    assert specs.change_display("r", "r-2", s) == "r-2"
    assert specs.change_display("q", "r-1", s) == "r-1"
    assert specs.change_display("r", "r-1", {}) == "r-1"


def test_change_group_failed_repo_is_not_retried_and_other_repo_still_groups(monkeypatch):
    calls = []

    def fake_all_issues(db):
        calls.append(db)
        if db == "r":
            raise RuntimeError("bd down")
        return [{"id": "q-1", "parent": "q-e"}]

    monkeypatch.setattr(config_C, "repos", {"r": {}, "q": {}}, raising=False)
    monkeypatch.setattr("beads_orch.app.specs.all_issues", fake_all_issues)
    monkeypatch.setattr("beads_orch.adapters.specs.all_issues", fake_all_issues)
    cache: dict = {}
    assert adapters_specs.change_group("r", "r-1", cache, {}) == "r-1"
    assert adapters_specs.change_group("q", "q-1", cache, {}) == "q-e"
    assert adapters_specs.change_group("r", "r-2", cache, {}) == "r-2"
    assert adapters_specs.change_group("r", "r-1", cache, {}) == "r-1"
    assert calls == ["r", "q"]


def test_change_group_ten_thousand_rows_one_call_last_duplicate_parent_wins(monkeypatch):
    rows = [{"id": f"r-{i}", "parent": "r-e"} for i in range(10_000)]
    rows += [{"id": "r-5", "parent": "r-late"}, {"id": "r-6", "parent": "-x"}]
    calls = _group_env(monkeypatch, rows)
    cache: dict = {}
    got = [adapters_specs.change_group("r", f"r-{i}", cache, {}) for i in range(10_000)]
    assert calls == ["r"]
    assert got[5] == "r-late"  # a later valid parent overrides the earlier row
    assert got[6] == "r-e"  # a later unusable parent is skipped, the earlier valid one stays
    assert got[7] == "r-e" and got.count("r-e") == 9_999


def test_req245_outside_tree():
    acc = dict.fromkeys(["x-c", "x-c.1", "x-c.1.2", "x-e", "x-c1"], {})
    assert adapters_specs.outside_tree(acc, "x-c") == ["x-c1", "x-e"]
    assert "x-z" not in adapters_specs.outside_tree(acc, "x-c")


def test_req245_a_outside_tree_makes_no_bd_call(monkeypatch):
    def fail(*a, **kw):
        raise AssertionError(f"bd called: {a}")

    monkeypatch.setattr(beads, "bd", fail)
    monkeypatch.setattr("beads_orch.app.specs.issue", fail)
    monkeypatch.setattr("beads_orch.adapters.specs.issue", fail)
    acc = dict.fromkeys(["x-c", "x-c.1", "x-e"], {})
    assert adapters_specs.outside_tree(acc, "x-c") == ["x-e"]


def test_bug_batch_branch_names(monkeypatch):
    from beads_orch.app import gitops
    from beads_orch.platform.config import C

    monkeypatch.setattr(C, "general", {}, raising=False)
    assert gitops.integration_branch("db:bug-batch/gate-bugs") == "fix/bugs-gate-bugs"
    assert gitops.integration_branch("db:openspec/changes/x") == "feature/x"
    monkeypatch.setattr(C, "general", {"branch_prefixes": {"fix": "bugfix"}}, raising=False)
    assert gitops.integration_branch("db:bug-batch/gate-bugs") == "bugfix/bugs-gate-bugs"
    assert gitops.integration_branch("db:openspec/changes/x") == "feature/x"


def test_finished_bugs_record_merges_once_without_an_archive_ticket(monkeypatch):
    def no_create(*a, **k):
        raise AssertionError("created an archive ticket")

    monkeypatch.setattr("beads_orch.app.specs.bd_create", no_create)
    monkeypatch.setattr("beads_orch.app.specs.all_issues", lambda repo: [])
    monkeypatch.setattr("beads_orch.adapters.specs.all_issues", lambda repo: [])
    # no change security review (REQ-131 (e)): the record goes straight to its change merge
    monkeypatch.setattr(config_C, "general", {"security_review_role": ""}, raising=False)
    rec, s, calls = _finishing(
        monkeypatch,
        {
            "format": "bugs",
            "integration": True,
            "integration_branch": "fix/bugs-x",
            "archive_ticket": None,
        },
    )
    assert rec["change_merge"] == "pending" and "done" not in rec
    assert calls == [("merge", "e")]
    assert s["tickets"]["db:e"]["branch"] == "fix/bugs-x"


def test_bug_batch_never_opens_a_folder(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("opened a folder")

    monkeypatch.setattr("beads_orch.app.specs.tasks_of", boom)
    monkeypatch.setattr("beads_orch.adapters.specs.tasks_of", boom)
    monkeypatch.setattr("beads_orch.app.specs.format_of_folder", boom)
    monkeypatch.setattr("beads_orch.adapters.specs.format_of_folder", boom)
    monkeypatch.setattr("beads_orch.adapters.specs.git", boom)
    ref = adapters_specs.Ref("db", "bug-batch/x")
    s = {"specs": {}}
    assert adapters_specs.format_on_base(ref) is None
    assert adapters_specs.delta(ref, _rec(format="bugs")) == ([], [], [])
    assert specs.prompt_section(ref, s, "db") == ""
    specs.record_plan(s, ref, "db", "p1", {})
    assert s["specs"] == {}


# ------------------------------------------------ bug-batch edge cases (REQ-505 to REQ-507)


def _bugs_rec(**extra):
    return {
        "format": "bugs",
        "integration": True,
        "integration_branch": "fix/bugs-x",
        "tickets": {"a": [], "b": []},
        "epic": "e",
        **extra,
    }


def test_req506_held_member_keeps_the_bug_batch_from_merging(monkeypatch):
    from beads_orch.app import gitops

    merged = []
    monkeypatch.setattr("beads_orch.app.specs._closed", lambda repo, tid: tid == "a")
    monkeypatch.setattr("beads_orch.app.specs._late_children", lambda *a: [])
    monkeypatch.setattr("beads_orch.adapters.specs._late_children", lambda *a: [])
    monkeypatch.setattr("beads_orch.app.specs.log", lambda m: None)
    monkeypatch.setattr("beads_orch.adapters.specs.log", lambda m: None)
    monkeypatch.setattr(
        specs.gitops, "merge_or_hold", lambda repo, i, s: merged.append(i["id"]), raising=True
    )
    rec = _bugs_rec()
    s = {"specs": {"db:bug-batch/x": rec}, "tickets": {}}
    specs.sync_specs(s)
    assert merged == [] and "change_merge" not in rec and "done" not in rec
    assert "e" not in s["tickets"] and "db:e" not in s["tickets"]
    # the closed member merged into the integration branch only, never into the base branch
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    for tid in ("a", "b"):
        assert gitops.ticket_base("db", {"id": tid}, s) == "fix/bugs-x"


def test_req506_late_child_below_the_bug_batch_epic_waits_and_is_logged(monkeypatch):
    logs, merged = [], []
    monkeypatch.setattr("beads_orch.app.specs._closed", lambda repo, tid: True)
    monkeypatch.setattr("beads_orch.adapters.specs.open_issues", lambda repo: [{"id": "e.9"}])
    monkeypatch.setattr("beads_orch.adapters.specs.open_descendants", lambda epic, rows: ["e.9"])
    monkeypatch.setattr("beads_orch.app.specs.log", logs.append)
    monkeypatch.setattr("beads_orch.adapters.specs.log", logs.append)
    monkeypatch.setattr(gitops, "merge_or_hold", lambda *a: merged.append(a))
    rec = _bugs_rec()
    s = {"specs": {"db:bug-batch/x": rec}, "tickets": {}}
    specs.sync_specs(s)
    specs.sync_specs(s)
    assert merged == [] and "change_merge" not in rec and "done" not in rec
    assert rec["waiting_for"] == ["e.9"]
    assert logs == ["db:bug-batch/x: waiting for open tickets below e: e.9"]


_BAD_TICKETS = [{}, {"tickets": 7}, {"tickets": "a"}, {"tickets": None}, {"tickets": ["a"]}]


def _malformed(bad, with_epic):
    rec = {"format": "bugs", "integration": True, **bad}
    if with_epic:
        rec["epic"] = "e"
    return rec, {"specs": {"db:bug-batch/x": rec}, "tickets": {}}


@pytest.mark.parametrize("bad", _BAD_TICKETS, ids=repr)
@pytest.mark.parametrize("with_epic", [True, False])
def test_req505_malformed_bug_batch_record_does_not_stop_sync_specs(monkeypatch, bad, with_epic):
    monkeypatch.setattr("beads_orch.app.specs._closed", lambda repo, tid: False)
    monkeypatch.setattr("beads_orch.app.specs._late_children", lambda *a: [])
    monkeypatch.setattr("beads_orch.adapters.specs._late_children", lambda *a: [])
    monkeypatch.setattr("beads_orch.app.specs.log", lambda m: None)
    monkeypatch.setattr("beads_orch.adapters.specs.log", lambda m: None)
    rec, s = _malformed(bad, with_epic)
    specs.sync_specs(s)
    assert "done" not in rec and "change_merge" not in rec


@pytest.mark.parametrize("bad", _BAD_TICKETS, ids=repr)
@pytest.mark.parametrize("with_epic", [True, False])
def test_req505_malformed_bug_batch_record_does_not_stop_the_branch_lookup(
    monkeypatch, bad, with_epic
):
    from beads_orch.app import gitops
    from beads_orch.platform.config import C

    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    _, s = _malformed(bad, with_epic)
    gitops.ticket_base("db", {"id": "a"}, s)
    gitops.held_change("db", "a", s)


def test_req523_sync_specs_leaves_an_open_replan_record_open(monkeypatch):
    monkeypatch.setattr("beads_orch.app.specs._closed", lambda repo, tid: tid != "x-7")
    monkeypatch.setattr("beads_orch.app.specs.log", lambda m: None)
    monkeypatch.setattr("beads_orch.adapters.specs.log", lambda m: None)
    boom = AssertionError("a replan record is no folder")
    for name in ("_finish", "ensure_ticket", "_late_children"):
        monkeypatch.setattr(specs, name, lambda *a, **k: (_ for _ in ()).throw(boom))
    rec = {"format": "replan", "epic": "x-7", "integration": True, "tickets": {"x-7.1": []}}
    s = {"specs": {"db:replan/x-7": rec}, "index": {}, "tickets": {}}
    specs.sync_specs(s)
    assert "done" not in rec and "archive_ticket" not in rec


@pytest.mark.parametrize(
    ("path", "rec", "expected"),
    [
        ("bug-batch/b", None, True),
        ("replan/x-7", None, True),
        ("openspec/changes/x", {"format": "bugs"}, True),
        ("openspec/changes/x", {"format": "replan"}, True),
        ("openspec/changes/x", {"format": "openspec"}, False),
        ("openspec/changes/x", None, False),
        ("replan/x-7/y", None, False),
    ],
)
def test_req523_has_no_folder(path, rec, expected):
    unit = _rec(**rec) if rec is not None else None
    assert adapters_specs.has_no_folder(adapters_specs.Ref("db", path), unit) is expected


@pytest.mark.parametrize(
    ("epic_prio", "ticket_prios", "expedited", "expected"),
    [
        (2, [1, 3], False, 1),  # a ticket of the change is higher than its epic
        (1, [3], False, 1),  # the epic is higher than its tickets
        (3, [], False, 3),  # no tickets: the epic's priority
        (None, [None, 4], False, 4),  # unreadable priorities are ignored
        (None, [None], False, 2),  # none usable: the default
        (True, [False, 7], False, 2),  # bools and out-of-range values are not priorities
        (3, [], True, 0),  # an expedited change
    ],
)
def test_change_merge_priority(epic_prio, ticket_prios, expedited, expected):
    assert gitops.change_merge_priority(epic_prio, ticket_prios, expedited) == expected


@pytest.mark.parametrize(
    ("marks", "db", "name", "epic", "expected"),
    [
        ([{"db": "r", "kind": "change", "id": "x", "since": "t"}], "r", "x", "e", True),
        ([{"db": "r", "kind": "ticket", "id": "e", "since": "t"}], "r", "x", "e", True),
        ([{"db": "r", "kind": "change", "id": "y", "since": "t"}], "r", "x", "e", False),
        ([{"db": "o", "kind": "change", "id": "x", "since": "t"}], "r", "x", "e", False),
        ([{"db": "r", "kind": "ticket", "id": "f", "since": "t"}], "r", "x", "e", False),
        ([{"db": "r", "kind": "change"}], "r", "x", "e", False),  # not a valid mark
        (None, "r", "x", "e", False),
    ],
)
def test_change_expedited(marks, db, name, epic, expected):
    assert gitops.change_expedited(marks, db, name, epic) is expected


def _archive_setup(monkeypatch, *, archive=None, prios=None):
    """sync_specs on one OpenSpec folder whose tickets are closed; the bd reads are stubbed."""
    prios = prios or {"e": 2, "e.1": 1, "e.2": 3}
    created = []
    open_ids = {"e", archive} - {None}
    monkeypatch.setattr("beads_orch.app.specs._closed", lambda repo, tid: tid not in open_ids)
    monkeypatch.setattr("beads_orch.app.specs._late_children", lambda repo, r, cache: [])
    monkeypatch.setattr("beads_orch.adapters.specs._late_children", lambda repo, r, cache: [])
    monkeypatch.setattr("beads_orch.app.specs.all_issues", lambda repo: [])
    monkeypatch.setattr("beads_orch.adapters.specs.all_issues", lambda repo: [])
    monkeypatch.setattr("beads_orch.app.specs.level_of", lambda repo: "repo")
    monkeypatch.setattr(
        "beads_orch.app.specs.issue", lambda repo, tid: {"id": tid, "priority": prios[tid]}
    )
    monkeypatch.setattr(
        "beads_orch.adapters.specs.issue", lambda repo, tid: {"id": tid, "priority": prios[tid]}
    )
    monkeypatch.setattr("beads_orch.app.specs.base_of", lambda repo: "develop")
    monkeypatch.setattr("beads_orch.adapters.specs.base_of", lambda repo: "develop")
    monkeypatch.setattr("beads_orch.app.specs.change_label", lambda ref: None)
    monkeypatch.setattr("beads_orch.adapters.specs.change_label", lambda ref: None)
    monkeypatch.setattr("beads_orch.app.specs.log", lambda m: None)
    monkeypatch.setattr("beads_orch.adapters.specs.log", lambda m: None)
    monkeypatch.setattr(flag_worker, "issue", lambda repo, tid: {"id": tid, "priority": prios[tid]})
    monkeypatch.setattr(flag_worker, "publish_created", lambda *a, **k: None)
    monkeypatch.setattr(
        "beads_orch.app.specs.ensure_ticket",
        lambda db, key, title, desc, lbls, prio, *a, **k: created.append(prio) or "e.9",
    )
    rec = {"tickets": {"e.1": [], "e.2": []}, "epic": "e", "format": "openspec"}
    if archive:
        rec["archive_ticket"] = archive
    s = {"specs": {"db:openspec/changes/x": rec}, "index": {}, "tickets": {}}
    return s, rec, created, rec


def test_archive_ticket_takes_the_highest_priority_of_its_change(monkeypatch):
    s, rec, created, _ = _archive_setup(monkeypatch)
    specs.sync_specs(s)
    assert created == [1] and rec["archive_ticket"] == "e.9"


def _wanted_archive_priority(monkeypatch, prios):
    """What the archive carry asks for the change `e` with the stubbed priorities."""
    monkeypatch.setattr(flag_worker, "issue", lambda repo, tid: {"id": tid, "priority": prios[tid]})
    rec = ChangeRecord(
        UnitRef(UnitKind.CHANGE, "db", "x"), epic="e", tickets={"e.1": [], "e.2": []}
    )
    parent = flag_worker.merge_parent("db", rec, "x", {})
    return carry_policy.carry(carry_policy.ARCHIVE, parent, []).priority


def test_open_archive_ticket_is_raised_when_the_epic_rises(monkeypatch):
    # sync_specs no longer raises an open archive ticket (ADR-0145); the standing request does
    s, _, created, _ = _archive_setup(
        monkeypatch, archive="e.9", prios={"e": 1, "e.1": 3, "e.2": 3, "e.9": 3}
    )
    specs.sync_specs(s)
    wanted = _wanted_archive_priority(monkeypatch, {"e": 1, "e.1": 3, "e.2": 3, "e.9": 3})
    assert created == [] and carry_policy.raised(3, wanted) == 1


def test_open_archive_ticket_is_never_lowered(monkeypatch):
    s, _, created, _ = _archive_setup(
        monkeypatch, archive="e.9", prios={"e": 3, "e.1": 3, "e.2": 3, "e.9": 1}
    )
    specs.sync_specs(s)
    wanted = _wanted_archive_priority(monkeypatch, {"e": 3, "e.1": 3, "e.2": 3, "e.9": 1})
    assert created == [] and carry_policy.raised(1, wanted) is None
