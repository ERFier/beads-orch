"""Pure path matching and gate rule choice (REQ-322)."""

from __future__ import annotations

import pytest

from beads_orch import gitops
from beads_orch.gitops import RuleChoice, choose_rules, glob_match


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("docs/**", "docs", True),
        ("docs/**", "docs/a.md", True),
        ("docs/**", "docs/x/y.md", True),
        ("docs/*.md", "docs/a.md", True),
        ("docs/*.md", "docs/x/a.md", False),
        ("docs/*.md", "a/docs/a.md", False),
        ("*.md", "README.md", True),
        ("*.md", "docs/a.md", False),
        ("**/conf.py", "conf.py", True),
        ("**/conf.py", "a/b/conf.py", True),
        ("docs/?.md", "docs/a.md", True),
        ("docs/?.md", "docs/x/a.md", False),
        ("docs/[ab].md", "docs/b.md", True),
        ("docs/[ab].md", "docs/a/b.md", False),
        ("docs/**", "Docs/a.md", False),
        ("**/x", "docs/" + "a/" * 2000 + "x", True),
        ("docs/**", "docs/" + "a/" * 2000 + "x", True),
        ("**/x", "docs/" + "a/" * 2000 + "y", False),
    ],
)
def test_req322_glob(pattern, path, expected):
    assert glob_match(pattern, path) is expected


def test_req322_glob_linear(monkeypatch):
    original = gitops.fnmatch.fnmatchcase
    comparisons = 0

    def counted(name, pattern):
        nonlocal comparisons
        comparisons += 1
        return original(name, pattern)

    monkeypatch.setattr(gitops.fnmatch, "fnmatchcase", counted)

    def count(size):
        nonlocal comparisons
        comparisons = 0
        assert not glob_match("**/**/**/x", "/".join(["a"] * size))
        return comparisons

    small = count(20)
    large = count(40)
    assert small > 0
    assert large <= 4 * small + 4


DOCS = {"name": "docs", "paths": ["docs/**"], "command": "check-docs"}
CODE = {"name": "code", "paths": ["src/**"], "command": "check-code"}


@pytest.mark.parametrize(
    ("rules", "stage", "paths", "expected"),
    [
        pytest.param(
            [CODE, DOCS, {"name": "unused", "paths": ["other/**"], "command": "unused"}],
            "base",
            ("docs/a.md", "src/a.py"),
            RuleChoice(("code", "docs"), "{ check-code\n} && { check-docs\n}", ""),
            id="config-order-and-only-matching-rules",
        ),
        pytest.param(
            [DOCS, {**CODE, "command": "check-docs"}],
            "integration",
            ("docs/a.md", "src/a.py"),
            RuleChoice(("docs", "code"), "check-docs", ""),
            id="deduplicate-command-text",
        ),
        pytest.param(
            [{**DOCS, "stages": ["base"]}],
            "attempt",
            ("docs/a.md",),
            RuleChoice((), "", ""),
            id="another-stage",
        ),
        pytest.param([], "base", None, RuleChoice((), "", ""), id="no-rules"),
        pytest.param(
            [DOCS],
            "base",
            ("docs/a.md", "src/first.py", "src/second.py"),
            RuleChoice((), "", "src/first.py matches no rule"),
            id="first-uncovered-path",
        ),
        pytest.param([DOCS], "base", (), RuleChoice((), "", "no changed paths"), id="empty-paths"),
        pytest.param(
            [DOCS],
            "base",
            None,
            RuleChoice((), "", "changed paths unknown"),
            id="unknown-paths",
        ),
        pytest.param(
            [DOCS],
            "base",
            ("x" * 250 + "\nsecond line",),
            RuleChoice((), "", "x" * 200 + " matches no rule"),
            id="sanitize-uncovered-path",
        ),
    ],
)
def test_req322_choice(rules, stage, paths, expected):
    choice = choose_rules(rules, stage, paths)
    assert choice == expected
    assert "\n" not in choice.reason
    assert len(choice.reason) <= 200 + len(" matches no rule")


def test_req322_glob_bounded(monkeypatch):
    original = gitops.fnmatch.fnmatchcase
    comparisons = 0

    def counted(name, pattern):
        nonlocal comparisons
        comparisons += 1
        return original(name, pattern)

    monkeypatch.setattr(gitops.fnmatch, "fnmatchcase", counted)

    long_path = "/".join(["ab"] * 2000)
    assert len(long_path) >= 4000
    cases = [
        ("docs/**", "docs/" + long_path),
        ("**/x", long_path),
        ("/".join(["**"] * 30 + ["x"]), "/".join(["a"] * 199 + ["x"])),
        ("/".join(["**"] * 30 + ["x"]), "/".join(["a"] * 200)),
    ]
    for pattern, path in cases:
        comparisons = 0
        glob_match(pattern, path)
        bound = (len(pattern.split("/")) + 1) * (len(path.split("/")) + 1)
        assert comparisons <= bound


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("docs/**", "docs", True),
        ("vendor/*", "vendor/lib", True),
        ("vendor/**", "vendor/lib", True),
        ("vendor/lib/**", "vendor/lib", True),
        ("vendor/lib/*", "vendor/lib", False),
    ],
)
def test_req322_glob_zero_segments(pattern, path, expected):
    assert glob_match(pattern, path) is expected


COVERING = {"name": "docs", "paths": ["docs/**", "-*"], "command": "check-docs"}


@pytest.mark.parametrize(
    "path",
    [
        "docs/$(touch pwned).md",
        "docs/a\nb.md",
        "docs/\x1b[31m.md",
        "docs/a b.md",
        "-rf",
        "docs/" + "x" * 4090,
    ],
)
def test_req31_f_hostile_paths_stay_out_of_command(path):
    choice = choose_rules([COVERING], "base", (path,))
    assert choice == RuleChoice(("docs",), "check-docs", "")
    assert path not in choice.command
    assert choice.command == "check-docs"


@pytest.mark.parametrize("path", ["-rf", "a\nb", "\x1b[31m", "a b", "n" * 4096])
def test_req31_f_hostile_uncovered_reason_is_one_printable_line(path):
    choice = choose_rules([DOCS], "base", (path,))
    assert choice.command == ""
    assert choice.reason.endswith(" matches no rule")
    shown = choice.reason[: -len(" matches no rule")]
    assert len(shown) <= 200
    assert all(ch.isprintable() for ch in choice.reason)


def test_req322_choice_first_uncovered_in_diff_order():
    choice = choose_rules([DOCS], "base", ("docs/a.md", "src/b.py", "lib/c.py"))
    assert choice.reason == "src/b.py matches no rule"
