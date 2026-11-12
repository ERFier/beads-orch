from __future__ import annotations

import hashlib
from datetime import UTC
from types import SimpleNamespace

import pytest

from beads_orch.adapters.git import ops
from beads_orch.app import gitops
from beads_orch.app import gitops as app_gitops
from beads_orch.app.pipeline import human
from beads_orch.store.runs import runs, stored

from .entry_ctx import EntryContext


@pytest.mark.req("REQ-157")
def test_candidates_line_yields_both_ids():
    text = "Candidates: beads-orch-a1, beads-orch-b2\n"
    assert app_gitops.parse_candidates_line(text) == (["beads-orch-a1", "beads-orch-b2"], [])


@pytest.mark.req("REQ-157")
def test_free_text_is_never_scanned():
    text = "Out of scope: beads-orch-b3d.\n\nCandidates: beads-orch-a1\n"
    assert app_gitops.parse_candidates_line(text) == (["beads-orch-a1"], [])


@pytest.mark.req("REQ-157")
def test_malformed_ids_are_dropped():
    ids, dropped = app_gitops.parse_candidates_line("Candidates: --all, -h, a;b, x")
    assert ids == ["x"]
    assert dropped == ["--all", "-h", "a;b"]


@pytest.mark.req("REQ-157")
def test_only_first_line_counts():
    text = "Candidates: a1\nCandidates: b2\n"
    assert app_gitops.parse_candidates_line(text) == (["a1"], [])


@pytest.mark.req("REQ-157")
def test_at_most_fifty_ids_and_duplicates_once():
    line = "Candidates: " + " ".join(f"t{i}" for i in range(60)) + " t0 t1"
    ids, dropped = app_gitops.parse_candidates_line(line)
    assert ids == [f"t{i}" for i in range(50)]
    assert dropped == [f"t{i}" for i in range(50, 60)]


@pytest.mark.req("REQ-157")
def test_long_dropped_part_is_cut():
    ids, dropped = app_gitops.parse_candidates_line("Candidates: " + "a;" * 100)
    assert ids == []
    assert dropped == ["a;" * 40]


@pytest.mark.req("REQ-157")
def test_no_line_is_empty():
    assert app_gitops.parse_candidates_line("nothing here\n") == ([], [])


@pytest.mark.req("REQ-157")
def test_empty_line_does_not_capture_next_line():
    text = "Candidates:\nOut of scope: beads-orch-b3d\n"
    assert app_gitops.parse_candidates_line(text) == ([], [])


@pytest.mark.req("REQ-157")
def test_whitespace_only_value_does_not_capture_prose():
    text = "Candidates:   \n\nbeads-orch-b3d is out of scope\n"
    assert app_gitops.parse_candidates_line(text) == ([], [])


def _ctx(key):
    from datetime import datetime

    e = stored(runs({}).run("pipeline", "db"))
    e["change"] = key
    e["name"] = key.rsplit("/", 1)[-1]
    return EntryContext(
        db="db",
        step="close-candidates",
        arg="",
        index=0,
        entry=e,
        data={},
        cfg={},
        s={},
        now=datetime(2026, 1, 1, tzinfo=UTC),
    )


@pytest.mark.req("REQ-506")
def test_req506_pipeline_after_the_batch(monkeypatch):
    logs = []
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", logs.append)

    def no_candidates(*a):
        raise AssertionError("looked for candidates")

    monkeypatch.setattr("beads_orch.app.pipeline.human.change_candidates", no_candidates)
    out = human._close_candidates(_ctx("db:bug-batch/gate-bugs"))
    assert out.state == "done"
    assert logs == ["close-candidates: nothing to do for bug batch gate-bugs"]


def test_bug_batch_change_name():
    from beads_orch.platform.util import change_name_of

    assert change_name_of("db:bug-batch/gate-bugs") == "bugs-gate-bugs"
    assert change_name_of("db:openspec/changes/x") == "x"


