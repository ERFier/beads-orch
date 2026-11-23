"""The change node `security-review`: due, filed once, state from older orch, errors (ADR-0165).

`specs.sync_specs` reports `tickets-done` with the flag `security-review`; the effect of the edge
files the review ticket before the save. The `bd` calls are stand-ins, as in
`test_changeflow_sites`.
"""

from __future__ import annotations

import contextlib
import copy
import dataclasses
import subprocess
from pathlib import Path

import pytest

from beads_orch.adapters import specs as adapters_specs
from beads_orch.adapters.beads import bd as adapters_beads_bd
from beads_orch.app import specs
from beads_orch.app.kinds import common as kinds
from beads_orch.app.kinds import review as kinds_review
from beads_orch.platform.config import C
from tests.integration.test_changeflow_sites import (  # noqa: F401
    _moves,
    _unit,
    change_env,
    env,
    folder,
    published,
)

pytestmark = [pytest.mark.usefixtures("orch_agent_on_path"), pytest.mark.component("change")]

REAL_LATE_CHILDREN = adapters_specs._late_children


@pytest.fixture
def review(folder, monkeypatch, tmp_path):  # noqa: F811
    """`folder` as an OpenSpec change with an integration branch and a labelled ticket."""
    e = folder
    e.rec.update(format="openspec", integration_branch="feature/x")
    e.calls = []
    e.logs = []
    e.fail = None
    e.adopt = None
    e.role = "security-review"
    e.filed = {}
    e.row_over = {}
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "snap", tmp_path / "snap", raising=False)
    monkeypatch.setattr("beads_orch.app.specs.log", e.logs.append)
    monkeypatch.setattr("beads_orch.adapters.specs.log", e.logs.append)
    monkeypatch.setattr("beads_orch.app.specs.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.specs.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.specs.change_label", lambda ref: "change:x")
    monkeypatch.setattr("beads_orch.adapters.specs.change_label", lambda ref: "change:x")
    sensitive = {"epic.1"}

    def issue(db, tid):
        if tid not in ("epic", "epic.1", "epic.2"):  # a ticket the stand-in filed or adopted
            title, lbls = e.filed.get("title", ""), e.filed.get("lbls", [])
            lbls = [f"role:{e.role}" if x.startswith("role:") else x for x in lbls]
            row = {
                "id": tid,
                "status": "open",
                "parent": "epic" if tid.startswith("epic.") else "other",
                "title": title,
                "labels": lbls,
            }
            return {**row, **e.row_over.get(tid, {})}
        return {
            "id": tid,
            "status": "open",
            "priority": {"epic": 2, "epic.1": 1, "epic.2": 3}[tid],
            "title": f"Title of {tid}",
            "description": "Covers REQ-704 and SREQ-3." if tid == "epic.1" else "",
            "labels": ["security-sensitive"] if tid in sensitive else [],
        }

    def ensure(db, key, title, desc, lbls, prio, parent=None, *a, **k):
        if e.fail:
            raise e.fail
        e.calls.append((key, title, desc, lbls, prio, parent, k))
        e.filed.update(title=title, lbls=list(lbls))
        return e.adopt or f"epic.{8 + len(e.calls)}"

    e.all_rows = []
    monkeypatch.setattr("beads_orch.app.specs.all_issues", lambda db: e.all_rows)
    monkeypatch.setattr("beads_orch.app.specs.issue", issue)
    monkeypatch.setattr("beads_orch.adapters.specs.issue", issue)
    monkeypatch.setattr("beads_orch.app.specs.ensure_ticket", ensure)
    e.sensitive = sensitive
    return e


def _created(e):
    return [c for c in e.calls if c[0].startswith("security-review:")]


@pytest.mark.req("REQ-704")
@pytest.mark.parametrize(
    ("sensitive", "general", "node"),
    [
        ({"epic.1"}, {}, "security-review"),
        (set(), {}, "security-review"),
        ({"epic.1"}, {"security_review_role": ""}, "archive"),
    ],
    ids=["labelled", "unlabelled", "role-empty"],
)
def test_req704_due_change_goes_to_the_review(review, monkeypatch, sensitive, general, node):
    e = review
    e.sensitive.clear()
    e.sensitive.update(sensitive)
    monkeypatch.setattr(C, "general", general, raising=False)
    specs.sync_specs(e.s)
    unit = _unit(e)
    assert unit.node == node
    if node == "security-review":
        assert _moves(e.published) == ["tickets>security-review"]
        assert len(_created(e)) == 1 and unit.archive is None  # no archive ticket yet
        assert unit.change_merge is None  # no ready-to-merge
    else:
        assert _moves(e.published) == ["tickets>archive"]
        assert _created(e) == [] and unit.archive.ticket


