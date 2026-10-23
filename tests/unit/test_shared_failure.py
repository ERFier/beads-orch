"""Pure matching of gate failures against tickets' own TEST: and Files: text."""

from __future__ import annotations

import pytest

from beads_orch import gitops
from beads_orch.config import C
from beads_orch.gitops import FixCandidate


@pytest.mark.parametrize(
    "failing, changed, candidates, ready_order, expected",
    [
        ([], [], [FixCandidate("x.1", "a.py", "")], [], None),
        (["a.py::t"], ["a.py"], [FixCandidate("x.1", "a.py", "")], [], None),
        (["a.py::t"], [], [], [], None),
        (["a.py::t", "b.py::t"], [], [FixCandidate("x.1", "a.py", "")], [], None),
        (
            ["a.py::t", "a.py::other"],
            ["src/a.py"],
            [FixCandidate("x.1", "pytest a.py::t", "")],
            [],
            "x.1",
        ),
        (["a.py::t"], [], [FixCandidate("x.1", "", "Files: a.py (new),")], [], "x.1"),
        (
            ["a.py::t", "b.py::t"],
            [],
            [FixCandidate("x.1", "", "  fIlEs:\n - a.py\n * b.py\nOther: c.py")],
            [],
            "x.1",
        ),
        (["a.py::t"], [], [FixCandidate("x.1", "a.py.extra", "")], [], None),
        (
            ["a.py::t"],
            [],
            [FixCandidate("x.3", "a.py", ""), FixCandidate("x.22.1", "a.py", "")],
            ["x.22.1", "x.3"],
            "x.22.1",
        ),
        (
            ["a.py::t"],
            [],
            [FixCandidate("x.22.1", "a.py", ""), FixCandidate("x.3", "a.py", "")],
            [],
            "x.3",
        ),
        (
            ["a.py::t", "b.py::t"],
            [],
            [FixCandidate("x.1", "a.py", "Files: b.py")],
            [],
            "x.1",
        ),
    ],
    ids=[
        "no-ids",
        "changed-failing-file",
        "no-candidate",
        "partial-match",
        "test-command",
        "files-inline",
        "files-list",
        "prefix-only",
        "ready-order",
        "numeric-id-order",
        "test-and-files-union",
    ],
)
def test_req95_i_shared_failure_fix(failing, changed, candidates, ready_order, expected):
    assert gitops.shared_failure_fix(failing, changed, candidates, ready_order) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("tests/e2e/test_pause.py::test_x", ["tests/e2e/test_pause.py"]),
        ("docs/x.md (new),", ["docs/x.md", "new"]),
        ("./a.py", ["a.py"]),
        ("`a.py`; 'b.py': a.py. \"c.py\"", ["a.py", "b.py", "c.py"]),
        (" ".join(f"f{i}.py" for i in range(10**5)), [f"f{i}.py" for i in range(100)]),
    ],
    ids=["test-id", "annotation", "relative-path", "dedup-and-punctuation", "token-limit"],
)
def test_path_tokens(text, expected):
    assert gitops.path_tokens(text) == expected


@pytest.mark.parametrize(
    "description, expected",
    [
        ("No files here", []),
        (
            " Files: a.py\n - b.py\n * c.py\nOther\n - d.py\nFiles: e.py",
            ["a.py", "-", "b.py", "*", "c.py"],
        ),
        ("Files: a.py\n\n - b.py", ["a.py"]),
    ],
)
def test_files_paths(description, expected):
    assert gitops.files_paths(description) == expected


@pytest.mark.parametrize(
    "why, expected",
    [
        (
            "Acceptance gate failed (c). Failing tests: a.py::t, $(touch x), -x, tést. "
            "Reproduce with: c.",
            ["a.py::t"],
        ),
        ("Acceptance gate failed (c).\nFailing tests: a.py::t. Reproduce with: c.", []),
        (
            "Failing tests: "
            + ", ".join(f"a.py::t{i}" for i in range(15))
            + ". Reproduce with: c.",
            [f"a.py::t{i}" for i in range(10)],
        ),
    ],
    ids=["unsafe-ids", "second-line", "id-limit"],
)
def test_req95_h_finding_test_ids(why, expected):
    assert gitops.finding_test_ids(why) == expected


@pytest.mark.parametrize(
    "description, expected",
    [
        ("Other\n  tEsT: `pytest a.py::t`\nTEST: ignored", "pytest a.py::t"),
        ("TEST: ``\nTEST: ignored", ""),
        ("No test line", ""),
        (None, ""),
    ],
)
def test_test_line_matches_test_cmd(monkeypatch, description, expected):
    monkeypatch.setattr(
        C,
        "repos",
        {"db": {"attempt_test_command": "attempt", "test_command": "full"}},
        raising=False,
    )
    ticket = {"description": description}
    assert gitops.test_line(ticket) == expected
    assert gitops.test_cmd(ticket, "db") == (
        expected if description and "TEST:" in description.upper() else "attempt"
    )