def test_change_named_bugs_x_is_not_a_bug_batch(monkeypatch):
    logs = []
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.change_candidates", lambda *a: [])
    out = human._close_candidates(_ctx("db:openspec/changes/bugs-x"))
    assert out.message == "no candidates named"
    assert logs == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Coverage: a1 full\n", ("full", "")),
        ("Coverage: a1 partial: step 2 (SQLite) remains\n", ("partial", "step 2 (SQLite) remains")),
        ("Candidates: a1\n", ("full", "")),
        ("Candidates: a1\n\n## Non-goals\n- a1: SQLite is a non-goal\n", ("partial", "")),
        ("Candidates: a1\nCoverage: a1 full\na1 later steps are a non-goal\n", ("full", "")),
        ("Non-goal: a10 later\nCandidates: a1, a10\n", ("full", "")),
        ("Non-goal: a1. SQLite later\n", ("partial", "")),
        ("Deferral: a1 SQLite support\n", ("partial", "")),
        # the only deferral naming a1 is an example in a fence: nothing is declared, so a1 is full
        ("Candidates: a1\n```md\n- a1: SQLite is deferred\n```\n", ("full", "")),
        ("Candidates: a1\n~~~md\n- a1: SQLite is deferred\n~~~\n", ("full", "")),
        ("Coverage: a1 full\nCoverage: a1 partial: step 2\n", ("partial", "step 2")),
        ("Coverage: a1 partial: step 2\nCoverage: a1 full\n", ("partial", "step 2")),
        ("Coverage: a1 full (except step 2 remains)\n", ("partial", "(except step 2 remains)")),
        ("Coverage: a1 full: but SQLite is deferred\n", ("partial", "but SQLite is deferred")),
        ("Coverage: a1 full-ish\n", ("partial", "ish")),
        ("Coverage: a1 full\n- Coverage: a1 partial: x\n", ("partial", "x")),
        ("```\nCoverage: a1 full\n```\nCoverage: a1 partial: x\n", ("partial", "x")),
        ("~~~md\nCoverage: a1 partial: x\n~~~\nCoverage: a1 full\n", ("full", "")),
    ],
)
def test_candidate_coverage_declaration(text, expected):
    assert gitops.candidate_coverage(text, ["a1"]) == {"a1": expected}


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("Coverage: a1 full\nCoverage: b2 partial: step 2\n", None),
        ("Coverage: a1 full\n", "coverage not declared for b2"),
        ("Candidates: a1, b2\n", "coverage not declared for a1, b2"),
        ("Coverage: a1 full\nCoverage: b2 partial\n", "partial without the part that remains"),
        ("Coverage: a1 full\nCoverage: b2 most: x\n", "neither full nor partial"),
        (
            "Coverage: a1 full\nCoverage: a1 full\nCoverage: b2 full\n",
            "a1 is declared more than once",
        ),
        (
            "Coverage: a1 full\nCoverage: a1 partial: x\nCoverage: b2 full\n",
            "a1 is declared more than once",
        ),
        ("Coverage: a1 full (except step 2)\nCoverage: b2 full\n", "a1 is full with a remainder"),
        ("Coverage: a1 full: but later\nCoverage: b2 full\n", "a1 is full with a remainder"),
        ("Coverage: a1 full-ish\nCoverage: b2 full\n", "a1 is full with a remainder"),
        ("Coverage: a1 full\n- Coverage: a1 partial: x\nCoverage: b2 full\n", "more than once"),
        ("Coverage: a1 full\n> Coverage: b2 full\n", "b2 is not on a line of its own"),
        ("```\nCoverage: a1 full\n```\nCoverage: a1 full\nCoverage: b2 full\n", None),
        ("```\nCoverage: a1 full\n```\nCoverage: b2 full\n", "coverage not declared for a1"),
    ],
)
def test_coverage_problem_gate(text, problem):
    got = gitops.coverage_problem(text, ["a1", "b2"])
    assert (got is None) if problem is None else (got is not None and problem in got)