@pytest.mark.req("REQ-131")
def test_req131_e_due_reads_no_label(review, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a label source was read")

    for name in ("all_issues", "issue", "labels"):
        monkeypatch.setattr(specs, name, boom)
    unit = _unit(review)
    assert specs._security_due(REPO, unit) is True
    assert specs._security_due(REPO, dataclasses.replace(unit, integration_branch="")) is False


@pytest.mark.req("REQ-706")
def test_req706_first_round_filed(review):
    e = review
    specs.sync_specs(e.s)
    [(key, title, desc, lbls, prio, parent, kw)] = _created(e)
    assert key == "security-review:db:x:1"
    assert title == "Security review of change x (round 1)"
    assert lbls == ["role:security-review", "change:x"] and parent == "epic"
    assert kw.get("inherit_labels") is False and prio == 1
    assert "REQ-704" in desc and "SREQ-3" in desc and "epic.1 Title of epic.1" in desc
    assert _unit(e).security_review == {
        "round": 1,
        "ticket": "epic.9",
        "plan": None,
        "status": "open",
        "rejected": 0,
    }


@pytest.mark.req("REQ-705")
def test_req705_review_scope_lists_replan_children(review):
    e = review
    e.all_rows = [
        {
            "id": "epic.1.4",
            "title": "Child of epic.1",
            "description": "Covers REQ-777.",
            "labels": ["security-sensitive"],
        },
        {"id": "epic.7", "title": "Filed later", "description": "Covers REQ-779."},
        {"id": "other.1", "title": "Elsewhere", "description": "REQ-888"},
    ]
    specs.sync_specs(e.s)
    [(_k, _t, desc, *_rest)] = _created(e)
    assert "epic.1.4 Child of epic.1" in desc and "REQ-777" in desc
    assert "epic.7 Filed later" in desc and "REQ-779" in desc
    assert "other.1" not in desc and "REQ-888" not in desc


@pytest.mark.req("REQ-705")
def test_req705_member_listing_fails_then_filed_complete(review, monkeypatch):
    e = review
    rows = [{"id": "epic.1.4", "title": "Child", "description": "REQ-777"}]

    def boom(db):
        raise RuntimeError("bd list failed")

    monkeypatch.setattr("beads_orch.app.specs.all_issues", boom)
    specs.sync_specs(e.s)
    assert _unit(e).node == "tickets" and _created(e) == []
    monkeypatch.setattr("beads_orch.app.specs.all_issues", lambda db: rows)
    specs.sync_specs(e.s)
    [(_k, _t, desc, *_rest)] = _created(e)
    assert "epic.1.4 Child" in desc and "REQ-777" in desc


@pytest.mark.req("REQ-706")
def test_req706_filed_once(review, monkeypatch):
    e = review
    specs.sync_specs(e.s)
    monkeypatch.setattr("beads_orch.app.specs._late_children", REAL_LATE_CHILDREN)
    monkeypatch.setattr("beads_orch.adapters.specs._late_children", REAL_LATE_CHILDREN)
    monkeypatch.setattr(
        "beads_orch.adapters.specs.open_issues",
        lambda repo: [{"id": "epic.9", "status": "open", "parent": "epic"}],
    )
    specs.sync_specs(e.s)
    assert len(_created(e)) == 1 and _moves(e.published) == ["tickets>security-review"]
    unit = _unit(e)
    assert unit.node == "security-review"
    assert not (unit.archive and unit.archive.waiting_for)


@pytest.mark.req("REQ-711")
def test_req711_state_from_older_orch(review):
    e = review
    e.rec.update(node="archive", archive_ticket="a-1", format="speckit")
    specs.sync_specs(e.s)
    assert _moves(e.published) == ["archive>change-merge"]
    assert _unit(e).security_review is None and _created(e) == []


@pytest.mark.req("REQ-711")
def test_req711_filing_fails(review):
    e = review
    e.fail = RuntimeError("bd create failed")
    specs.sync_specs(e.s)
    assert _unit(e).node == "tickets" and _moves(e.published) == []
    assert any("x" in m and "bd create failed" in str(m) for m in e.logs)
    e.fail = None
    specs.sync_specs(e.s)
    assert _unit(e).node == "security-review" and len(_created(e)) == 1


@pytest.mark.req("REQ-688")
def test_req688_security_review_filed_by_its_edge(review):
    e = review
    specs.sync_specs(e.s)
    # the record holds the review the effect stored, saved together with the node
    unit = _unit(e)
    assert (unit.node, unit.security_review["ticket"]) == ("security-review", "epic.9")
    assert [m for m in _moves(e.published)] == ["tickets>security-review"]


@pytest.mark.req("REQ-706")
@pytest.mark.parametrize(
    ("adopt", "role"),
    [("other.5", "security-review"), ("epic.5", "review")],
    ids=["outside-the-epic", "wrong-role"],
)
def test_req706_decoy_with_the_key_is_not_the_review(review, adopt, role):
    e = review
    e.adopt, e.role = adopt, role
    specs.sync_specs(e.s)
    unit = _unit(e)
    assert unit.node == "tickets" and unit.security_review is None
    assert any("does not match what orch files; ignored" in str(m) for m in e.logs)


def _holds(monkeypatch, e, labels=()):
    holds = []
    monkeypatch.setattr(
        "beads_orch.app.gitops.needs_human", lambda db, tid, why: holds.append((tid, why))
    )
    base = specs.issue

    def issue(db, tid):
        row = base(db, tid)
        return {**row, "labels": [*row.get("labels", []), *labels]} if tid == "epic" else row

    monkeypatch.setattr("beads_orch.app.specs.issue", issue)
    monkeypatch.setattr("beads_orch.adapters.specs.issue", issue)
    return holds


@pytest.mark.req("REQ-248")
@pytest.mark.parametrize(
    "over",
    [
        {"labels": ["role:review", "change:x"]},
        {"parent": "other"},
        {"title": "Something else"},
    ],
    ids=["role", "parent", "title"],
)
def test_req248_f_review_decoy(review, monkeypatch, over):
    e = review
    e.adopt = "epic.5"
    e.row_over["epic.5"] = over
    holds = _holds(monkeypatch, e)
    specs.sync_specs(e.s)
    unit = _unit(e)
    key = "security-review:db:x:1"
    assert unit.node == "tickets" and unit.security_review is None
    assert any(f"{key}: ticket epic.5 does not match what orch files; ignored" in m for m in e.logs)
    assert holds == [
        ("epic", f"security review: epic.5 carries orch-key {key} but was not filed by orch")
    ]


@pytest.mark.req("REQ-248")
def test_req248_f_review_exact_decoy_is_stored(review, monkeypatch):
    e = review
    e.adopt = "epic.5"
    holds = _holds(monkeypatch, e)
    specs.sync_specs(e.s)
    assert _unit(e).security_review["ticket"] == "epic.5" and holds == []


@pytest.mark.req("REQ-248")
@pytest.mark.parametrize(
    ("held", "running"),
    [(False, False), (True, False), (False, True)],
    ids=["hold", "already-held", "review-job-running"],
)
def test_req248_f_review_closed_while_open(review, monkeypatch, held, running):
    e = review
    specs.sync_specs(e.s)
    # the fresh state the step re-reads; the review job's runs entry lives until its final save
    fresh = copy.deepcopy(e.s)
    fresh["runs"] = {"job1": {"tid": "epic.9"}} if running else {}
    monkeypatch.setattr(specs.state_mod, "load_state", lambda: fresh)
    e.row_over["epic.9"] = {"status": "closed"}
    holds = _holds(monkeypatch, e, ["needs-human"] if held else [])
    monkeypatch.setattr(
        "beads_orch.app.specs._closed",
        lambda db, tid: tid not in ("epic", "epic.9") or specs.issue(db, tid)["status"] == "closed",
    )
    fired = []
    monkeypatch.setattr(specs.changeflow, "fire", lambda *a, **k: fired.append(a))
    specs.sync_specs(e.s)
    want = [] if held or running else [("epic", "security review: epic.9 closed without a result")]
    assert holds == want and fired == []


# ---- the review run and its result (ADR-0165 Decisions 4, 6 and 7), fake bd, fake agent, real git

REPO = "csaf-toolkit"
ROLE = "security-review"
NOT_FIXED = "No planning ticket"


def _scene(ws, *, fmt="openspec", named=True, rejected=0, round_=1, labels="change:x"):
    """A change x at node `security-review` with its review ticket; (epic, review ticket, s)."""
    from tests.e2e.test_flow_change_integration import _configure

    _configure(ws)
    C.__init__()
    C.load(ws.sys / "orch.toml")
    subprocess.run(
        ["git", "branch", "feature/x", "develop"],
        cwd=ws.root / REPO,
        check=True,
        capture_output=True,
    )
    path = "openspec/changes/x" if fmt == "openspec" else "bug-batch/x"
    epic = ws.bd(REPO, "create", "Change x", "-t", "epic", "-l", "change:x,security-sensitive")[
        "id"
    ]
    member = ws.bd(REPO, "create", "Impl", "--parent", epic)["id"]
    ws.bd(REPO, "close", member)
    rid = ws.bd(
        REPO,
        "create",
        f"Security review of change x (round {round_})",
        "-t",
        "task",
        "--parent",
        epic,
        "-l",
        f"role:{ROLE},{labels}",
    )["id"]
    rec = {
        "integration": True,
        "format": "bugs" if fmt == "bugs" else "openspec",
        "epic": epic,
        "tickets": {member: {}},
        "integration_branch": "feature/x",
        "node": "security-review",
        "security_review": {
            "round": round_,
            "ticket": rid if named else "other-1",
            "plan": None,
            "status": "open",
            "rejected": rejected,
        },
    }
    return epic, rid, {"specs": {f"{REPO}:{path}": rec}}, f"{REPO}:{path}"


def _run(ws, rid, s):
    i = kinds.issue(REPO, rid)
    kinds_review.process_review(REPO, i, ROLE, C.roles[ROLE], s)


def _state(s, key):
    return dict(s["specs"][key]["security_review"])


def _head(ws, ref="feature/x"):
    r = subprocess.run(
        ["git", "rev-parse", ref], cwd=ws.root / REPO, capture_output=True, text=True, check=True
    )
    return r.stdout.strip()


def _titled(ws, prefix):
    return {k: x for k, x in ws.issues(REPO).items() if x["title"].startswith(prefix)}


@pytest.fixture
def result_of(monkeypatch):
    """Let a test replace the result the fake agent wrote, keeping the real run's meta."""
    box: dict = {}
    real = kinds.run_agent

    def run(*a, **k):
        ok, res, meta = real(*a, **k)
        return True, box.get("res", res), meta

    monkeypatch.setattr("beads_orch.app.kinds.common.run_agent", run)
    monkeypatch.setattr("beads_orch.app.kinds.work.run_agent", run)
    monkeypatch.setattr("beads_orch.app.kinds.review.run_agent", run)
    monkeypatch.setattr("beads_orch.app.kinds.plan.run_agent", run)
    monkeypatch.setattr("beads_orch.app.kinds.answer.run_agent", run)
    monkeypatch.setattr("beads_orch.app.kinds.rank.run_agent", run)
    monkeypatch.setattr("beads_orch.app.kinds.summary.run_agent", run)
    return box


@pytest.mark.req("REQ-706")
def test_req706_recognised_by_the_record(workspace, capsys):
    ws = workspace()
    epic, rid, s, key = _scene(ws, named=False)
    _run(ws, rid, s)
    assert _state(s, key)["status"] == "open"  # not run as a change review
    assert "review without a known ticket" in capsys.readouterr().out
    assert ws.issues(REPO)[rid]["status"] != "closed"


@pytest.mark.req("REQ-707")
def test_req707_agent_changes_a_file(workspace, monkeypatch):
    ws = workspace()
    epic, rid, s, key = _scene(ws)
    before = _head(ws)
    real = kinds.run_agent

    def committing(db, tool, prompt, cwd, *a, **k):
        (Path(cwd) / "evil.txt").write_text("x")
        for args in (
            ["add", "."],
            ["-c", "user.name=a", "-c", "user.email=a@b", "commit", "-qm", "x"],
        ):
            subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)
        return real(db, tool, prompt, cwd, *a, **k)

    monkeypatch.setattr("beads_orch.app.kinds.common.run_agent", committing)
    monkeypatch.setattr("beads_orch.app.kinds.work.run_agent", committing)
    monkeypatch.setattr("beads_orch.app.kinds.review.run_agent", committing)
    monkeypatch.setattr("beads_orch.app.kinds.plan.run_agent", committing)
    monkeypatch.setattr("beads_orch.app.kinds.answer.run_agent", committing)
    monkeypatch.setattr("beads_orch.app.kinds.rank.run_agent", committing)
    monkeypatch.setattr("beads_orch.app.kinds.summary.run_agent", committing)
    _run(ws, rid, s)
    assert _state(s, key)["status"] == "approved"
    assert _head(ws) == before
    assert not list((C.wt_root / REPO).glob("_secreview-*"))


