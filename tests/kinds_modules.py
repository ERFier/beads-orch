"""The modules of the `app.kinds` package, for tests that patch a name wherever it is used.

`kinds` was one module until legacy-dissolution P2-10; a kind module imports shared names from
`common` by value, so a patch must reach every module that has the name.
"""

from __future__ import annotations

from typing import Any

from beads_orch.app.kinds import answer, common, delegate, plan, rank, review, summary, work

MODULES = (common, work, review, plan, answer, rank, delegate, summary)


def patch_kinds(mp: Any, name: str, value: Any, *, raising: bool = True) -> None:
    """`mp.setattr` on every kind module that has `name`; on `common` when none has it."""
    hit = [m for m in MODULES if hasattr(m, name)]
    for m in hit or [common]:
        mp.setattr(m, name, value, raising=raising if not hit else True)


def kind_attr(name: str) -> Any:
    """`name` from the kind module that has it (as `getattr(kinds, name)` before P2-10)."""
    for m in MODULES:
        if hasattr(m, name):
            return getattr(m, name)
    raise AttributeError(name)