def test_fenced_coverage_example_does_not_close_a_deferred_candidate(monkeypatch):
    # the example in the fence is not a declaration; the non-goal makes a1 partial
    text = (
        "Candidates: a1\n\n"
        "## Example\n```md\nCoverage: a1 full\n```\n\n"
        "## Non-goals\n- a1: SQLite is deferred to a later change\n"
    )
    assert gitops.coverage_problem(text, ["a1"]) == "coverage not declared for a1"
    assert gitops.candidate_coverage(text, ["a1"]) == {"a1": ("partial", "")}

    closed, notes = [], []
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.change_candidates", lambda *a: ["a1"])
    monkeypatch.setattr("beads_orch.app.pipeline.human.change_proposal_text", lambda *a: text)
    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.human.is_candidate", lambda i: True)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.is_candidate", lambda i: True)
    monkeypatch.setattr("beads_orch.app.pipeline.run.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.human.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.release.base_of", lambda db: "develop")
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.bd_close", lambda db, tid, reason: closed.append(tid)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.bd_close", lambda db, tid, reason: closed.append(tid)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.comment_add", lambda db, tid, text: notes.append((tid, text))
    )
    out = human._close_candidates(_ctx("db:openspec/changes/x"))
    assert closed == []
    assert [t for t, _ in notes] == ["a1"]
    assert out.message == "closed 0 candidates, kept 1 open (partly covered)"


def test_ordered_list_fenced_coverage_example_does_not_close_a_deferred_candidate():
    text = (
        "Candidates: a1\n\n"
        "1. Example:\n\n   1. ```md\n   Coverage: a1 full\n   ```\n\n"
        "## Non-goals\n- a1: SQLite is deferred to a later change\n"
    )
    assert gitops.candidate_coverage(text, ["a1"]) == {"a1": ("partial", "")}


def test_coverage_of_an_unreadable_proposal_is_partial_for_every_id():
    assert gitops.candidate_coverage(None, ["a1", "b2"]) == {
        "a1": ("partial", ""),
        "b2": ("partial", ""),
    }


def test_close_candidates_keeps_a_partly_covered_candidate_open(monkeypatch):
    closed, notes = [], []
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.change_candidates", lambda *a: ["a1", "b2"])
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.change_proposal_text",
        lambda *a: "Coverage: a1 partial: step 2\nCoverage: b2 full\n",
    )
    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.human.is_candidate", lambda i: True)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.is_candidate", lambda i: True)
    monkeypatch.setattr("beads_orch.app.pipeline.run.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.human.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.release.base_of", lambda db: "develop")
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.bd_close", lambda db, tid, reason: closed.append(tid)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.bd_close", lambda db, tid, reason: closed.append(tid)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.comment_add", lambda db, tid, text: notes.append((tid, text))
    )
    out = human._close_candidates(_ctx("db:openspec/changes/x"))
    assert closed == ["b2"]
    assert [t for t, _ in notes] == ["a1"] and "Remaining: step 2" in notes[0][1]
    assert out.message == "closed 1 candidates, kept 1 open (partly covered)"

    # a resumed step finds its note on the candidate and adds nothing
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.issue", lambda db, tid: {"comments": [{"text": notes[0][1]}]}
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.issue", lambda db, tid: {"comments": [{"text": notes[0][1]}]}
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.issue",
        lambda db, tid: {"comments": [{"text": notes[0][1]}]},
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.issue",
        lambda db, tid: {"comments": [{"text": notes[0][1]}]},
    )
    human._close_candidates(_ctx("db:openspec/changes/x"))
    assert [t for t, _ in notes] == ["a1"]


def test_close_candidates_keeps_an_undeclared_non_goal_candidate_open(monkeypatch):
    closed, notes = [], []
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.change_candidates", lambda *a: ["a1"])
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.change_proposal_text",
        lambda *a: "Candidates: a1\n\n## Non-goals\n- a1: SQLite is a non-goal\n",
    )
    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.human.is_candidate", lambda i: True)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.is_candidate", lambda i: True)
    monkeypatch.setattr("beads_orch.app.pipeline.run.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.human.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.release.base_of", lambda db: "develop")
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.bd_close", lambda db, tid, reason: closed.append(tid)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.bd_close", lambda db, tid, reason: closed.append(tid)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.comment_add", lambda db, tid, text: notes.append((tid, text))
    )
    out = human._close_candidates(_ctx("db:openspec/changes/x"))
    assert closed == []
    assert "Remaining: not declared" in notes[0][1]
    assert out.message == "closed 0 candidates, kept 1 open (partly covered)"


def _oid(path):
    return hashlib.sha256(path.encode()).hexdigest()