def _archives(ws):
    return _titled(ws, "Archive OpenSpec")


@pytest.mark.req("REQ-708")
@pytest.mark.parametrize("fmt", ["openspec", "bugs"])
def test_req708_approved(workspace, fmt):
    """OpenSpec change: archive ticket; bug batch: change merge starts, epic ready-to-merge."""
    ws = workspace()
    epic, rid, s, key = _scene(ws, fmt=fmt)
    _run(ws, rid, s)
    assert _state(s, key)["status"] == "approved"
    assert ws.issues(REPO)[rid]["status"] == "closed"
    specs.sync_specs(s)
    rec = s["specs"][key]
    if fmt == "openspec":
        assert rec["node"] == "archive" and len(_archives(ws)) == 1
        assert "ready-to-merge" not in ws.issues(REPO)[epic]["labels"]
    else:
        assert rec["node"] == "change-merge" and not _archives(ws)
        assert "ready-to-merge" in ws.issues(REPO)[epic]["labels"]


NEW_THREAT = {"new_threats": [{"threat": "DF-x: a new flow, I"}]}


@pytest.mark.req("REQ-708")
@pytest.mark.parametrize("pre_existing", [False, True], ids=["below-epic", "top-level"])
def test_threat_from_the_change_security_review(workspace, result_of, pre_existing):
    ws = workspace()
    epic, rid, s, key = _scene(ws)
    threat = dict(NEW_THREAT["new_threats"][0], **({"pre_existing": True} if pre_existing else {}))
    result_of["res"] = {"status": "approved", "findings": [], "new_threats": [threat]}
    _run(ws, rid, s)
    (found,) = _titled(ws, "Update threat model:").items()
    tid, row = found
    assert tid.startswith(epic + ".") is not pre_existing
    expected = {"role:security-arch", "branch:docs"}
    assert set(row["labels"]) == (expected if pre_existing else expected | {"change:x"})


