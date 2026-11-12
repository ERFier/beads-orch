"""The command:, human: and close-candidates steps, with the towncrier and tag helpers."""

from __future__ import annotations

import os
import re
import string
import tomllib
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import PurePosixPath

from ...adapters.agents import install_fingerprint
from ...adapters.beads.bd import (
    bd_close,
    bd_create,
    comment_add,
    ensure_ticket,
    issue,
)
from ...adapters.gate import run_command
from ...adapters.git.ops import (
    change_proposal_text,
    throwaway_clone,
)
from ...core.approval import clean
from ...core.text import one_line
from ...platform import hooks
from ...platform.config import (
    C,
    base_of,
)
from ...platform.util import bug_batch_of, log
from ...ports.units import RunRecord
from ...store.runs import stored as run_stored
from .. import candidates
from ..candidates import is_candidate
from ..gitops import (
    candidate_coverage,
    change_candidates,
    slug,
)
from .run import Outcome, StepContext, _close_needs_confirm, _closed_at, _timeout, render, values

# ---------------------------------------------------------------- human: and close-candidates


def _human(ctx: StepContext) -> Outcome:
    """`human:<name>`: one human task, waited on until it is closed (ADR-0026 Decision 2)."""
    rec, db = ctx.record, ctx.db
    tid = rec.ticket
    if tid is None:
        text = f"orch's change pipeline of {db} waits for this task "
        text += f"(step {ctx.step}, change {rec.name or 'none'}).\n\n"
        operator = clean(str(ctx.cfg.get("human", {}).get(ctx.arg, "")))
        if operator:
            text += f"{operator}\n\n"
        text += "Close this ticket when done."
        try:
            made = ensure_ticket(
                db,
                f"human:{rec.run}:{rec.index}:{ctx.step}",
                f"Pipeline of {db}: {ctx.arg}",
                text,
                ["human-task"],
                2,
                None,
                "task",
                create=bd_create,
            )
        except Exception as ex:  # noqa: BLE001 - becomes a hold, retried after resume
            return Outcome("fail", f"human task not created: {type(ex).__name__}")
        ctx.record = rec.evolve(ticket=made)
        return Outcome("wait", f"waiting for {made}")
    try:
        i = issue(db, tid)
    except Exception:  # noqa: BLE001 - keep waiting
        return Outcome("wait", f"waiting for {tid}")
    if isinstance(i, dict) and i and i.get("status") != "closed":
        ctx.record = rec.evolve(close_check=None)
        return Outcome("wait", f"waiting for {tid}")
    waiting, rec = _close_needs_confirm(db, rec, tid, _closed_at(i))
    if waiting:
        ctx.record = rec
        return Outcome("wait", rec.message)
    ctx.record = rec.evolve(close_check=None)
    return Outcome("done", f"{tid} closed")


def _bug_batch(rec: RunRecord) -> str | None:
    """The batch name when this run belongs to a `bug-batch/<name>` record key."""
    key = rec.change
    return bug_batch_of(key) if isinstance(key, str) else None


def _nothing_to_do(step: str, batch: str) -> Outcome:
    msg = f"{step}: nothing to do for bug batch {batch}"
    log(msg)
    return Outcome("done", msg)


def _has_comment(row: object, text: str) -> bool:
    comments = row.get("comments") if isinstance(row, dict) else None
    return isinstance(comments, list) and any(
        isinstance(c, dict) and c.get("text") == text for c in comments
    )


def _close_candidates(ctx: StepContext) -> Outcome:
    rec, db = ctx.record, ctx.db
    batch = _bug_batch(rec)
    if batch:
        return _nothing_to_do("close-candidates", batch)
    stored = run_stored(rec)  # a read-only dict for the helpers that take the stored form
    ids = change_candidates(ctx.s, db, stored)
    if not ids:
        return Outcome("done", "no candidates named")
    reason = (
        f"Covered by change {rec.name or '?'}, merged into {base_of(db)} at "
        f"{(rec.commit or '')[:12]} (change pipeline run {rec.run})"
    )
    coverage = candidate_coverage(change_proposal_text(db, stored), ids)
    closed = skipped = partial = 0
    for tid in ids:
        try:
            row = issue(db, tid)
            if not is_candidate(row):
                log(
                    f"pipeline {db}: close-candidates: {tid} skipped: not an open candidate of {db}"
                )
                skipped += 1
                continue
            kind, remaining = coverage.get(tid, ("full", ""))
            if kind == "partial":
                note = (
                    f"Partly covered by change {rec.name or '?'}, merged into {base_of(db)} at "
                    f"{(rec.commit or '')[:12]} (change pipeline run {rec.run}); kept open. "
                    + (
                        f"Remaining: {one_line(clean(remaining), 500)}"
                        if remaining
                        else "Remaining: not declared; the proposal names a non-goal or "
                        "deferral for it, see the proposal."
                    )
                )
                if not _has_comment(row, note):  # a resumed step adds the note once
                    comment_add(db, tid, note)
                log(f"pipeline {db}: close-candidates: {tid} kept open: partly covered")
                partial += 1
                continue
            bd_close(db, tid, reason)
        except Exception:  # noqa: BLE001 - a resume retries; the closes are idempotent
            return Outcome("fail", f"bd failed for {tid}")
        closed += 1
        for line in candidates.drop_pins(ctx.s, [(tid, "closed")]):
            log(line)
    return Outcome(
        "done",
        f"closed {closed} candidates"
        + (f", kept {partial} open (partly covered)" if partial else "")
        + (f", skipped {skipped}" if skipped else ""),
    )


