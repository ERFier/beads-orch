"""The `openspec-archive` kind: archive a finished OpenSpec change with the CLI, deterministically.

No agent is involved. The CLI merges the change's delta specs into openspec/specs/ and moves the
folder to openspec/changes/archive/. The result goes through a branch, the validation gate and,
if configured, `orch approve`, like any other change.
"""

from __future__ import annotations

import re
import shlex
import stat
import subprocess
from contextvars import ContextVar
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from ..adapters import openspec
from ..adapters.beads.bd import claimed, set_status
from ..adapters.git.ops import commit_all, merge_base_into, wt_path
from ..adapters.specs import spec_ref
from ..core.units import UnitRef
from ..platform import confkeys
from ..platform.config import C
from ..platform.hooks import kind
from ..platform.util import atomic_write, git, log, sh
from ..store.changes import changes
from ..store.tickets import tickets as ticket_repo
from . import changeflow, pool
from .gitops import (
    base_of,
    change_of,
    merge_or_hold,
    repo_path,
    sync_integration,
    ticket_base,
    ticket_worktree,
)
from .kinds.common import needs_human

DEFAULT_ARCHIVE = "openspec archive {name} --yes"
DEFAULT_VALIDATE = "openspec validate --all"
LOCK = "openspec/changes/archive/.openspec-archive.lock"
# A link destination in Markdown: inline `](dest)` or a reference definition `[label]: dest`.
DEST = re.compile(r"(\]\(<?|^\s{0,3}\[[^\]\n]+\]:\s*<?)([^\s)>]+)", re.MULTILINE)
DELTA_REST = re.compile(r"specs/([^/]+)/spec\.md")
ARCHIVED = r"\d{4}-\d{2}-\d{2}-"
# Fenced code: an opening fence of backticks or tildes (up to 3 spaces of indent), closed by a
# fence of the same character at least as long. Inline code: a backtick run closed by a run of
# the same length. Text inside either is an example, not a link, and is never rewritten.
FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})")
INLINE_CODE = re.compile(r"(?<![\\`])(`+)(?!`).*?(?<!`)\1(?!`)", re.DOTALL)


