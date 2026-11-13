"""The `path-debt` detector and feature: second code paths at the base tip (ADR-0173).

REQ-743 parses, never imports or runs, the path registry and the `.py` blobs under its roots at
the tip of the repo's base branch, read from git only. It files nothing; the one filing path is
`app/debt.py`, which also applies the refile-on-growth rule (REQ-744).
"""

from __future__ import annotations

from typing import Any

from ..adapters.git import ops, vcs
from ..platform import hooks
from ..platform.config import base_of, repo_path
from ..services import singlepaths
from ..services.debt import Detector, Finding, candidate_text

#: How many operations the candidate's data lists, and how many modules per operation.
MAX_OPERATIONS = 50
MAX_MODULES = 20

#: Per repo: (repo path, base, tip sha, registry text, target) and the last complete run's findings.
_last: dict[str, tuple[tuple[str, str, str, str, int], list[Finding]]] = {}

_DIAGNOSIS = (
    "For each operation, compare each second path with the owner's path: what the owner does "
    "that the second path skips (a lock, an fsync, an env scrub, a find-before-create).\n"
    "Decide whether the second path goes through the owner, whether the owner gains what the "
    "second path needs, or whether the second path is a distinct operation that deserves its "
    "own declared owner."
)
_SCOPE = (
    "Route callers through the owners, extend owners, split an operation, and remove entries "
    "from the registry.\n"
    "Never add an entry or an owner to cover a second path without the reviewer accepting its "
    "reason, and never weaken a test."
)


def _applies(cfg: Any, db: str) -> bool:
    return cfg.repos[db].get("path_registry") is not None


def detect(inputs: Any) -> list[Finding]:
    """One candidate when the second code paths at the base tip exceed the target."""
    db = inputs.db
    cfg = inputs.cfg.repos[db]
    rel = cfg["path_registry"]
    target = cfg.get("path_debt_target", 0)
    path = str(repo_path(db))
    base = base_of(db)
    sha = vcs(db).resolve(f"refs/heads/{base}^{{commit}}")
    if not sha:
        raise RuntimeError(f"cannot resolve base branch {base}")
    kind, text = ops.tree_file(path, sha, rel)
    if kind != "text" or text is None:
        why = "absent" if kind == "absent" else "not a regular file"
        raise RuntimeError(f"path registry file {rel} is {why} at {base} {sha[:12]}")
    stamp = (path, base, sha, text, target)
    cached = _last.get(db)
    if cached is not None and cached[0] == stamp:
        return list(cached[1])
    registry = singlepaths.parse(text)  # a ValueError names the offending key
    files, too_big = ops.tree_sources(path, sha, registry.roots)
    # Several blobs can map to one module (two roots, `m.py` and `m/__init__.py`): scan every
    # one, in layers of one blob per module, so none is overwritten.
    layers: list[dict[str, str]] = []
    unmapped: set[str] = set()
    for f in sorted(files):
        module = singlepaths.module_of(f, registry.roots)
        if module is None:
            unmapped.add(f)
            continue
        for layer in layers:
            if module not in layer:
                layer[module] = f
                break
        else:
            layers.append({module: f})
    sites_all: list[singlepaths.Site] = []
    skipped_files: set[str] = set()
    for layer in layers:
        # Package status belongs to the blob, not the module name.
        packages = {m for m, f in layer.items() if f.rsplit("/", 1)[-1] == "__init__.py"}
        part = singlepaths.sites({m: files[f] for m, f in layer.items()}, registry, packages)
        sites_all.extend(part.sites)
        skipped_files.update(layer[m] for m in part.skipped)
    # One second path is (operation, module): merge sites of different blobs of one module.
    merged: dict[tuple[str, str], set[int]] = {}
    for site in sites_all:
        merged.setdefault((site.operation, site.module), set()).update(site.lines)
    found = singlepaths.Sites(
        tuple(
            sorted(
                singlepaths.Site(op, mod, tuple(sorted(lines)))
                for (op, mod), lines in merged.items()
            )
        ),
        (),
    )
    total = singlepaths.second_paths(found, registry)
    findings: list[Finding] = []
    if total > target:
        violations = singlepaths.check(found, registry)
        new = sum(1 for v in violations if v.kind == "new")
        unmatched = sum(1 for v in violations if v.kind == "unmatched")
        skipped = sorted({*too_big, *unmapped, *skipped_files})
        reasons = {(a.operation, a.caller): a.reason for a in registry.allows}
        second = dict(singlepaths.by_operation(found, registry))
        operations = []
        for op in registry.operations:
            if op.name not in second:
                continue
            operations.append(
                {
                    "operation": op.name,
                    "why": op.why,
                    "owners": list(op.owners),
                    "second_paths": [
                        {"module": m, "reason": reasons.get((op.name, m))}
                        for m in second[op.name][:MAX_MODULES]
                    ],
                }
            )
            if len(operations) >= MAX_OPERATIONS:
                break
        data = {
            "base": base,
            "base_sha": sha,
            "roots": list(registry.roots),
            "second_paths": total,
            "new": new,
            "unmatched": unmatched,
            "skipped": skipped,
            "operations": operations,
        }
        target_line = (
            f"second code paths <= {target} (path_debt_target); measured {total} at "
            f"{base} {sha[:12]}."
        )
        findings.append(
            Finding(
                group="-",
                key=f"path-debt:{db}",
                title=f"Remove second code paths of {db}",
                measured=float(total),
                target=float(target),
                rank=float(total),
                text=candidate_text(
                    "path-debt",
                    target_line,
                    _DIAGNOSIS,
                    _SCOPE,
                    "Path measurement at the base tip",
                    data,
                ),
                notes=(f"{total} second code paths > target {target}",),
            )
        )
    _last[db] = (stamp, findings)
    return list(findings)


PATH_DEBT = Detector(
    name="path-debt",
    trigger="pass",
    output="candidate",
    cap=1,
    applies=_applies,
    detect=detect,
)

hooks.register_feature(
    hooks.Feature(
        "path-debt",
        since="0.66.0",
        keys=("repos.*.path_registry",),
        default_on=False,
        docs="docs/guide/how/path-debt.md",
        summary="a candidate when second code paths of declared operations exceed the target",
        tunes=("repos.*.path_debt_target",),
    ),
    module=__name__,
)
