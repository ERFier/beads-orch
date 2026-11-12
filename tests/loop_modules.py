"""The modules of the `app.loop` package, for tests that patch a name wherever it is used.

`loop` was one module until legacy-dissolution P2-12; its modules import shared names by value,
so a patch must reach every module that has the name.
"""

from __future__ import annotations

from typing import Any

from beads_orch.app.loop import common, housekeeping, jobs, merges, order, recovery, run

MODULES = (common, order, housekeeping, recovery, merges, jobs, run)


def patch_loop(mp: Any, name: str, value: Any, *, raising: bool = True) -> None:
    """`mp.setattr` on every loop module that has `name`; on `common` when none has it."""
    hit = [m for m in MODULES if hasattr(m, name)]
    for m in hit or [common]:
        mp.setattr(m, name, value, raising=raising if not hit else True)