def _tree_answer(files, odd, args):
    """Answer `ls-tree -z --full-tree <rev> -- <path>` and `cat-file blob <oid>` over a dict.

    `files` maps path -> text (a regular 100644 blob); `odd` maps path -> (mode, type)."""
    if args[0] == "ls-tree":
        path = args[-1]
        if path in odd:
            mode, kind = odd[path]
            return SimpleNamespace(returncode=0, stdout=f"{mode} {kind} {_oid(path)}\t{path}\0")
        if path in files:
            return SimpleNamespace(returncode=0, stdout=f"100644 blob {_oid(path)}\t{path}\0")
        return SimpleNamespace(returncode=0, stdout="")
    for path, text in files.items():
        if args[0] == "cat-file" and args[2] == _oid(path):
            return SimpleNamespace(returncode=0, stdout=text)
    return SimpleNamespace(returncode=128, stdout="")


def test_close_candidates_reads_the_proposal_from_the_archive_folder(monkeypatch):
    tree = {
        "openspec/changes/archive/2026-11-04-z/proposal.md": "Coverage: X full\n",
        "openspec/changes/archive/2026-11-03-z/proposal.md": "Coverage: X partial: old\n",
    }

    def fake_git(*args, **kw):
        if args[0] == "ls-tree" and "--name-only" in args:
            dirs = sorted({p.rsplit("/", 1)[0] for p in tree})
            return SimpleNamespace(returncode=0, stdout="\n".join(dirs) + "\n")
        return _tree_answer(tree, {}, args)

    monkeypatch.setattr("beads_orch.app.gitops.git", fake_git)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", fake_git)
    monkeypatch.setattr("beads_orch.app.gitops.git", fake_git)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: "/nowhere")
    entry = {"commit": "a" * 40, "change": "db:openspec/changes/z"}
    assert ops.change_proposal_text("db", entry) == "Coverage: X full\n"

    closed = []
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.change_candidates", lambda *a: ["X"])
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.change_proposal_text",
        lambda *a: ops.change_proposal_text("db", entry),
    )
    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.human.is_candidate", lambda i: True)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.is_candidate", lambda i: True)
    monkeypatch.setattr("beads_orch.app.pipeline.run.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.human.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.release.base_of", lambda db: "develop")
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.bd_close", lambda db, tid, reason: closed.append(tid)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.bd_close", lambda db, tid, reason: closed.append(tid)
    )
    human._close_candidates(_ctx("db:openspec/changes/z"))
    assert closed == ["X"]


# ---- adversarial proposals: the coverage gate fails closed


def test_coverage_of_a_longer_id_does_not_satisfy_its_prefix_id():
    text = "Coverage: x-12 full\nCoverage: x-123 full\n"
    assert gitops.coverage_problem(text, ["x-1"]) == "coverage not declared for x-1"
    assert gitops.coverage_problem(text, ["x-12"]) is None
    # a longer id's partial line does not make the shorter id partial either
    assert gitops.candidate_coverage(
        "Coverage: x-12 partial: all\nCoverage: x-1 full\n", ["x-1"]
    ) == {"x-1": ("full", "")}


def test_coverage_deferral_line_of_a_longer_id_does_not_hold_back_the_prefix_id():
    text = "Non-goal: x-12 later\n"
    assert gitops.candidate_coverage(text, ["x-1", "x-12"]) == {
        "x-1": ("full", ""),
        "x-12": ("partial", ""),
    }


def test_coverage_line_for_an_id_outside_the_batch_is_ignored():
    text = "Coverage: other full\nCoverage: b2 full\n"
    assert gitops.coverage_problem(text, ["a1", "b2"]) == "coverage not declared for a1"
    # an outside id's declaration neither blocks nor changes the batch ids
    assert gitops.coverage_problem("Coverage: other partial\nCoverage: a1 full\n", ["a1"]) is None
    assert gitops.candidate_coverage("Coverage: other partial: x\n", ["a1"]) == {"a1": ("full", "")}


@pytest.mark.parametrize(
    "line", ["coverage: X FULL", "COVERAGE: X Full", "Coverage:X full", "Coverage:   X   full   "]
)
def test_coverage_line_case_and_spacing_variants_read_as_full(line):
    assert gitops.coverage_problem(line + "\n", ["X"]) is None
    assert gitops.candidate_coverage(line + "\n", ["X"]) == {"X": ("full", "")}


