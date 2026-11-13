"""journal.budget_pick is public and no module still names the private `_budget_pick` (ADR-0029)."""

from __future__ import annotations

from pathlib import Path

from beads_orch.platform import journal

_PRIVATE = "_budget_pick"
_ROOT = Path(__file__).resolve().parents[2]
_THIS = Path(__file__).resolve()


def test_budget_pick_is_public_and_no_module_names_the_private_name() -> None:
    assert callable(journal.budget_pick)
    assert not hasattr(journal, _PRIVATE)
    offenders = [
        str(path.relative_to(_ROOT))
        for top in ("src", "tests")
        for path in sorted((_ROOT / top).rglob("*.py"))
        if path.resolve() != _THIS and _PRIVATE in path.read_text(encoding="utf-8")
    ]
    assert offenders == []
