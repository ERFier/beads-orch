"""The main loop: work-package sync, human-task notices, picking and dispatching tickets."""

from __future__ import annotations

from ...adapters import containers  # noqa: F401 - register the built-in kinds
from ...adapters.beads import bd as beads  # noqa: F401 - register the built-in kinds
from ...platform import journal, progress, schedule, secrets, util  # noqa: F401 - register the built-in kinds  # noqa: F401 - register the built-in kinds  # noqa: F401 - register the built-in kinds  # noqa: F401 - register the built-in kinds  # noqa: F401 - register the built-in kinds
from ...platform.hooks import Feature, register_feature
from ...store import shared  # noqa: F401 - register the built-in kinds
from .. import (  # noqa: F401 - register the built-in kinds  # noqa: F401 - register the built-in kinds  # noqa: F401 - register the built-in kinds  # noqa: F401 - register the built-in kinds  # noqa: F401 - register the built-in kinds  # noqa: F401 - register the built-in kinds  # noqa: F401 - register the built-in kinds
    approval,
    archive,
    archreview,
    candidates,
    gitops,
    pool,
    propagation,
    reviewreq,
    specs,
    ticketflow,
)
from ..kinds import common as kinds  # noqa: F401 - register the built-in kinds
from ..pipeline import run as pipeline  # noqa: F401 - register the built-in kinds

# Windows: lock a byte far beyond the JSON content so the payload at offset 0 is readable.
_LOCK_OFFSET = 1 << 20


_SLOW_QUESTIONS: set[str] = set()


_HELD: dict[tuple[str, str], tuple[str, ...]] = {}
_CHANGE_HELD: dict[tuple[str, str], str] = {}
_SLOT_WAIT: set[tuple[str, str]] = set()  # plan records already logged as waiting
_TARGET_RED: dict[tuple[str, str], str] = {}
_MERGE_BLOCKED: dict[tuple[str, str], tuple[str, ...]] = {}


_WAITING: dict[tuple[str, ...], tuple[str, ...]] = {}
_NO_PROGRAM: set[str] = set()
AGENTLESS_KINDS = frozenset({"delegate", "openspec-archive"})


BD_CALLS_EVERY_S = 3600


_DRAIN_SEEN: list[bool] = [False]


JOIN_S = 3600.0  # a job still running after an error is waited for, not abandoned
SLICE_S = 0.25  # the scheduler wakes at least this often to see an interrupt
STALL_PASSES = 10  # passes a dispatchable ticket may wait with no job running before a warning


register_feature(
    Feature(
        "expedite",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/dispatch-order.md, docs/reference/configuration.md",
        summary="a work in progress limit and expedite put chosen work first",
        default_on=True,
        tunes=("general.wip_limit",),
        commands=("expedite", "unexpedite"),
    ),
    module=__name__,
)

register_feature(
    Feature(
        "gate-debt",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/gate-debt.md, docs/reference/configuration.md",
        summary="a gate slower than its target files one ticket to speed it up",
        default_on=True,
        tunes=(
            "repos.*.gate_target_s",
            "repos.*.gate_target_window",
            "repos.*.gate_debt_role",
        ),
    ),
    module=__name__,
)
