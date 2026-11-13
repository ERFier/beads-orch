"""The `size-debt` detector: excess lines over the size limits at the base tip (ADR-0169).

The detector reads the budget file and the line counts of regular-file blobs at the tip of the
repo's base branch from git only, never the working tree (REQ-731). It files nothing; the one
filing path is `app/debt.py`, which also applies the refile-on-growth rule (REQ-732).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ..adapters.git.ops import _tree_file, tree_line_counts
from ..platform import hooks
from ..platform.config import base_of, repo_path
from ..platform.util import git
from ..services import sizebudget
from ..services.debt import Detector, Finding, candidate_text

#: How many files the candidate's data lists, largest excess first.
MAX_FILES = 20
#: A reason is cut to this many characters in the data block.
MAX_REASON = 200

#: Per repo: (repo path, base, tip sha, budget blob text, target) and the last run's findings.
_last: dict[str, tuple[tuple[str, str, str, str, int], list[Finding]]] = {}

_SCOPE = (
    "Split modules and test files, move code between modules and layers, and lower or remove "
    "entries in the budget file.\n"
    "Never raise an entry, a limit or `slack`, and never weaken a test."
)
_DIAGNOSIS = (
    "Start with the files of largest excess. For each, name the responsibilities it mixes and "
    "the layer of `docs/architecture-target.md` (or the repo's equivalent) each belongs to.\n"
    "Check for duplicate code paths before splitting; prefer moving whole responsibilities over "
    "shaving lines."
)


def _applies(cfg: Any, db: str) -> bool:
    return cfg.repos[db].get("size_budget") is not None


def _tip(db: str) -> tuple[str, str, str]:
    """(repo path, base branch, sha of its tip)."""
    path = str(repo_path(db))
    base = base_of(db)
    r = git("rev-parse", "--verify", f"refs/heads/{base}^{{commit}}", cwd=path, check=False)
    sha = (r.stdout or "").strip()
    if r.returncode != 0 or not sha:
        raise RuntimeError(f"cannot resolve base branch {base}")
    return path, base, sha


def candidate_data(
    base: str,
    sha: str,
    budget: sizebudget.Budget,
    rows: Sequence[sizebudget.FileExcess],
    measured_files: int,
    over: int,
) -> dict[str, Any]:
    """The candidate's data block: at most `MAX_FILES` rows, reasons cut to `MAX_REASON`."""
    return {
        "base": base,
        "base_sha": sha,
        "groups": [{"include": list(g.include), "lines": g.lines} for g in budget.groups],
        "slack": budget.slack,
        "excess": sum(r.excess for r in rows),
        "measured_files": measured_files,
        "over": over,
        "files": [
            {
                "path": r.path,
                "lines": r.lines,
                "limit": r.limit,
                "budget": r.budget,
                "reason": None if r.reason is None else r.reason[:MAX_REASON],
            }
            for r in rows[:MAX_FILES]
        ],
    }


def candidate_body(base: str, sha: str, target: int, data: dict[str, Any]) -> str:
    """The candidate text: Target line, diagnosis, scope and the escaped data block."""
    target_line = (
        f"excess lines over the size limits <= {target} (size_debt_target); "
        f"measured {data['excess']} at {base} {sha[:12]}."
    )
    return candidate_text(
        "size-debt", target_line, _DIAGNOSIS, _SCOPE, "Size measurement at the base tip", data
    )


def detect(inputs: Any) -> list[Finding]:
    """One candidate when the excess at the base tip exceeds `size_debt_target`."""
    db = inputs.db
    cfg = inputs.cfg.repos[db]
    rel = cfg["size_budget"]
    target = cfg.get("size_debt_target", 0)
    path, base, sha = _tip(db)
    kind, text = _tree_file(path, sha, rel)
    if kind != "text" or text is None:
        why = "absent" if kind == "absent" else "not a regular file"
        raise RuntimeError(f"size budget file {rel} is {why} at {base} {sha[:12]}")
    stamp = (path, base, sha, text, target)
    cached = _last.get(db)
    if cached is not None and cached[0] == stamp:
        return list(cached[1])
    budget = sizebudget.parse(text)  # a ValueError names the offending key
    sizes = tree_line_counts(
        path, sha, lambda p: sizebudget.group_of(p, budget) is not None, sizebudget.count_lines
    )
    rows = sizebudget.excess(sizes, budget)
    total = sum(r.excess for r in rows)
    findings: list[Finding] = []
    if total > target:
        over = sum(1 for v in sizebudget.check(sizes, budget) if v.kind == "over")
        data = candidate_data(base, sha, budget, rows, len(sizes), over)
        findings.append(
            Finding(
                group="-",
                key=f"size-debt:{db}",
                title=f"Reduce oversized files of {db}",
                measured=float(total),
                target=float(target),
                rank=float(total),
                text=candidate_body(base, sha, target, data),
                notes=(f"excess {total} lines > target {target} at {base} {sha[:12]}",),
            )
        )
    _last[db] = (stamp, findings)
    return list(findings)


SIZE_DEBT = Detector(
    name="size-debt",
    trigger="pass",
    output="candidate",
    cap=1,
    applies=_applies,
    detect=detect,
)

hooks.register_feature(
    hooks.Feature(
        "size-debt",
        since="0.66.0",
        keys=("repos.*.size_budget",),
        default_on=False,
        docs="docs/guide/how/size-debt.md",
        summary="a P1 candidate when files exceed the size limits of the repo's size budget",
        tunes=("repos.*.size_debt_target",),
    ),
    module=__name__,
)
