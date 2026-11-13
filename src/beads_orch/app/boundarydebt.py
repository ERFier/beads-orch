"""The `boundary-debt` detector and feature: private cross-module names at the base tip (ADR-0170).

REQ-736 declares the per-repo keys `boundary_budget` and `boundary_debt_target`. The detector
(REQ-737) parses, never imports or runs, the budget file and the `.py` blobs under its roots at
the tip of the repo's base branch, read from git only. It files nothing; the one filing path is
`app/debt.py`, which also applies the refile-on-growth rule (REQ-738).
"""

from __future__ import annotations

from typing import Any

from ..adapters.git import ops, vcs
from ..platform import hooks
from ..platform.config import base_of, repo_path
from ..services import boundaries
from ..services.debt import Detector, Finding, candidate_text

#: How many owners the candidate's data lists, and how many [module, name] pairs per owner.
MAX_OWNERS = 20
MAX_PAIRS = 20

#: Per repo: (repo path, base, tip sha, budget text, target) and the last complete run's findings.
_last: dict[str, tuple[tuple[str, str, str, str, int], list[Finding]]] = {}

_DIAGNOSIS = (
    "Start with the owners crossed most. For each, the names other modules use are its real "
    "contract: decide per name whether it becomes public API of the owner, whether the code "
    "that needs it moves into the owner, or whether two modules implement the same operation "
    "and one path should go.\n"
    "Keep the layer rules of `docs/architecture-target.md` (or the repo's equivalent)."
)
_SCOPE = (
    "Rename private names to public ones with a docstring, move code between modules and "
    "layers, merge duplicate paths, and remove names and entries from the budget file.\n"
    "Never add an entry or a name to one, and never weaken a test."
)


def _applies(cfg: Any, db: str) -> bool:
    return cfg.repos[db].get("boundary_budget") is not None


def detect(inputs: Any) -> list[Finding]:
    """One candidate when the private cross-module names at the base tip exceed the target."""
    db = inputs.db
    cfg = inputs.cfg.repos[db]
    rel = cfg["boundary_budget"]
    target = cfg.get("boundary_debt_target", 0)
    path = str(repo_path(db))
    base = base_of(db)
    sha = vcs(db).resolve(f"refs/heads/{base}^{{commit}}")
    if not sha:
        raise RuntimeError(f"cannot resolve base branch {base}")
    kind, text = ops.tree_file(path, sha, rel)
    if kind != "text" or text is None:
        why = "absent" if kind == "absent" else "not a regular file"
        raise RuntimeError(f"boundary budget file {rel} is {why} at {base} {sha[:12]}")
    stamp = (path, base, sha, text, target)
    cached = _last.get(db)
    if cached is not None and cached[0] == stamp:
        return list(cached[1])
    budget = boundaries.parse(text)  # a ValueError names the offending key
    files, too_big = ops.tree_sources(path, sha, budget.roots)
    modules, packages = boundaries.index(files, budget.roots)
    found = boundaries.crossings(modules, packages)
    total = boundaries.count(found)
    findings: list[Finding] = []
    if total > target:
        new = sum(1 for v in boundaries.check(found.crossings, budget) if v.kind == "new")
        bad = set(found.skipped)
        unparsable = (
            {f for f in files if boundaries.module_of(f, budget.roots) in bad} if bad else set()
        )
        unmapped = {f for f in files if boundaries.module_of(f, budget.roots) is None}
        skipped = sorted({*too_big, *unparsable, *unmapped})
        data = {
            "base": base,
            "base_sha": sha,
            "roots": list(budget.roots),
            "crossings": total,
            "new": new,
            "skipped": skipped,
            "allowed": [
                {"module": a.module, "owner": a.owner, "names": list(a.names), "reason": a.reason}
                for a in budget.allows[:MAX_OWNERS]
            ],
            "owners": [
                {"owner": owner, "crossings": n, "names": [[m, nm] for m, nm in uses[:MAX_PAIRS]]}
                for owner, n, uses in boundaries.by_owner(found)[:MAX_OWNERS]
            ],
        }
        target_line = (
            f"private cross-module names <= {target} (boundary_debt_target); "
            f"measured {total} at {base} {sha[:12]}."
        )
        findings.append(
            Finding(
                group="-",
                key=f"boundary-debt:{db}",
                title=f"Reduce private cross-module names of {db}",
                measured=float(total),
                target=float(target),
                rank=float(total),
                text=candidate_text(
                    "boundary-debt",
                    target_line,
                    _DIAGNOSIS,
                    _SCOPE,
                    "Boundary measurement at the base tip",
                    data,
                ),
                notes=(f"{total} private cross-module names > target {target}",),
            )
        )
    _last[db] = (stamp, findings)
    return list(findings)


BOUNDARY_DEBT = Detector(
    name="boundary-debt",
    trigger="pass",
    output="candidate",
    cap=1,
    applies=_applies,
    detect=detect,
)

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