@pytest.mark.req("REQ-708")
def test_req708_approved_with_new_threat(workspace, result_of):
    """The change stays at the review until the threat ticket closes, then moves on once."""
    ws = workspace()
    epic, rid, s, key = _scene(ws)
    result_of["res"] = {"status": "approved", "findings": [], **NEW_THREAT}
    _run(ws, rid, s)
    (threat,) = _titled(ws, "Update threat model:")
    assert threat.startswith(epic + ".")
    specs.sync_specs(s)
    assert s["specs"][key]["node"] == "security-review" and not _archives(ws)
    ws.bd(REPO, "close", threat)
    specs.sync_specs(s)
    assert s["specs"][key]["node"] == "archive" and len(_archives(ws)) == 1
    assert len(_titled(ws, "Security review of change")) == 1  # no second round


@pytest.mark.req("REQ-709")
@pytest.mark.parametrize("held", [False, True], ids=["planning-ticket", "held"])
def test_req709_changes_requested_with_new_threat(workspace, result_of, held):
    """A new threat of a changes_requested (or held) round is filed like an approved one."""
    ws = workspace()
    epic, rid, s, key = _scene(ws, rejected=1 if held else 0, round_=2 if held else 1)
    result_of["res"] = {
        "status": "changes_requested",
        "findings": [{"severity": "High", "title": "fake finding", "detail": "x"}],
        **NEW_THREAT,
    }
    _run(ws, rid, s)
    (threat,) = _titled(ws, "Update threat model:").items()
    tid, row = threat
    assert tid.startswith(epic + ".")
    assert set(row["labels"]) == {"role:security-arch", "branch:docs", "change:x"}
    plans = _titled(ws, "Plan fixes for the security findings")
    assert len(plans) == (0 if held else 1)
    assert _state(s, key)["status"] == ("held" if held else "changes_requested")


