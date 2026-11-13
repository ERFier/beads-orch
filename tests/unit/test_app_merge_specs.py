"""Ticket and change merge specs and the checks of GitMergeEffects (REQ-621)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.app import gitops
from beads_orch.app import merge as app_merge
from beads_orch.core.merge import MergeKind
from beads_orch.core.units import (
    BugBatchRecord,
    ChangeRecord,
    MiniChangeRecord,
    ResolutionRecord,
    UnitKind,
    UnitRef,
)
from beads_orch.platform.config import C

DB = "repo"
PATH = Path("/wt/t-2")


def _found(key, blocked=False):
    """A stand-in for the ChangeUnit of a change: key, blocked flag, no resolution."""
    return SimpleNamespace(key=key, blocked=blocked, resolution=None)


@pytest.fixture
def stub(monkeypatch):
    """gitops lookups for a ticket `t-2`; `found` is the (key, record) of its change."""
    box = {"found": None, "mini": None, "decision": False}
    monkeypatch.setattr(C, "repos", {DB: {"test_command": "pytest"}}, raising=False)
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr(gitops, "ticket_base", lambda db, i, s: "develop")
    monkeypatch.setattr(gitops, "_worktree_of", lambda s, db, i, base: (PATH, "feature/t-2"))
    monkeypatch.setattr(gitops, "change_of", lambda db, tid, s, held=False: box["found"])
    monkeypatch.setattr(gitops, "resolution_of", lambda db, tid, s: None)
    monkeypatch.setattr(gitops, "replan_record_of", lambda db, tid, s, held=False: box["mini"])
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(gitops, "open_descendants", lambda tid, issues: [])
    monkeypatch.setattr(gitops, "sync_integration", lambda db, k, rec: ("ok", []))
    monkeypatch.setattr(gitops, "foreign_commits", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "_proposal_outside", lambda *a: None)
    monkeypatch.setattr(gitops, "_proposal_coverage", lambda *a: None)
    monkeypatch.setattr(gitops, "_prepare_decision", lambda *a: None)
    monkeypatch.setattr(gitops, "change_value_ok", lambda name: True)

    class Rec:
        decision = False

    rec = Rec()
    box["rec"] = rec

    class Repo:
        def ticket(self, db, tid):
            return rec

    monkeypatch.setattr(gitops, "ticket_repo", lambda s: Repo())
    return box


def test_req621_member_of_a_change(stub):
    stub["found"] = _found(f"{DB}:openspec/changes/c")
    spec = app_merge.ticket_spec(DB, "t-2", {}, "feature/c", decided=None, approved=False)
    assert spec.kind is MergeKind.TICKET_INTO_CHANGE_BRANCH
    assert spec.target == "feature/c"
    assert spec.gate_scope == "integration"
    assert spec.after.change_key == f"{DB}:openspec/changes/c"
    assert spec.after.decision_scope == "change:c"
    assert (spec.source, spec.checkout, spec.sync) == ("feature/t-2", PATH, "base")
    assert spec.after.close_reason == "Merged into feature/c"


def test_req621_plain_ticket(stub):
    spec = app_merge.ticket_spec(DB, "t-2", {}, None, decided=None, approved=False)
    assert spec.kind is MergeKind.TICKET_INTO_BASE
    assert (spec.target, spec.gate_scope, spec.after.decision_scope) == ("develop", "full", "base")
    assert spec.after.change_key == ""
    assert spec.approval.accepted is None


def test_req654_resolution_ticket_spec(stub, monkeypatch):
    stub["found"] = _found(f"{DB}:openspec/changes/c")
    monkeypatch.setattr(gitops, "resolution_of", lambda db, tid, s: stub["found"])
    spec = app_merge.ticket_spec(DB, "t-2", {}, "feature/c", decided=None, approved=False)
    assert spec.kind is MergeKind.RESOLUTION
    assert (spec.sync, spec.gate_scope, spec.target) == ("none", "integration", "feature/c")
    assert spec.after.close_reason == "Merged into feature/c"


@pytest.mark.parametrize("approved", [False, True])
def test_req621_policy_merge(stub, approved):
    spec = app_merge.ticket_spec(DB, "t-1", {}, None, decided="a", approved=approved)
    assert spec.approval.accepted == frozenset({"a"})
    assert spec.approval.approved is approved


def test_req621_check_order(stub, monkeypatch):
    spec = app_merge.ticket_spec(DB, "t-2", {}, None, decided=None, approved=False)
    effects = app_merge.GitMergeEffects({}, DB, "t-2", {"id": "t-2"})
    stub["rec"].decision = True
    assert effects.check(spec) is None
    failing = [
        ("env", "_prepare_decision", lambda *a: "no record"),
        ("proposal", "_proposal_coverage", lambda *a: "uncovered"),
        ("proposal", "_proposal_outside", lambda *a: "outside"),
        ("children", "open_descendants", lambda tid, issues: ["t-3"]),
    ]
    for kind, name, fn in failing:  # each stub is added on top: the earlier check must win
        monkeypatch.setattr(gitops, name, fn)
        result = effects.check(spec)
        assert result is not None and not result.ok and result.kind == kind


def test_req621_check_change_held_and_moved(stub, monkeypatch):
    stub["found"] = _found(f"{DB}:x/c", blocked=True)
    spec = app_merge.ticket_spec(DB, "t-2", {}, "feature/c", decided=None, approved=False)
    effects = app_merge.GitMergeEffects({}, DB, "t-2", {"id": "t-2"})
    result = effects.check(spec)
    assert result is not None and result.kind == "change"
    stub["found"] = _found(f"{DB}:x/c")
    monkeypatch.setattr(gitops, "sync_integration", lambda db, k, rec: ("retry", []))
    result = effects.check(spec)
    assert result is not None and result.kind == "moved"


def _change(kind=UnitKind.CHANGE, key="openspec/changes/c", **kw):
    cls = BugBatchRecord if kind is UnitKind.BUG_BATCH else ChangeRecord
    return cls(UnitRef(kind, DB, key), epic="e-1", integration=True, **kw)


@pytest.fixture
def main(monkeypatch):
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "main")


def test_req640_change_epic(main):
    rec = _change(integration_branch="feature/c")
    spec = app_merge.change_spec(DB, "e-1", {}, rec, decided="tip", approved=True, what="r: ")
    assert spec.kind is MergeKind.CHANGE_MERGE
    assert (spec.source, spec.target, spec.checkout) == ("feature/c", "main", None)
    assert (spec.gate_scope, spec.sync, spec.detached) == ("full", "integration", True)
    assert spec.approval.accepted == frozenset({"tip"}) and spec.approval.approved
    after = spec.after
    assert after.decision_scope == "base" and after.change_merge is True
    assert after.change_key == f"{DB}:openspec/changes/c"
    assert after.close_reason == "Change merged into main"
    assert after.what == "r: change feature/c "


def test_req640_bug_batch_epic(main):
    rec = _change(
        UnitKind.BUG_BATCH, "bug-batch/gate-bugs", integration_branch="fix/bugs-gate-bugs"
    )
    spec = app_merge.change_spec(DB, "e-2", {}, rec, decided=None, approved=False)
    assert spec.kind is MergeKind.BUG_BATCH
    assert (spec.source, spec.target, spec.sync, spec.detached) == (
        "fix/bugs-gate-bugs", "main", "integration", True,
    )  # fmt: skip
    assert (spec.gate_scope, spec.after.decision_scope) == ("full", "base")
    assert spec.approval.accepted is None


def test_req621_replanned_ticket_of_a_mini_change(stub):
    stub["mini"] = MiniChangeRecord(UnitRef(UnitKind.MINI_CHANGE, DB, "replan/x-7"), epic="x-7")
    spec = app_merge.ticket_spec(DB, "x-7", {}, None, decided=None, approved=False)
    assert spec.kind is MergeKind.MINI_CHANGE
    assert (spec.target, spec.gate_scope, spec.after.decision_scope) == ("develop", "full", "base")


def test_req621_ticket_without_a_mini_change(stub, monkeypatch):
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "main")
    spec = app_merge.ticket_spec(DB, "t-1", {}, "main", decided=None, approved=False)
    assert spec.kind is MergeKind.TICKET_INTO_BASE


def test_req640_change_checks_in_order(main, monkeypatch):
    res = ResolutionRecord(UnitRef(UnitKind.RESOLUTION, DB, "openspec/changes/c"), ticket="r-1")
    rec = _change(integration_branch="feature/c", resolution=res)
    spec = app_merge.change_spec(DB, "e-1", {}, rec, decided=None, approved=False)
    effects = app_merge.GitMergeEffects({}, DB, "e-1", {"id": "e-1"})
    monkeypatch.setattr(gitops, "_record_at", lambda s, key: rec)
    monkeypatch.setattr(gitops, "_ticket", lambda db, tid: {"status": "open"})
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(gitops, "open_descendants", lambda tid, issues: ["e-1.1"])
    monkeypatch.setattr(gitops, "foreign_commits", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr(
        "beads_orch.app.gitops.git", lambda *a, **k: type("R", (), {"returncode": 1})()
    )
    monkeypatch.setattr(
        "beads_orch.adapters.git.ops.git", lambda *a, **k: type("R", (), {"returncode": 1})()
    )
    monkeypatch.setattr(
        "beads_orch.app.gitops.git", lambda *a, **k: type("R", (), {"returncode": 1})()
    )
    monkeypatch.setattr(gitops, "_prepare_decision", lambda *a: "no record")
    for kind in ("change", "children", "env"):
        result = effects.check(spec)
        assert result is not None and not result.ok and result.kind == kind
        if kind == "change":
            monkeypatch.setattr(gitops, "_ticket", lambda db, tid: {"status": "closed"})
        else:
            monkeypatch.setattr(gitops, "open_descendants", lambda tid, issues: [])


def _release_ctx():
    return SimpleNamespace(db=DB, cfg={"release_branch": "main"})


@pytest.mark.req("REQ-653")
@pytest.mark.parametrize(
    ("kind", "source", "target", "rel", "ancestor", "sync"),
    [
        (MergeKind.RELEASE_INTO_RELEASE_BRANCH, "chore/release-1.2.0", "main", {}, False, "none"),
        (MergeKind.RELEASE_MERGE_BACK, "main", "develop", {}, True, "none"),
        (MergeKind.RELEASE_MERGE_BACK, "chore/release-1.2.0", "develop", {}, False, "release"),
        (
            MergeKind.RELEASE_MERGE_BACK,
            "chore/release-1.2.0",
            "develop",
            {"back": "a"},
            True,
            "none",
        ),
    ],
)
def test_req653_release_specs(monkeypatch, kind, source, target, rel, ancestor, sync):
    from beads_orch.app.pipeline import release

    monkeypatch.setattr(release, "_is_ancestor", lambda db, old, new: ancestor)
    spec = app_merge.release_spec(_release_ctx(), rel, kind, source, target)
    assert (spec.kind, spec.source, spec.target, spec.db) == (kind, source, target, DB)
    assert spec.gate_scope == "none" and spec.sync == sync and spec.checkout is None
    assert spec.approval.accepted is None and spec.conflict.retries == 0
    assert spec.conflict.moved_kind == "conflict" and spec.after.close_reason == ""


def test_change_merge_holds_while_the_folder_is_unarchived_without_an_archive_ticket(
    main, monkeypatch
):

    rec = _change(integration_branch="feature/c", done=True)
    spec = app_merge.change_spec(DB, "e-1", {}, rec, decided=None, approved=False)
    effects = app_merge.GitMergeEffects({}, DB, "e-1", {"id": "e-1"})
    monkeypatch.setattr(gitops, "_record_at", lambda s, key: rec)
    monkeypatch.setattr(gitops, "open_descendants", lambda tid, issues: [])
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr(gitops, "foreign_commits", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "_prepare_decision", lambda *a: None)
    on_branch = {"rc": 0}
    monkeypatch.setattr(
        "beads_orch.app.gitops.git",
        lambda *a, **k: type("R", (), {"returncode": on_branch["rc"]})(),
    )
    monkeypatch.setattr(
        "beads_orch.adapters.git.ops.git",
        lambda *a, **k: type("R", (), {"returncode": on_branch["rc"]})(),
    )
    monkeypatch.setattr(
        "beads_orch.app.gitops.git",
        lambda *a, **k: type("R", (), {"returncode": on_branch["rc"]})(),
    )
    found: dict[str, str | None] = {"id": None}
    monkeypatch.setattr("beads_orch.app.specs._existing_archive_ticket", lambda *a: found["id"])
    monkeypatch.setattr(
        "beads_orch.adapters.specs._existing_archive_ticket", lambda *a: found["id"]
    )
    result = effects.check(spec)
    assert result is not None and not result.ok and result.kind == "archive"
    found["id"] = "e-1.9"  # an archive ticket exists: the merge goes on
    assert effects.check(spec) is None
    found["id"] = None
    on_branch["rc"] = 1  # the folder is archived on the branch
    assert effects.check(spec) is None


def _standalone(monkeypatch):
    repo = {"test_command": "pytest", "standalone_test_command": "pytest --orch-affected"}
    monkeypatch.setattr(C, "repos", {DB: repo}, raising=False)


def test_req748_ticket_of_no_change_is_standalone(stub, monkeypatch):
    _standalone(monkeypatch)
    spec = app_merge.ticket_spec(DB, "t-2", {}, None, decided=None, approved=False)
    assert (spec.kind, spec.gate_scope) == (MergeKind.TICKET_INTO_BASE, "standalone")


def test_req748_unset_or_empty_key_keeps_full(stub, monkeypatch):
    for repo in ({"test_command": "pytest"}, {"standalone_test_command": ""}):
        monkeypatch.setattr(C, "repos", {DB: repo}, raising=False)
        spec = app_merge.ticket_spec(DB, "t-2", {}, None, decided=None, approved=False)
        assert (spec.kind, spec.gate_scope) == (MergeKind.TICKET_INTO_BASE, "full")


def test_req748_member_of_a_change_stays_integration(stub, monkeypatch):
    _standalone(monkeypatch)
    stub["found"] = _found(f"{DB}:openspec/changes/x")
    i = {"id": "t-2", "description": "scope: standalone", "labels": ["standalone"]}
    monkeypatch.setattr(gitops, "issue", lambda db, tid: i)
    spec = app_merge.ticket_spec(DB, "t-2", {}, "feature/x", decided=None, approved=False)
    assert spec.gate_scope == "integration"


def test_req748_mini_change_stays_full(stub, monkeypatch):
    _standalone(monkeypatch)
    stub["mini"] = MiniChangeRecord(UnitRef(UnitKind.MINI_CHANGE, DB, "replan/x-7"), epic="x-7")
    spec = app_merge.ticket_spec(DB, "x-7", {}, None, decided=None, approved=False)
    assert (spec.kind, spec.gate_scope) == (MergeKind.MINI_CHANGE, "full")


def test_req748_bug_batch_stays_full(main, monkeypatch):
    _standalone(monkeypatch)
    rec = _change(UnitKind.BUG_BATCH, "bug-batch/b", integration_branch="fix/bugs-b")
    spec = app_merge.change_spec(DB, "e-2", {}, rec, decided=None, approved=False)
    assert spec.gate_scope == "full"


@pytest.mark.req("REQ-748")
def test_req748_change_merge_stays_full(main, monkeypatch):
    _standalone(monkeypatch)
    rec = _change(integration_branch="feature/c")
    spec = app_merge.change_spec(DB, "e-1", {}, rec, decided=None, approved=False)
    assert spec.kind == MergeKind.CHANGE_MERGE
    assert spec.gate_scope == "full"


@pytest.mark.req("REQ-748")
def test_req748_release_specs_keep_no_gate_scope(monkeypatch):
    from beads_orch.app.pipeline import release

    _standalone(monkeypatch)
    monkeypatch.setattr(release, "_is_ancestor", lambda db, old, new: False)
    for kind, source, target in (
        (MergeKind.RELEASE_INTO_RELEASE_BRANCH, "chore/release-1.2.0", "main"),
        (MergeKind.RELEASE_MERGE_BACK, "chore/release-1.2.0", "develop"),
    ):
        spec = app_merge.release_spec(_release_ctx(), {}, kind, source, target)
        assert spec.gate_scope == "none"


@pytest.mark.req("REQ-748")
@pytest.mark.xfail(strict=True, reason="beads-orch-br3zb: blank standalone command is truthy")
def test_req748_whitespace_only_standalone_command_is_unset(stub, monkeypatch):
    for blank in (" ", "\t\n", "   "):
        repo = {"test_command": "pytest", "standalone_test_command": blank}
        monkeypatch.setattr(C, "repos", {DB: repo}, raising=False)
        spec = app_merge.ticket_spec(DB, "t-2", {}, None, decided=None, approved=False)
        assert spec.gate_scope == "full", repr(blank)


@pytest.mark.req("REQ-748")
@pytest.mark.parametrize(
    "target",
    [
        "feature/c",
        pytest.param(
            "develop",
            marks=pytest.mark.xfail(
                strict=True, reason="beads-orch-ny7u1: base-target resolution gets standalone"
            ),
        ),
    ],
)
def test_req748_resolution_ticket_never_gets_standalone(stub, monkeypatch, target):
    _standalone(monkeypatch)
    spec = app_merge._ticket_spec(
        DB, {}, target, "fix/t-2", None, f"{DB}:openspec/changes/c",
        decided=None, approved=False, resolution=True,
    )  # fmt: skip
    assert spec.gate_scope != "standalone"
    if target == "feature/c":
        assert spec.kind is MergeKind.RESOLUTION and spec.gate_scope == "integration"
