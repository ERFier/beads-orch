"""Files-path parsing with rewrite markers, and the shared-path check of plan dependencies."""

from __future__ import annotations

import pytest

from beads_orch.app.kinds.plan import _files_paths, _is_registry, _shared_path


def _files(line: str) -> dict[str, bool]:
    return _files_paths(f"Files: {line}\n")


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("docs/adr/index.md", {"docs/adr/index.md": False}),
        # leading marker: the rewrite word precedes the first path of its entry
        ("split docs/adr/index.md into separate indexes", {"docs/adr/index.md": True}),
        # trailing marker: the rewrite word follows the path of its entry
        ("src/x.py (split)", {"src/x.py": True}),
        ("src/x.py (split into adapters/git)", {"src/x.py": True, "adapters/git": True}),
        # a marker never crosses an entry boundary
        ("src/x.py (split), size-budget.toml", {"src/x.py": True, "size-budget.toml": False}),
        ("src/x.py (split); size-budget.toml", {"src/x.py": True, "size-budget.toml": False}),
        ("size-budget.toml, delete src/x.py", {"size-budget.toml": False, "src/x.py": True}),
        # inner marker: ambiguous, so both neighbours are marked
        ("src/x.py (split) size-budget.toml", {"src/x.py": True, "size-budget.toml": True}),
        # backticks are ignored by the marker grammar
        ("`docs/adr/index.md` (rewritten)", {"docs/adr/index.md": True}),
        # a repeated path is rewritten if any occurrence is, in either order
        (
            "docs/adr/index.md, split docs/adr/index.md",
            {"docs/adr/index.md": True},
        ),
        (
            "split docs/adr/index.md, docs/adr/index.md",
            {"docs/adr/index.md": True},
        ),
        ("docs/adr/index.md, docs/adr/index.md", {"docs/adr/index.md": False}),
        # commas and semicolons inside parentheses do not end an entry, so the marker
        # still reaches the path across them
        ("(split, src/x.py)", {"src/x.py": True}),
        (
            "src/x.py (kept; split, size-budget.toml)",
            {"src/x.py": True, "size-budget.toml": True},
        ),
        ("src/x.py (split, see note)", {"src/x.py": True}),
    ],
)
def test_files_paths_marker_grammar(line: str, expected: dict[str, bool]) -> None:
    assert _files(line) == expected


def test_files_paths_leading_marker_on_first_path_of_several() -> None:
    assert _files("move size-budget.toml to config/")["size-budget.toml"] is True


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        # registry-only overlap without a marker is not a dependency
        ({"docs/adr/index.md": False}, {"docs/adr/index.md": False}, ""),
        # a registry overlap counts when either side marks it
        ({"docs/adr/index.md": True}, {"docs/adr/index.md": False}, "docs/adr/index.md"),
        ({"docs/adr/index.md": False}, {"docs/adr/index.md": True}, "docs/adr/index.md"),
        # the longer of two overlapping paths is the hit
        (
            {"src/beads_orch/": False},
            {"src/beads_orch/gitops.py": False},
            "src/beads_orch/gitops.py",
        ),
        # a registry directory overlap without a marker is not a dependency
        ({"docs/reference/": False}, {"docs/reference/labels.md": False}, ""),
        ({"src/a.py": False}, {"src/b.py": False}, ""),
        # several overlaps: the first hit in sorted order wins, not the first inserted one
        (
            {"src/z.py": False, "src/a.py": False},
            {"src/z.py": False, "src/a.py": False},
            "src/a.py",
        ),
    ],
)
def test_shared_path(a: dict[str, bool], b: dict[str, bool], expected: str) -> None:
    assert _shared_path(a, b) == expected


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("changelog.d/+x.fixed.md", True),
        ("docs/adr/0001-x.md", False),
    ],
)
def test_is_registry(path: str, expected: bool) -> None:
    assert _is_registry(path) is expected