def test_coverage_case_variants_of_partial_and_of_the_id():
    assert gitops.candidate_coverage("coverage: X PARTIAL: rest\n", ["X"]) == {
        "X": ("partial", "rest")
    }
    # ids are case-sensitive: `x` does not declare `X`
    assert gitops.coverage_problem("coverage: x FULL\n", ["X"]) == "coverage not declared for X"
    # a case variant still counts as a duplicate
    dup = "Coverage: X full\ncoverage: X FULL\n"
    assert "declared more than once" in (gitops.coverage_problem(dup, ["X"]) or "")


def _close_with(monkeypatch, text, ids=("a1",)):
    closed, notes = [], []
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.change_candidates", lambda *a: list(ids))
    monkeypatch.setattr("beads_orch.app.pipeline.human.change_proposal_text", lambda *a: text)
    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.human.is_candidate", lambda i: True)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.is_candidate", lambda i: True)
    monkeypatch.setattr("beads_orch.app.pipeline.run.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.human.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.release.base_of", lambda db: "develop")
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.bd_close", lambda db, tid, reason: closed.append(tid)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.bd_close", lambda db, tid, reason: closed.append(tid)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.comment_add", lambda db, tid, text: notes.append((tid, text))
    )
    human._close_candidates(_ctx("db:openspec/changes/x"))
    return closed, notes


def test_close_candidates_cleans_and_truncates_the_remainder_in_the_note(monkeypatch):
    text = "Coverage: a1 partial: \x1b[31mred\x1b[0m\x07 " + "y" * 3000 + "\n"
    closed, notes = _close_with(monkeypatch, text)
    assert closed == []
    note = notes[0][1]
    assert "\x1b" not in note and "\x07" not in note
    assert "\n" not in note
    assert len(note) < 1000 and "y" * 100 in note and "y" * 600 not in note


def test_close_candidates_keeps_open_when_a_longer_id_is_partial_and_own_line_conflicts(
    monkeypatch,
):
    text = "Coverage: a1 full\nCoverage: a1 partial: step 2\nCoverage: a10 full\n"
    closed, notes = _close_with(monkeypatch, text, ids=("a1", "a10"))
    assert closed == ["a10"] and [t for t, _ in notes] == ["a1"]


def test_close_candidates_never_closes_when_the_proposal_is_unreadable(monkeypatch):
    closed, notes = _close_with(monkeypatch, None, ids=("a1", "b2"))
    assert closed == [] and [t for t, _ in notes] == ["a1", "b2"]


class _Git:
    """`git ls-tree` + `cat-file blob` over a dict; records the paths listed.

    `odd` maps a path to a non-regular (mode, type), see `_tree_answer`."""

    def __init__(self, files, odd=None):
        self.files, self.odd, self.asked = files, odd or {}, []

    def __call__(self, *args, **kw):
        if args[0] == "ls-tree":
            self.asked.append(args[-1])
        return _tree_answer(self.files, self.odd, args)


