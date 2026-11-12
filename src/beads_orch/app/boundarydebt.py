"""The `boundary-debt` feature: layer-boundary violations against a budget file (ADR-0170).

REQ-736 declares the per-repo keys `boundary_budget` and `boundary_debt_target`; REQ-737 and
REQ-738 add the detector. This module holds only the feature registration for now.
"""

from __future__ import annotations

from ..platform import hooks

hooks.register_feature(
    hooks.Feature(
        "boundary-debt",
        since="0.66.0",
        keys=("repos.*.boundary_budget",),
        default_on=False,
        docs="docs/guide/how/boundary-debt.md, docs/reference/configuration.md",
        summary="a candidate when layer-boundary violations exceed the repo's boundary budget",
        tunes=("repos.*.boundary_debt_target",),
    ),
    module=__name__,
)