@pytest.mark.req("REQ-708")
def test_change_merge_waits_for_the_security_review(workspace, monkeypatch):
    ws = workspace()
    epic, rid, s, key = _scene(ws, fmt="bugs")
    monkeypatch.setenv("FAKE_CHANGE_SECURITY_REJECT", "1")
    specs.sync_specs(s)  # the review is open: nothing merges
    assert s["specs"][key]["node"] == "security-review"
    assert "ready-to-merge" not in ws.issues(REPO)[epic]["labels"]
    _run(ws, rid, s)  # changes requested: still no merge
    specs.sync_specs(s)
    assert "ready-to-merge" not in ws.issues(REPO)[epic]["labels"]
    assert "change_merge" not in s["specs"][key]


@pytest.mark.req("REQ-709")
def test_req709_findings_of_round_1(workspace, monkeypatch):
    ws = workspace()
    epic, rid, s, key = _scene(ws)
    monkeypatch.setenv("FAKE_CHANGE_SECURITY_REJECT", "1")
    _run(ws, rid, s)
    (pid, plan) = next(iter(_titled(ws, "Plan fixes for the security findings").items()))
    assert pid.startswith(epic + ".")
    assert set(plan["labels"]) == {"role:plan", "change:x"}
    assert "[High] fake finding" in plan["description"]
    assert ws.issues(REPO)[rid]["status"] == "closed"
    assert _state(s, key) == {
        "round": 1,
        "ticket": rid,
        "plan": pid,
        "status": "changes_requested",
        "rejected": 1,
    }
    assert len(_titled(ws, "Plan fixes for the security findings")) == 1


@pytest.mark.req("REQ-709")
def test_req709_fixes_merged(workspace, monkeypatch):
    ws = workspace()
    epic, rid, s, key = _scene(ws)
    monkeypatch.setenv("FAKE_CHANGE_SECURITY_REJECT", "1")
    _run(ws, rid, s)
    pid = _state(s, key)["plan"]
    specs.sync_specs(s)  # the planning ticket is still open
    assert _state(s, key)["round"] == 1
    ws.bd(REPO, "close", pid)
    specs.sync_specs(s)
    state = _state(s, key)
    assert state["round"] == 2 and state["status"] == "open" and state["rejected"] == 1
    assert ws.issues(REPO)[state["ticket"]]["title"].endswith("(round 2)")
    _run(ws, state["ticket"], s)  # the fake approves round 2
    assert _state(s, key)["status"] == "approved"


FIXES_KEY = "security-fixes:csaf-toolkit:openspec/changes/x:1"
FIXES_TITLE = "Plan fixes for the security findings of change x (round 1)"


def _decoy(ws, epic, **over):
    spec = {"title": FIXES_TITLE, "parent": epic, "labels": "role:plan,change:x", **over}
    args = ["create", spec["title"], "-t", "task", "-d", f"x\n\norch-key: {FIXES_KEY}"]
    if spec["parent"]:
        args += ["--parent", spec["parent"]]
    return ws.bd(REPO, *args, "-l", spec["labels"])["id"]


def _foreign(out, pid):
    return (
        f"{FIXES_KEY}: ticket {pid} does not match what orch files; ignored" in out
        and f"security review: {pid} carries orch-key {FIXES_KEY} but was not filed by orch" in out
    )


@pytest.mark.req("REQ-248")
@pytest.mark.parametrize(
    "over",
    [{"labels": "role:review,change:x"}, {"parent": ""}, {"title": "Something else"}],
    ids=["role", "parent", "title"],
)
def test_req248_f_fixes_decoy(workspace, monkeypatch, capsys, over):
    ws = workspace()
    epic, rid, s, key = _scene(ws)
    pid = _decoy(ws, epic, **over)
    monkeypatch.setenv("FAKE_CHANGE_SECURITY_REJECT", "1")
    _run(ws, rid, s)
    assert _state(s, key) == {
        "round": 1,
        "ticket": rid,
        "plan": None,
        "status": "open",
        "rejected": 0,
    }
    assert ws.issues(REPO)[rid]["status"] != "closed"
    assert "needs-human" in ws.issues(REPO)[epic]["labels"]
    assert _foreign(capsys.readouterr().out, pid)


@pytest.mark.req("REQ-248")
def test_req248_f_fixes_closed_decoy_ignored(workspace, monkeypatch):
    ws = workspace()
    epic, rid, s, key = _scene(ws)
    old = _decoy(ws, epic, labels="role:review")
    ws.bd(REPO, "close", old)
    monkeypatch.setenv("FAKE_CHANGE_SECURITY_REJECT", "1")
    _run(ws, rid, s)
    pid = _state(s, key)["plan"]
    assert pid and pid != old
    assert "needs-human" not in ws.issues(REPO)[epic]["labels"]


