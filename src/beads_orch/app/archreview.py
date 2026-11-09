"""The architecture review feature: registration and doctor check (ADR-0164, REQ-696).

The settings are validated by `config._check_architecture_review`; triggers, filing and the
prompt come with later tickets of the change.
"""

from __future__ import annotations

from .. import config, hooks


def _on(cfg: config.Config) -> bool:
    return any(config.architecture_review(repo) is not None for repo in cfg.repos.values())


def _check(cfg: config.Config) -> list[str]:
    if cfg.general.get("journal", True) is False and _on(cfg):
        return ["architecture review has no gate trend data"]
    return []


hooks.register_feature(
    hooks.Feature(
        "architecture-review",
        since="0.62.0",
        keys=("repos.*.architecture_review.every", "repos.*.architecture_review.on"),
        docs="docs/guide/how/architecture-review.md",
        summary="a periodic architecture review of a repo against its target document",
        tunes=(
            "repos.*.architecture_review.role",
            "repos.*.architecture_review.target",
            "repos.*.architecture_review.approval",
        ),
        configured=_on,
        check=_check,
    ),
    module=__name__,
)
