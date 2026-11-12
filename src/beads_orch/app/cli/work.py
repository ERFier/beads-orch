"""The orch work commands (legacy-dissolution P2-13)."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

from ...adapters import openspec, speckit
from ...adapters import specs as adapters_specs
from ...adapters.beads.bd import (
    bd_create,
)
from ...core.text import one_line
from ...platform.config import (
    C,
    is_system_level,
    repo_path,
)
from ...store.state import (
    load_state,
    save_state,
)
from .. import specs


def cmd_run(a):
    from ..loop.run import run

    run(once=a.once, max_tickets=a.max)


def cmd_plan(a):
    text = Path(a.file).read_text(encoding="utf-8") if a.file else a.text
    db = a.repo or C.system
    if db not in C.repos:
        sys.exit(f"Unknown repo {db!r}.")
    role = "system-plan" if is_system_level(db) else "plan"
    folder = a.spec or (f"openspec/changes/{a.change}" if a.change else None)
    if not folder:
        if not text.strip():
            sys.exit("Give a description, --file, --spec or --change.")
        print(
            bd_create(db, f"Plan: {text.strip().splitlines()[0][:66]}", text, [f"role:{role}"], 1)
        )
        return
    st = load_state()
    try:
        tid = specs.plan_change(st, db, folder, intro=text.strip())
    except adapters_specs.PlanError as e:
        sys.exit(str(e))
    save_state(st)
    print(tid)


def cmd_spec_context(a):
    """Print the agent context of a repo: a Spec Kit constitution or an OpenSpec config.yaml."""
    repo = a.repo or C.system
    if repo not in C.repos:
        print(f"spec-context: unknown repo {one_line(repo, 64)!r}", file=sys.stderr)
        return 2
    write = getattr(a, "write", False)
    if write and a.format == "speckit":
        print(
            "spec-context: --write is for --format openspec; write a Spec Kit constitution "
            "with /speckit.constitution",
            file=sys.stderr,
        )
        return 2
    text = speckit.constitution(repo) if a.format == "speckit" else openspec.config_text(repo)
    if not write:
        print(text, end="")
        return 0
    target = repo_path(repo) / "openspec" / "config.yaml"
    try:
        old = target.read_text(encoding="utf-8") if target.exists() else None
        merged = openspec.merge_config(old, text, bool(getattr(a, "force", False)))
    except (ValueError, OSError) as e:
        print(f"spec-context: {e}", file=sys.stderr)
        return 1
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".config.yaml.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(merged)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    print(target)
    return 0


def cmd_spec_constitution(a):
    print(
        "orch: spec-constitution is deprecated, use spec-context --format speckit", file=sys.stderr
    )
    a.format = "speckit"
    return cmd_spec_context(a)