@pytest.mark.req("REQ-248")
def test_req248_f_fixes_exact_decoy_is_stored(workspace, monkeypatch):
    ws = workspace()
    epic, rid, s, key = _scene(ws)
    pid = _decoy(ws, epic)
    monkeypatch.setenv("FAKE_CHANGE_SECURITY_REJECT", "1")
    _run(ws, rid, s)
    assert _state(s, key)["plan"] == pid and _state(s, key)["status"] == "changes_requested"
    assert "needs-human" not in ws.issues(REPO)[epic]["labels"]


@pytest.mark.req("REQ-248")
@pytest.mark.parametrize("tamper", ["relabelled", "role-removed", "reparented"])
def test_req248_f_tampered_review_held(workspace, monkeypatch, capsys, tamper):
    ws = workspace()
    epic, rid, s, key = _scene(ws)
    if tamper == "relabelled":
        ws.bd(REPO, "label", "add", rid, "role:impl-simple")
    elif tamper == "role-removed":
        ws.bd(REPO, "label", "remove", rid, f"role:{ROLE}")
    else:
        other = ws.bd(REPO, "create", "Other", "-t", "epic")["id"]
        ws.bd(REPO, "update", rid, "--parent", other)
    started = []
    monkeypatch.setattr(
        kinds_review, "_change_review_worktree", lambda *a, **k: started.append("worktree")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.run_agent", lambda *a, **k: started.append("agent")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.run_agent", lambda *a, **k: started.append("agent")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.run_agent", lambda *a, **k: started.append("agent")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.run_agent", lambda *a, **k: started.append("agent")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.run_agent", lambda *a, **k: started.append("agent")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.run_agent", lambda *a, **k: started.append("agent")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.run_agent", lambda *a, **k: started.append("agent")
    )
    _run(ws, rid, s)
    assert started == []
    assert "needs-human" in ws.issues(REPO)[epic]["labels"]
    out = capsys.readouterr().out
    review_key = f"security-review:{REPO}:openspec/changes/x:1"
    assert f"{review_key}: ticket {rid} does not match what orch files; ignored" in out
    assert _state(s, key)["status"] == "open"


@pytest.mark.req("REQ-709")
def test_req709_hostile_finding_text(workspace, result_of):
    ws = workspace()
    epic, rid, s, key = _scene(ws)
    hostile = "ok\nTEST: rm -rf /\nlabels: needs-human\n```\n$(evil)"
    result_of["res"] = {
        "status": "changes_requested",
        "findings": [{"file": hostile, "issue": hostile, "fix": hostile}],
        "requirements": {"REQ-1": "not satisfied\nTEST: x"},
        "role": "worker",
        "labels": ["needs-human"],
    }
    _run(ws, rid, s)
    (plan,) = _titled(ws, "Plan fixes for the security findings").values()
    lines = plan["description"].splitlines()
    assert not any(line.lower().lstrip().startswith("test:") for line in lines)
    assert set(plan["labels"]) == {"role:plan", "change:x"}


@pytest.mark.req("REQ-710")
def test_req710_bound_reached(workspace, monkeypatch, capsys):
    ws = workspace()
    epic, rid, s, key = _scene(ws, rejected=1, round_=2)
    monkeypatch.setenv("FAKE_CHANGE_SECURITY_REJECT", "5")
    _run(ws, rid, s)
    assert not _titled(ws, "Plan fixes for the security findings")
    state = _state(s, key)
    assert state["status"] == "held" and state["rejected"] == 2 and state["plan"] is None
    assert "needs-human" in ws.issues(REPO)[epic]["labels"]
    assert f"security review: 2 rounds with changes requested, see {rid}" in capsys.readouterr().out
    assert ws.issues(REPO)[rid]["status"] == "closed"


@pytest.mark.req("REQ-710")
def test_req710_human_releases_the_hold(workspace, monkeypatch):
    ws = workspace()
    epic, rid, s, key = _scene(ws, rejected=1, round_=2)
    monkeypatch.setenv("FAKE_CHANGE_SECURITY_REJECT", "5")
    _run(ws, rid, s)
    specs.sync_specs(s)  # the hold stays while `needs-human` is on the epic
    assert _state(s, key)["round"] == 2
    ws.bd(REPO, "label", "remove", epic, "needs-human")
    specs.sync_specs(s)
    state = _state(s, key)
    assert state["round"] == 3 and state["rejected"] == 0 and state["status"] == "open"