def _write_log(db: str, step: str, output: str) -> None:
    """Write a command's output to a 0600 log file, never to the console."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    path = C.logs / f"pipeline-{db}-{slug(step)}-{stamp}.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", errors="replace") as f:
            f.write(output)
    except OSError as ex:
        log(f"pipeline {db}: {step} output log not written: {type(ex).__name__}")


def _fingerprint() -> object:
    try:
        return install_fingerprint()
    except Exception:  # noqa: BLE001 - an unreadable installation counts as changed
        return object()


def _command(ctx: StepContext) -> Outcome:
    """`command:<name>`: the operator's command in a throwaway clone (ADR-0026 Decision 5)."""
    rec, db, step = ctx.record, ctx.db, ctx.step
    template = ctx.cfg.get("commands", {}).get(ctx.arg)
    if not isinstance(template, str):
        return Outcome("fail", f"no command {ctx.arg} configured")
    if rec.nothing_released:
        try:
            names = {name for _, name, _, _ in string.Formatter().parse(template) if name}
        except ValueError:
            pass
        else:
            if names & {"version", "tag"}:
                message = f"{step} skipped: nothing released in this run"
                log(f"pipeline {db}: {message}")
                return Outcome("done", message)
    try:
        cmd = render(template, values(ctx))
    except ValueError as ex:
        return Outcome("fail", str(ex))
    rel = rec.release
    merge = rel.get("main_merge") if isinstance(rel, Mapping) else None
    tip = merge if isinstance(merge, str) and merge else rec.commit
    if not isinstance(tip, str) or not tip:
        return Outcome("fail", "no commit to run the command at", command=cmd)
    timeout = _timeout(ctx)
    before = _fingerprint()
    with throwaway_clone(db, "_pipeline-" + slug(ctx.arg), tip) as path:
        run = run_command(db, path, cmd, timeout, ticket=ctx.arg)
    changed = _fingerprint() != before
    if changed:
        ctx.record = rec.evolve(installed=True)
        log(f"pipeline {db}: {step} changed orch's installation")
    _write_log(db, step, run.output)
    secs = round(run.duration_s)
    if run.setup_failed:
        log(f"pipeline {db}: {step} setup failed")
        return Outcome("fail", "gate_setup failed", run.output, cmd, run.rc)
    if run.rc is None:
        log(f"pipeline {db}: {step} timed out after {secs} s")
        return Outcome("fail", f"timed out after {timeout} s", run.output, cmd)
    log(f"pipeline {db}: {step} exited {run.rc} in {secs} s")
    if run.rc == 0:
        return Outcome("done", "", "", cmd, 0)
    return Outcome("fail", f"{step} exited {run.rc}", run.output, cmd, run.rc)


_RELEASE_TAG_RE = re.compile(r"v(\d+)\.(\d+)\.(\d+)")


_FRAGMENT_SUFFIXES = (".md", ".rst", ".txt")


_MINOR_TYPES = ("added", "changed", "removed")


def _towncrier_table(text: str | None) -> dict | None:
    if text is None:
        return None
    tool = tomllib.loads(text).get("tool")
    table = tool.get("towncrier") if isinstance(tool, dict) else None
    return table if isinstance(table, dict) else None


def fragment_dir(pyproject: str | None, towncrier_toml: str | None) -> str:
    """The towncrier fragment directory (ADR-0026 Decision 6, Step 1, rule 1)."""
    tables = [
        t for t in (_towncrier_table(pyproject), _towncrier_table(towncrier_toml)) if t is not None
    ]
    if not tables:
        raise ValueError(
            "release needs a towncrier configuration (pyproject.toml or towncrier.toml)"
        )
    d = next((t["directory"] for t in tables if "directory" in t), "changelog.d")
    if (
        not isinstance(d, str)
        or not d
        or d.startswith(("-", "/"))
        or ".." in PurePosixPath(d).parts
    ):
        raise ValueError(f"bad towncrier directory {d!r}")
    return d


def fragment_types(names: list[str]) -> list[str]:
    """The fragment types of the file names in the fragment directory (rule 2)."""
    types = []
    for name in names:
        if name.startswith(".") or name.startswith("README"):
            continue
        for suffix in _FRAGMENT_SUFFIXES:
            if name.endswith(suffix):
                name = name[: -len(suffix)]
                break
        parts = name.split(".")
        types.append(parts[-2] if parts[-1].isdigit() and len(parts) > 1 else parts[-1])
    return types


def last_release(tags: list[str]) -> tuple[int, int, int] | None:
    """The highest `vX.Y.Z` tag as integers; pre-release tags do not count (rule 3)."""
    found = []
    for tag in tags:
        m = _RELEASE_TAG_RE.fullmatch(tag)
        if m:
            found.append((int(m[1]), int(m[2]), int(m[3])))
    return max(found, default=None)


def next_version(prev: tuple[int, int, int], types: list[str]) -> str:
    """The bump (rule 4): minor for added/changed/removed, else patch; never major."""
    if not types:
        raise ValueError("no changelog fragment")
    major, minor, patch = prev
    if any(t in _MINOR_TYPES for t in types):
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def towncrier_filename(pyproject: str | None, towncrier_toml: str | None) -> str:
    """The towncrier output file: `[tool.towncrier] filename`, default `NEWS.rst`."""
    tables = [
        t for t in (_towncrier_table(pyproject), _towncrier_table(towncrier_toml)) if t is not None
    ]
    name = next((t["filename"] for t in tables if "filename" in t), "NEWS.rst")
    if (
        not isinstance(name, str)
        or not name
        or name.startswith(("-", "/"))
        or ".." in PurePosixPath(name).parts
    ):
        raise ValueError(f"bad towncrier filename {name!r}")
    return name


hooks.step_kind("command:", builtin=True)(_command)
hooks.step_kind("human:", builtin=True)(_human)
hooks.step_kind("close-candidates", builtin=True)(_close_candidates)