def _proposal_problem(monkeypatch, folder, files, ids=("a1",), odd=None):
    g = _Git(files, odd)
    monkeypatch.setattr("beads_orch.app.gitops.git", g)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", g)
    monkeypatch.setattr("beads_orch.app.gitops.git", g)
    monkeypatch.setattr("beads_orch.adapters.git.ops.ref_dir", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.gitops.ref_dir", lambda db: "/nowhere")
    monkeypatch.setattr(
        gitops.app_dispatch,
        "active_proposal",
        lambda s, db: {"ticket": "t1", "candidates": list(ids), "folder": folder},
    )
    return gitops._proposal_coverage("db", "t1", {}, "feature/x"), g


@pytest.mark.parametrize(
    "folder", ["../secret", "openspec/../../x", "a/../..", "-opt", "..", "", None, 5]
)
def test_coverage_refuses_a_folder_outside_the_change_without_reading(monkeypatch, folder):
    files = {"../secret/proposal.md": "Coverage: a1 full\n", "proposal.md": "Coverage: a1 full\n"}
    why, g = _proposal_problem(monkeypatch, folder, files)
    assert why is not None and "coverage not declared for a1" in why
    assert g.asked == []


def test_coverage_proposal_md_missing_falls_back_to_spec_md(monkeypatch):
    f = "openspec/changes/b"
    why, g = _proposal_problem(monkeypatch, f, {f + "/spec.md": "Coverage: a1 full\n"})
    assert why is None and g.asked == [f + "/proposal.md", f + "/spec.md"]
    why, _ = _proposal_problem(monkeypatch, f, {f + "/spec.md": "Candidates: a1\n"})
    assert why is not None and "coverage not declared for a1" in why


def test_coverage_proposal_md_unreadable_or_nested_fails_closed(monkeypatch):
    # only the fake's rc 128 path; real git on a tree exits 0 (see the e2e directory test)
    f = "openspec/changes/b"
    why, _ = _proposal_problem(monkeypatch, f, {})
    assert why is not None and why.startswith("proposal ")
    why, _ = _proposal_problem(monkeypatch, f, {f + "/proposal.md/inner.md": "Coverage: a1 full\n"})
    assert why is not None and "coverage not declared for a1" in why


def test_coverage_proposal_with_bad_declaration_is_reported_cleaned(monkeypatch):
    f = "openspec/changes/b"
    text = "Coverage: a1 partial\n"
    why, _ = _proposal_problem(monkeypatch, f, {f + "/proposal.md": text})
    assert why == "proposal coverage of a1 is partial without the part that remains"


@pytest.mark.parametrize(
    ("record", "expect", "cat"),
    [
        ("040000 tree {o}\tp.md\0", ("not-a-file", None), False),
        ("120000 blob {o}\tp.md\0", ("not-a-file", None), False),
        ("160000 commit {o}\tp.md\0", ("not-a-file", None), False),
        ("100644 blob {o}\tp.md\0", ("text", "body"), True),
        ("100755 blob {o}\tp.md\0", ("text", "body"), True),
        ("", ("absent", None), False),
        ("100644 blob {o}\tother.md\0", ("absent", None), False),
        ("100644 blob zz\tp.md\0", ("absent", None), False),
    ],
)
def test_req676_entry_kinds(monkeypatch, record, expect, cat):
    calls = []

    def fake(*args, **kw):
        calls.append(args[0])
        if args[0] == "ls-tree":
            return SimpleNamespace(returncode=0, stdout=record.format(o="b" * 40))
        return SimpleNamespace(returncode=0, stdout="body")

    monkeypatch.setattr("beads_orch.app.gitops.git", fake)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", fake)
    monkeypatch.setattr("beads_orch.app.gitops.git", fake)
    assert ops._tree_file("/nowhere", "c" * 40, "p.md") == expect
    assert ("cat-file" in calls) is cat


def test_req676_merge_gate_stops_on_non_regular(monkeypatch):
    f = "openspec/changes/b"
    why, g = _proposal_problem(
        monkeypatch,
        f,
        {f + "/spec.md": "Coverage: a1 partial: rest\n"},
        odd={f + "/proposal.md": ("120000", "blob")},
    )
    assert why == f"proposal coverage not readable: {f}/proposal.md is not a regular file"
    assert g.asked == [f + "/proposal.md"]


def test_req676_close_candidates_counts_partial(monkeypatch):
    listed = []
    g = _Git(
        {"openspec/changes/z/spec.md": "Coverage: X full\n"},
        {"openspec/changes/z/proposal.md": ("040000", "tree")},
    )

    def fake(*args, **kw):
        if "--name-only" in args:
            listed.append(args)
        return g(*args, **kw)

    monkeypatch.setattr("beads_orch.app.gitops.git", fake)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", fake)
    monkeypatch.setattr("beads_orch.app.gitops.git", fake)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: "/nowhere")
    entry = {"commit": "a" * 40, "change": "db:openspec/changes/z"}
    assert ops.change_proposal_text("db", entry) is None
    assert listed == []

    closed = []
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.change_candidates", lambda *a: ["X"])
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.change_proposal_text",
        lambda *a: ops.change_proposal_text("db", entry),
    )
    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", lambda db, tid: {})
    monkeypatch.setattr("beads_orch.app.pipeline.human.is_candidate", lambda i: True)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.is_candidate", lambda i: True)
    monkeypatch.setattr("beads_orch.app.pipeline.run.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.human.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.pipeline.release.base_of", lambda db: "develop")
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.bd_close", lambda db, tid, reason: closed.append(tid)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.bd_close", lambda db, tid, reason: closed.append(tid)
    )
    monkeypatch.setattr("beads_orch.app.pipeline.human.comment_add", lambda db, tid, text: None)
    human._close_candidates(_ctx("db:openspec/changes/z"))
    assert closed == []