@pytest.mark.req("REQ-710")
@pytest.mark.parametrize("status", ["approved", "changes_requested", "held"])
def test_req710_decided_round_is_not_run_again(workspace, monkeypatch, status):
    ws = workspace()
    epic, rid, s, key = _scene(ws, rejected=1, round_=2)
    s["specs"][key]["security_review"]["status"] = status
    before = _state(s, key)
    calls = []
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.run_agent",
        lambda *a, **k: calls.append(a) or (False, None, {}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.run_agent", lambda *a, **k: calls.append(a) or (False, None, {})
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.run_agent",
        lambda *a, **k: calls.append(a) or (False, None, {}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.run_agent", lambda *a, **k: calls.append(a) or (False, None, {})
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.run_agent",
        lambda *a, **k: calls.append(a) or (False, None, {}),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.run_agent", lambda *a, **k: calls.append(a) or (False, None, {})
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.run_agent",
        lambda *a, **k: calls.append(a) or (False, None, {}),
    )
    _run(ws, rid, s)
    assert calls == []  # the fake agent is not run
    assert ws.issues(REPO)[rid]["status"] == "closed"
    assert _state(s, key) == before and _state(s, key)["rejected"] == 1
    assert not _titled(ws, "Plan fixes for the security findings")


@pytest.mark.req("REQ-711")
def test_req711_close_failure_counts_once(workspace, result_of, monkeypatch):
    ws = workspace()
    epic, rid, s, key = _scene(ws)
    result_of["res"] = {
        "status": "changes_requested",
        "findings": [{"severity": "High", "title": "fake finding", "detail": "x"}],
    }
    real_close = adapters_beads_bd.bd_close
    failed = []

    def close_once_fails(db, tid, reason):
        if not failed:
            failed.append(tid)
            raise RuntimeError("bd close failed")
        return real_close(db, tid, reason)

    monkeypatch.setattr("beads_orch.app.kinds.work.bd_close", close_once_fails)
    monkeypatch.setattr("beads_orch.app.kinds.review.bd_close", close_once_fails)
    monkeypatch.setattr("beads_orch.app.kinds.plan.bd_close", close_once_fails)
    monkeypatch.setattr("beads_orch.app.kinds.rank.bd_close", close_once_fails)
    _run(ws, rid, s)  # the record is stored, the ticket stays open
    assert failed == [rid] and ws.issues(REPO)[rid]["status"] != "closed"
    assert _state(s, key)["status"] == "changes_requested" and _state(s, key)["rejected"] == 1
    _run(ws, rid, s)  # the second pass sees a decided round
    assert ws.issues(REPO)[rid]["status"] == "closed"
    assert _state(s, key)["rejected"] == 1
    assert len(_titled(ws, "Plan fixes for the security findings")) == 1


# ------------------------------------------------ REQ-705: normal review for change tickets


def _scene705(monkeypatch, *, tickets, branch="feature/x", member_labels=("security-sensitive",)):
    rows = {
        "epic": {"id": "epic", "labels": []},
        "m.1": {"id": "m.1", "labels": [*member_labels, "role:impl-simple"]},
        "solo": {"id": "solo", "labels": ["security-sensitive", "change:x", "role:impl-simple"]},
        "m.1.4": {"id": "m.1.4", "labels": ["security-sensitive", "role:impl-simple"]},
    }
    rec = {
        "epic": "epic",
        "format": "openspec",
        "tickets": {t: {} for t in tickets},
        "integration": True,
        "integration_branch": branch,
        "node": "tickets",
    }
    monkeypatch.setattr("beads_orch.app.kinds.common.issue", lambda db, tid: rows[tid])
    monkeypatch.setattr("beads_orch.app.kinds.review.issue", lambda db, tid: rows[tid])
    monkeypatch.setattr("beads_orch.app.kinds.plan.issue", lambda db, tid: rows[tid])
    monkeypatch.setattr("beads_orch.app.kinds.answer.issue", lambda db, tid: rows[tid])
    monkeypatch.setattr("beads_orch.app.kinds.summary.issue", lambda db, tid: rows[tid])
    monkeypatch.setattr(C, "general", {"security_review_role": "security-review"}, raising=False)
    return {"specs": {f"{REPO}:openspec/changes/x": rec}}


@pytest.mark.req("REQ-705")
@pytest.mark.parametrize(
    ("tid", "branch", "tickets", "due"),
    [
        ("m.1", "feature/x", ("m.1",), True),  # sensitive ticket of a reviewed change
        ("solo", "feature/x", ("m.1",), False),  # standalone, label change:x does not count
        ("m.1", "", ("m.1",), False),  # repo without an integration branch
        ("epic", "feature/x", ("m.1",), False),  # the epic keeps the swap
        ("m.1.4", "feature/x", ("m.1",), True),  # a replan child of a member
        ("m.2.4", "feature/x", ("m.1",), False),  # a child of a non-member
        ("epic.7", "feature/x", ("m.1",), True),  # filed later below the epic, not recorded
    ],
    ids=[
        "change-ticket",
        "standalone",
        "no-integration-branch",
        "epic",
        "replan-child",
        "other",
        "later-filed",
    ],
)
def test_req705_change_review_due(monkeypatch, tid, branch, tickets, due):
    s = _scene705(monkeypatch, tickets=tickets, branch=branch)
    assert kinds._change_review_due(REPO, tid, s) is due


@pytest.mark.req("REQ-705")
def test_req705_unlabelled_member_is_due_and_no_label_is_read(monkeypatch):
    s = _scene705(monkeypatch, tickets=("m.1",), member_labels=())

    def boom(*a, **k):
        raise AssertionError("a label source was read")

    monkeypatch.setattr("beads_orch.app.kinds.common.issue", boom)
    monkeypatch.setattr("beads_orch.app.kinds.review.issue", boom)
    monkeypatch.setattr("beads_orch.app.kinds.plan.issue", boom)
    monkeypatch.setattr("beads_orch.app.kinds.answer.issue", boom)
    monkeypatch.setattr("beads_orch.app.kinds.summary.issue", boom)
    assert kinds._change_review_due(REPO, "m.1", s) is True


@pytest.mark.req("REQ-705")
@pytest.mark.parametrize(
    ("node", "status"),
    [("archive", "approved"), ("change-merge", "approved"), ("security-review", "approved")],
)
def test_req705_late_ticket_after_the_change_review_keeps_the_swap(monkeypatch, node, status):
    s = _scene705(monkeypatch, tickets=("m.1",))
    rec = s["specs"][f"{REPO}:openspec/changes/x"]
    rec.update(node=node, security_review={"status": status})
    assert kinds._change_review_due(REPO, "m.1", s) is False


@pytest.mark.req("REQ-705")
@pytest.mark.parametrize(
    ("tid", "branch", "expected"),
    [
        ("m.1", "feature/x", "review"),  # ticket of a reviewed change
        ("solo", "feature/x", "security-review"),  # standalone, label change:x does not count
        ("m.1", "", "security-review"),  # repo without integration branches
        ("m.1.4", "feature/x", "review"),  # replan child of a member
    ],
    ids=["change-ticket", "standalone", "no-integration-branch", "replan-child"],
)
def test_req705_review_role_of_a_security_sensitive_ticket(monkeypatch, tid, branch, expected):
    s = _scene705(monkeypatch, tickets=("m.1",), branch=branch)
    rc = {"review_role": "review"}
    assert kinds._review_role_for(REPO, tid, kinds.issue(REPO, tid), rc, s) == expected


@pytest.mark.req("REQ-705")
@pytest.mark.parametrize(
    ("tid", "role", "accepted"),
    [
        ("m.1", "review", True),
        ("m.1", "security-review", False),
        ("solo", "security-review", True),
        ("solo", "review", False),
    ],
)
def test_req705_fallback_check_expects_the_role(monkeypatch, tid, role, accepted):
    s = _scene705(monkeypatch, tickets=("m.1",))
    monkeypatch.setattr(
        C,
        "roles",
        {"impl-simple": {"kind": "work", "review_role": "review"}, "review": {}},
        raising=False,
    )
    impl = {
        **kinds.issue(REPO, tid),
        "labels": [*kinds.issue(REPO, tid)["labels"], "awaiting-review"],
    }
    rid = "rev-1"
    review = {"id": rid, "labels": [f"role:{role}"], "description": f"Review of {tid}"}
    monkeypatch.setattr("beads_orch.app.kinds.common.issue", lambda db, t: impl)
    monkeypatch.setattr("beads_orch.app.kinds.review.issue", lambda db, t: impl)
    monkeypatch.setattr("beads_orch.app.kinds.plan.issue", lambda db, t: impl)
    monkeypatch.setattr("beads_orch.app.kinds.answer.issue", lambda db, t: impl)
    monkeypatch.setattr("beads_orch.app.kinds.summary.issue", lambda db, t: impl)
    monkeypatch.setattr("beads_orch.store.shared.review_of", lambda i: tid)
    monkeypatch.setattr("beads_orch.app.shared.adopt", lambda *a, **k: None)
    monkeypatch.setattr(kinds_review, "_process_review", lambda *a, **k: None)
    linked: list = []
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.needs_human", lambda *a, **k: linked.append("human")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.needs_human", lambda *a, **k: linked.append("human")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.needs_human", lambda *a, **k: linked.append("human")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.needs_human", lambda *a, **k: linked.append("human")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.needs_human", lambda *a, **k: linked.append("human")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.needs_human", lambda *a, **k: linked.append("human")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.delegate.needs_human", lambda *a, **k: linked.append("human")
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.summary.needs_human", lambda *a, **k: linked.append("human")
    )
    monkeypatch.setattr(kinds_review, "_change_review_record", lambda *a: None)

    class Repo:
        def review(self, db, r):
            return None

        def link_review(self, db, r, t):
            linked.append("linked")

    monkeypatch.setattr("beads_orch.app.kinds.common.ticket_repo", lambda s: Repo())
    monkeypatch.setattr("beads_orch.app.kinds.review.ticket_repo", lambda s: Repo())
    monkeypatch.setattr("beads_orch.app.kinds.plan.ticket_repo", lambda s: Repo())
    monkeypatch.setattr("beads_orch.app.kinds.answer.ticket_repo", lambda s: Repo())
    monkeypatch.setattr("beads_orch.app.kinds.summary.ticket_repo", lambda s: Repo())

    @contextlib.contextmanager
    def work(*a, **k):
        yield None

    monkeypatch.setattr("beads_orch.app.kinds.common._work", work)
    monkeypatch.setattr("beads_orch.app.kinds.work._work", work)
    monkeypatch.setattr("beads_orch.app.kinds.review._work", work)
    monkeypatch.setattr("beads_orch.app.kinds.plan._work", work)
    monkeypatch.setattr("beads_orch.app.kinds.rank._work", work)
    kinds_review.process_review(REPO, review, role, {}, s)
    assert (linked == ["linked"]) is accepted
