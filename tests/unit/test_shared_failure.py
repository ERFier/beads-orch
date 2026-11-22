"""Pure matching of gate failures against tickets' own TEST: and Files: text."""

from __future__ import annotations

import pytest

from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.app.gitops import FixCandidate
from beads_orch.platform.config import C
from beads_orch.services import gate as gate_policy
from tests.linearity import assert_linear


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
    assert gate_policy.finding_test_ids(why) == expected


@pytest.mark.parametrize(
    "ticket, expected",
    [
        ({"metadata": {"test": " `pytest a.py::t` "}}, "pytest a.py::t"),
        ({"metadata": {"test": "``"}}, ""),
        ({"description": "Other\n  tEsT: `pytest a.py::t`\nTEST: ignored"}, None),
        ({"description": None}, None),
    ],
)
def test_gate_command_matches_test_cmd(monkeypatch, ticket, expected):
    monkeypatch.setattr(
        C,
        "repos",
        {"db": {"attempt_test_command": "attempt", "test_command": "full"}},
        raising=False,
    )
    found = gates.gate_command(ticket)
    assert (found[0] if found else None) == expected
    assert gates.test_cmd(ticket, "db") == ("attempt" if expected is None else expected)


def test_req95_h_huge_first_line_is_linear():
    # Cost at two sizes, never an absolute CPU limit (see tests/linearity.py).
    assert_linear(
        lambda why: gate_policy.finding_test_ids(why),
        lambda n: "Failing tests: " + "a" * n,
        10**4,
        10**6,
    )
    assert_linear(
        lambda why: gate_policy.finding_test_ids(why),
        lambda n: "x" * n + "\nFailing tests: a.py::t. Reproduce with: c.",
        10**4,
        10**6,
    )
    # Repeated markers without a closing ". Reproduce with: " must not rescan the line per marker.
    assert_linear(
        lambda why: gate_policy.finding_test_ids(why),
        lambda n: ("Failing tests: " * (n // 15 + 1))[:n],
        10**4,
        10**6,
    )
    assert gate_policy.finding_test_ids("Failing tests: " + "a" * 10**6) == []
    assert (
        gate_policy.finding_test_ids("x" * 10**6 + "\nFailing tests: a.py::t. Reproduce with: c.")
        == []
    )
    assert gate_policy.finding_test_ids(("Failing tests: " * 66667)[: 10**6]) == []


def test_req95_i_candidate_text_is_compared_only(monkeypatch, tmp_path):
    import builtins
    import subprocess

    calls = []
    real_popen, real_open = subprocess.Popen, builtins.open

    def popen(*a, **k):
        calls.append(("popen", a))
        return real_popen(*a, **k)

    def opened(*a, **k):
        calls.append(("open", a))
        return real_open(*a, **k)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(builtins, "open", opened)
    candidates = [
        FixCandidate("x.1", "$(touch pwned) tests/e2e/test_pause.py", ""),
        FixCandidate(
            "x.2", "", "Files: --upload-pack=x, ../../etc/passwd, tests/e2e/test_pause.py"
        ),
    ]
    assert gitops.shared_failure_fix(["tests/e2e/test_pause.py::t"], [], candidates, []) == "x.1"
    assert (
        gitops.shared_failure_fix(["tests/e2e/test_pause.py::t"], [], candidates[1:], []) == "x.2"
    )

    def work(big):
        assert gitops.shared_failure_fix(["f150.py::t"], [], [big], []) is None
        assert len(gitops.files_paths(big.description)) == 100
        assert gitops.shared_failure_fix(["f100.py::t"], [], [big], []) is None
        assert gitops.shared_failure_fix(["f99.py::t"], [], [big], []) == "x.3"

    def make(n):
        return FixCandidate("x.3", "", "Files: " + " ".join(f"f{i}.py" for i in range(n)))

    # Parsing is capped at 100 tokens and linear in the text; no absolute CPU limit.
    assert_linear(work, make, 200, 2 * 10**4)
    assert calls == []
    assert not (tmp_path / "pwned").exists()


def test_reproduce_command_is_taken_from_the_first_line_only():
    red = 'echo "FAILED tests/other.py::test_a"; test ! -f bad.txt'
    own = f"Acceptance gate failed ({red}). Failing tests: tests/other.py::test_a. "
    own += f"Reproduce with: {red}."
    assert gitops._reproduce_command(own) == red
    assert gitops._reproduce_command(own + "\ntail") == red
    assert gitops._reproduce_command("x\n" + own) is None
