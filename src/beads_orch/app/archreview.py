"""The architecture review feature: registration and doctor check (ADR-0164, REQ-696).

The settings are validated by `config._check_architecture_review`; triggers, filing and the
prompt come with later tickets of the change.
"""

from __future__ import annotations

from .. import config, hooks, state
from ..config import C
from ..services import archreview as review
from ..util import log

SECTION = "architecture_review"
_logged: set[str] = set()  # repos whose malformed entry was logged (once per process)


def _repo_on(db: str) -> bool:
    repo = C.repos.get(db)
    return isinstance(repo, dict) and config.architecture_review(repo) is not None


def record(db: str, *, change: bool = False, request: str | None = None) -> None:
    """Add one change and/or a request to the repo's entry; never raises (REQ-703)."""
    try:
        if not _repo_on(db):
            return

        def apply(doc: dict) -> dict:
            section = doc.get(SECTION)
            if not isinstance(section, dict):
                section = doc[SECTION] = {}
            entry, bad = review.read_entry(section.get(db))
            if bad and db not in _logged:
                _logged.add(db)
                log(f"{db}: architecture review state entry malformed, treated as empty")
            if change:
                entry["changes"] += 1
            if request is not None and request not in entry["requests"]:
                entry["requests"].append(request)
            section[db] = entry
            return doc

        state._rewrite_state(apply, "architecture-review")
    except Exception as ex:  # noqa: BLE001 - a trigger never stops the loop
        log(f"{db}: architecture review record failed: {type(ex).__name__}")


def request_review(db: str, reason: str) -> None:
    """Record `debt:<reason>` for the repo's next review when the review is on; never raises."""
    record(db, request=f"debt:{reason}")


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
        prompts=("architecture-review.md",),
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
