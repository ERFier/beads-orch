"""The modules of the `app.cli` package, for tests that patch a name wherever it is used.

`cli` was one module until legacy-dissolution P2-13; its command modules import shared names by
value, so a patch must reach every module that has the name.
"""

from __future__ import annotations

from types import ModuleType
from typing import Any

from beads_orch.app.cli import (
    agent,
    approve,
    candidates,
    checks,
    common,
    control,
    main,
    metrics,
    parser,
    pipeline,
    questions,
    setup,
    show,
    status,
    work,
)

MODULES = (
    common,
    main,
    parser,
    checks,
    show,
    pipeline,
    candidates,
    control,
    metrics,
    status,
    approve,
    questions,
    work,
    setup,
    agent,
)


def having(*names: str) -> list[ModuleType]:
    """The cli modules that have every one of `names`."""
    return [m for m in MODULES if all(hasattr(m, n) for n in names)]


def patch_cli(mp: Any, name: str, value: Any, *, raising: bool = True) -> None:
    """`mp.setattr` on every cli module that has `name`; on `common` when none has it."""
    hit = having(name)
    for m in hit or [common]:
        mp.setattr(m, name, value, raising=raising if not hit else True)