def _run(cmd, cwd):
    try:
        r = sh(
            cmd,
            cwd=cwd,
            check=False,
            timeout=C.general.get("timeout_s", confkeys.default("general.timeout_s")),
            group=True,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        return False, repr(e)
    output = r.stdout + r.stderr
    # OpenSpec validation prints errors before potentially thousands of warning lines. Keep
    # those warnings from pushing the actionable failure out of the diagnostic tail.
    lines = [line for line in output.splitlines() if "⚠ [WARNING]" not in line]
    return r.returncode == 0, "\n".join(lines)[-2000:]


def _rewrite_target(target: str, name: str, archived: str | None) -> str:
    """Point a link into the archived change `name` at where the archive puts the file.

    A delta spec `specs/<cap>/spec.md` moves to the living spec `openspec/specs/<cap>/spec.md`.
    Any other file of the change moves into the archive folder `archived` (its name, or None
    when the archive did not leave one: then it stays). Relative prefixes and anchors are kept.
    """
    file_part, hash_, fragment = target.partition("#")
    m = re.fullmatch(rf"((?:\.\.?/)*)openspec/changes/{re.escape(name)}/(.+)", file_part)
    if m is None:
        return target
    prefix, rest = m.groups()
    delta = DELTA_REST.fullmatch(rest)
    if delta is not None:
        new = f"{prefix}openspec/specs/{delta[1]}/spec.md"
    elif archived is not None:
        new = f"{prefix}openspec/changes/archive/{archived}/{rest}"
    else:
        return target
    return new + hash_ + fragment


def _archived_folder(root: Path, name: str) -> str | None:
    """The folder name the CLI gave the archived change, `<date>-<name>`, or None."""
    found = sorted(
        p.name
        for p in (root / "openspec" / "changes" / "archive").glob(f"*-{name}")
        if p.is_dir() and re.fullmatch(ARCHIVED + re.escape(name), p.name)
    )
    return found[-1] if found else None


def _blank(s: str) -> str:
    """`s` with every character but the newlines replaced by a space (same length, same lines)."""
    return re.sub(r"[^\n]", " ", s)


def _mask_code(text: str) -> str:
    """`text` with fenced and inline code blanked out, so link positions still line up with it."""
    out = []
    fence = None  # the opening fence of the code block we are in
    for line in text.splitlines(keepends=True):
        if fence is None:
            opened = FENCE_OPEN.match(line)
            if opened is not None:
                fence = opened[1]
                out.append(_blank(line))
                continue
            out.append(line)
            continue
        closing = FENCE_OPEN.match(line)
        if (
            closing is not None
            and closing[1][0] == fence[0]
            and len(closing[1]) >= len(fence)
            and not line[closing.end() :].strip()
        ):
            fence = None
        out.append(_blank(line))
    return INLINE_CODE.sub(lambda m: _blank(m[0]), "".join(out))


def _rewrite_text(text: str, name: str, archived: str | None) -> str:
    """`text` with the link destinations into the archived change `name` rewritten.

    Only real link destinations are rewritten: a destination inside fenced or inline code is an
    example and stays as it is.
    """
    masked = _mask_code(text)
    out = []
    last = 0
    for m in DEST.finditer(masked):
        out.append(text[last : m.start(2)])
        out.append(_rewrite_target(text[m.start(2) : m.end(2)], name, archived))
        last = m.end(2)
    out.append(text[last:])
    return "".join(out)


def rewrite_links(root: Path, name: str, pages: list[str]) -> list[str]:
    """Rewrite the links to the archived change `name` in the Markdown `pages` (repo-relative).

    Returns the pages that changed. Links from a how page to the delta spec of a change are dead
    once the CLI moved the folder; this makes them point at the living spec instead. Code (fenced
    or inline) is left alone.
    """
    archived = _archived_folder(root, name)
    changed = []
    for rel in pages:
        page = root / rel
        text = page.read_text(encoding="utf-8")
        new = _rewrite_text(text, name, archived)
        if new != text:
            mode = stat.S_IMODE(page.stat().st_mode)
            atomic_write(page, new, mode=mode)
            changed.append(rel)
    return changed


def _tracked_markdown(path: Path) -> list[str]:
    """Tracked Markdown files of the worktree outside openspec/."""
    out = git("ls-files", "-z", "--", "*.md", cwd=path).stdout
    return [f for f in out.split("\0") if f and not f.startswith("openspec/")]


def _unit(db: str, tid: str, s: dict) -> UnitRef | None:
    """The archive unit of the change whose record names `tid` as its archive ticket."""
    for rec in changes(s).changes(db):
        archive = getattr(rec, "archive", None)
        if archive is not None and archive.ticket == tid:
            return archive.ref
    return None


#: What the effects of the archive edges act on, set by `_go` for the one edge it fires.
_CTX: ContextVar[SimpleNamespace] = ContextVar("archive_ctx")

#: The node an outcome leaves; an archive record elsewhere runs the step without the engine.
_FROM = {
    "cannot-run": "start",
    "dispatched": "start",
    "archived": "run",
    "archive-failed": "run",
    "sent-back": "merge",
}


def _go(s: dict, unit: UnitRef | None, outcome: str, direct, **ctx) -> bool:
    """Fire `outcome` for the archive unit (False when the engine refused); without a unit, or
    away from the node the outcome leaves, run `direct` (the effect's body) alone."""
    x = SimpleNamespace(s=s, **ctx)
    if unit is not None:
        _, rec = changeflow._read(s, unit)
        if (rec.node or "start") == _FROM[outcome]:
            token = _CTX.set(x)
            try:
                return changeflow.fire(s, unit, outcome) is not None
            finally:
                _CTX.reset(token)
    if direct is not None:
        direct(x)
    return True


def _mark(s: dict, ref: UnitRef, node: str) -> None:
    """Store the archive node now, before the merge queue can see the ticket."""
    record, unit = changeflow._read(s, ref)
    changes(s).put(record.evolve(archive=replace(unit, node=node)))


def _hold_cannot_run(x) -> None:
    needs_human(x.db, x.tid, x.reason)


def _hold_failed(x) -> None:
    git("reset", "--hard", cwd=x.path, check=False)
    git("clean", "-fd", cwd=x.path, check=False)
    set_status(x.db, x.tid, "open")
    needs_human(x.db, x.tid, f"archiving {x.name} failed:\n{x.out}")


def _archive_done(x) -> None:
    changed = rewrite_links(x.path, x.name, _tracked_markdown(x.path))
    if changed:
        log(f"{x.tid}: pointed links to {x.name} at the archive in {', '.join(changed)}")
    body = (
        f"Merge the delta specs of the OpenSpec change {x.name} into the living specs "
        f"({', '.join(x.caps) or 'no capabilities'}) and move the change to the archive.\n\n"
        f"Ticket: {x.tid}"
    )
    commit_all(x.path, f"Archive OpenSpec change {x.name}", body)
    log(f"{x.tid}: archived {x.name}")


def _archive_done_direct(x) -> None:
    _archive_done(x)
    merge_or_hold(x.db, x.i, x.s)


@changeflow.effect("archive", "start>needs-human:cannot run")
def _fx_cannot_run(s, ref, transition) -> None:
    if (x := _CTX.get(None)) is not None:
        _hold_cannot_run(x)


@changeflow.effect("archive", "run>needs-human:failed")
def _fx_failed(s, ref, transition) -> None:
    if (x := _CTX.get(None)) is not None:
        _hold_failed(x)


@changeflow.effect("archive", "run>merge:archived")
def _fx_archived(s, ref, transition) -> None:
    if (x := _CTX.get(None)) is None:
        return
    _archive_done(x)  # an OSError of the link rewrite propagates: the node stays `run`
    _mark(s, ref, transition.after)
    merge_or_hold(x.db, x.i, s)


def _drop_sent_back(db, tid, s, unit: UnitRef | None = None) -> bool:
    """Forget the branch and worktree of a sent-back archive ticket; False if that failed.

    The archive is deterministic, so the retry archives again from the base branch tip, which
    also picks up a fix made there since the merge gate failed. The marker stays until the
    worktree and the branch are verifiably gone, so a failed cleanup is retried on the next pass.
    """
    repo = ticket_repo(s)
    rec = repo.ticket(db, tid)
    if not rec.sent_back:
        return True
    rp, path, branch = repo_path(db), wt_path(db, tid), rec.branch
    diag = []

    def run(*args):
        r = git(*args, cwd=rp, check=False)
        if r.returncode != 0:
            diag.append((r.stderr or "").strip())

    if path.exists():
        run("worktree", "remove", "--force", str(path))
    run("worktree", "prune")
    if isinstance(branch, str) and branch:
        run("branch", "-D", branch)
    left = []
    if path.exists():
        left.append(f"worktree {path}")
    if isinstance(branch, str) and branch:
        ref = git("rev-parse", "-q", "--verify", f"refs/heads/{branch}", cwd=rp, check=False)
        if ref.returncode == 0:
            left.append(f"branch {branch}")
    if left:
        what = " and ".join(left)
        log(f"{tid}: sent back, but could not remove {what}; retrying next pass: {' '.join(diag)}")
        return False
    repo.put(rec.evolve(sent_back=None))
    log(f"{tid}: sent back, archiving again from the base branch")
    _go(s, unit, "sent-back", None)
    return True


def _sync_base(db: str, i: dict, s: dict, path: Path) -> bool:
    """Bring the base into the integration branch, then the branch into the ticket worktree.

    The same sync and conflict handling as a ticket merge (`sync_integration` files the usual
    merge-resolve unit). False when the archive must wait: the base merge conflicted, could not
    be published, or the worktree could not take the synced branch.
    """
    found = change_of(db, i["id"], s)
    if found is None:
        return True
    branch = ticket_base(db, i, s)
    with pool.claim({pool.target_key(db, branch)}, wait=False) as ok:
        if not ok:
            log(f"{i['id']}: {branch} is merging; archive waits for its base merge")
            return False
        state = sync_integration(db, found, s)[0]
    if state in ("conflict", "retry"):
        log(f"{i['id']}: merging {base_of(db)} into {branch} did not finish ({state}); waiting")
        return False
    state, paths = merge_base_into(path, f"refs/heads/{branch}")
    if state != "merged":
        log(f"{i['id']}: could not bring {branch} into the archive worktree ({state}: {paths})")
        return False
    return True


@kind("openspec-archive")
def process_archive(db, i, role, rc, s):
    tid = i["id"]
    ref = spec_ref(i, db)
    unit = _unit(db, tid, s)
    if unit is not None and changeflow._read(s, unit)[1].node == "needs-human":
        changeflow.fire(s, unit, "selected")  # a human unblocked the ticket
    if not ref or ref.repo != db:
        reason = "archive ticket without a Spec: line for this repo"
        _go(s, unit, "cannot-run", _hold_cannot_run, db=db, tid=tid, reason=reason)
        return
    try:
        name = openspec.change_name(ref.path)
    except ValueError as e:
        _go(s, unit, "cannot-run", _hold_cannot_run, db=db, tid=tid, reason=str(e))
        return
    if not _drop_sent_back(db, tid, s, unit):
        return
    got = ticket_worktree(db, i, s)
    if got is None:
        return
    if not _sync_base(db, i, s, got[0]):
        return
    if not claimed(db, tid):
        return
    path, branch = got
    folder = path / ref.path
    if not (folder / openspec.MARKER).exists():
        set_status(db, tid, "open")
        return needs_human(db, tid, f"{ref.path} is not on {branch}; was it archived already?")
    if not _go(s, unit, "dispatched", None):
        return
    caps = openspec.capabilities(folder)
    cfg = C.repos[db]

    archive_cmd = [
        a.replace("{name}", name) for a in shlex.split(cfg.get("openspec_archive", DEFAULT_ARCHIVE))
    ]
    ok, out = _run(archive_cmd, path)
    if ok and caps:
        # Guard against archiving without merging the delta specs (a reported OpenSpec bug).
        touched = git("status", "--porcelain", "--", "openspec/specs", cwd=path).stdout.strip()
        if not touched:
            ok, out = (
                False,
                f"archive wrote nothing to openspec/specs although the change has "
                f"delta specs for {', '.join(caps)}.\n{out}",
            )
    if ok and (path / LOCK).exists():
        # The CLI left its lock behind; committing it would block every later archive.
        ok, out = False, f"the archive left {LOCK} behind; refusing to commit it.\n{out}"
    if ok:
        ok, out = _run(shlex.split(cfg.get("openspec_validate", DEFAULT_VALIDATE)), path)
    ctx = dict(db=db, tid=tid, i=i, path=path, name=name, caps=caps)
    if ok:
        try:
            _go(s, unit, "archived", _archive_done_direct, **ctx)
            return
        except OSError as e:
            out = f"could not rewrite the links to {name}: {e!r}"
    _go(s, unit, "archive-failed", _hold_failed, out=out, **ctx)
