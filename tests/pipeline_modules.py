"""The modules of the `app.pipeline` package, for tests that patch a name wherever it is used.

`pipeline` was one module until legacy-dissolution P2-11; a step module imports names from `run`
by value, so a patch must reach every module that has the name.
"""

from __future__ import annotations

from types import ModuleType

from beads_orch.app.pipeline import human, propose, release, run

MODULES = (run, human, propose, release)


def having(*names: str) -> list[ModuleType]:
    """The pipeline modules that have every one of `names`."""
    return [m for m in MODULES if all(hasattr(m, n) for n in names)]
