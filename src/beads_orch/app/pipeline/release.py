"""The release and follow-up steps (ADR-0026, ADR-0103)."""

from __future__ import annotations

import copy
import re
from collections.abc import Callable
from datetime import UTC, datetime

from ...adapters.beads.bd import (
    bd_create,
    dep_add,
    ensure_ticket,
    issue,
    title_set,
)
from ...adapters.gate import run_command
from ...adapters.git import vcs
from ...adapters.git.ops import (
    create_tag,
    merge_base_into,
    ref_dir,
    release_worktree,
    tag_exists,
    throwaway_clone,
)
from ...adapters.notify import event as notify_event
from ...adapters.notify import safe
from ...core.approval import clean
from ...core.dispatch import check_change_name
from ...core.text import one_line
from ...platform import hooks, progress
from ...platform.config import (
    all_dbs,
    base_of,
    repo_path,
)
from ...platform.journal import iso
from ...platform.statelock import _rewrite_state
from ...platform.util import git, log
from ...store.runs import migrate_unreleased
from ...store.runs import stored as run_stored
from ...store.state import save_state
from .. import basegate, pool
from .. import gate as gates
from ..gitops import (
    release_movable,
)
from .human import (
    _RELEASE_TAG_RE,
    fragment_dir,
    fragment_types,
    last_release,
    next_version,
    towncrier_filename,
)
from .propose import follow_up_section, follow_up_text
from .run import (
    _ARCHIVE,
    _COMMIT_RE,
    CHANGE,
    RELEASE,
    VERSION_RE,
    Outcome,
    StepContext,
    _chore_prefix,
    _command_event,
    _id_or_none,
    _record,
    _release_state_ok,
    _released_changes,
    _rev,
    _run_event,
    _save,
    _timeout,
    render,
    values,
)

# ---------------------------------------------------------------- release (Decision 6)


def _fail(message: str, output: str = "", command: str | None = None, rc: int | None = None):
    return Outcome("fail", message, output, command, rc)


def _towncrier_paths(db: str, commit: str) -> tuple[str, str]:
    """(fragment directory, output file) of the towncrier configuration at `commit`."""

    def show(name: str) -> str | None:
        r = git("show", f"{commit}:{name}", cwd=ref_dir(db), check=False)
        return r.stdout if r.returncode == 0 else None

    pyproject, toml = show("pyproject.toml"), show("towncrier.toml")
    return fragment_dir(pyproject, toml), towncrier_filename(pyproject, toml)


def _release_version(ctx: StepContext, commit: str, base: str, rb: str) -> dict | Outcome:
    """Step 1: the version, the tag and the release branch checks."""
    db, rp = ctx.db, ref_dir(ctx.db)
    try:
        directory, _ = _towncrier_paths(db, commit)
    except ValueError as ex:
        return _fail(one_line(clean(str(ex)), 200))
    template = ctx.cfg.get("version_command")
    if template:
        try:
            cmd = render(template, values(ctx))
        except ValueError as ex:
            return _fail(str(ex))
        start = datetime.now(UTC)
        with throwaway_clone(db, "_release-version", commit) as path:
            run = run_command(db, path, cmd, _timeout(ctx), ticket=ctx.arg)
        _command_event(ctx, "version", cmd, run.rc, start)
        if run.setup_failed or run.rc is None or run.rc != 0:
            why = "gate_setup failed" if run.setup_failed else "timed out"
            if not run.setup_failed and run.rc is not None:
                why = f"version_command exited {run.rc}"
            return _fail(why, run.output)
        version = run.output.strip()
        if not VERSION_RE.fullmatch(version):
            return _fail("version_command printed no X.Y.Z version", run.output)
    else:
        r = git("ls-tree", "-z", commit, "--", directory + "/", cwd=rp, check=False)
        names = []
        for rec in (r.stdout or "").split("\0"):
            meta, _, name = rec.partition("\t")
            if meta.split()[1:2] == ["blob"]:
                names.append(name.rsplit("/", 1)[-1])
        types = fragment_types(names)
        if not types:
            ctx.record = ctx.record.evolve(nothing_released=True)
            return Outcome("done", f"nothing to release: no changelog fragment in {directory}")
        r = git("tag", "--merged", f"refs/heads/{base}", "--list", "v*", cwd=rp, check=False)
        prev = last_release((r.stdout or "").split())
        if prev is None:
            return _fail(
                f"no release tag vX.Y.Z reachable from {base}; "
                "create the first tag by hand or set version_command"
            )
        version = next_version(prev, types)
    if tag_exists(db, f"v{version}"):
        return _fail(f"tag v{version} exists; the existing tag is unchanged")
    if _rev(db, f"refs/heads/{rb}") is None:
        return _fail(f"branch {rb} not found")
    # the release commit is built on the run's commit, so the release branch must be contained
    # in that commit (not only in the base tip, which may have moved on since the change merge)
    r = git("merge-base", "--is-ancestor", f"refs/heads/{rb}", commit, cwd=rp, check=False)
    if r.returncode != 0:
        return _fail(f"{rb} has commits that {base} lacks; merge {rb} into {base} first")
    return {"version": version, "branch": f"{_chore_prefix()}/release-{version}"}


def _changelog_violation(status: str, directory: str, filename: str) -> str | None:
    """The first path of `git status --porcelain -z` that is not changelog output."""
    parts = status.split("\0")
    i = 0
    while i < len(parts):
        rec = parts[i]
        i += 1
        if len(rec) < 4:
            continue
        xy, path = rec[:2], rec[3:]
        if xy[0] in "RC":
            i += 1
        deleted = set(xy) <= {" ", "D"}
        if deleted and path.startswith(directory + "/"):
            continue
        if path == filename and not set(xy) & set("DURC"):
            continue
        return path
    return None


def _diff_violation(db: str, old: str, new: str, directory: str, filename: str) -> str | None:
    """REQ-153 (f): the first path of the commit diff that is not changelog output.

    Returns a path, or a message prefixed with "!" when the diff itself cannot be read.
    """
    r = git("diff", "--name-status", "-z", "--no-renames", old, new, cwd=ref_dir(db), check=False)
    if r.returncode:
        return "!git diff failed: " + (r.stderr or "").strip()[-200:]
    parts = (r.stdout or "").split("\0")
    for i in range(0, len(parts) - 1, 2):
        status, path = parts[i], parts[i + 1]
        if status == "D" and path.startswith(directory + "/"):
            continue
        if status in ("A", "M") and path == filename:
            continue
        return path
    return None


def _release_commit(ctx: StepContext, rel: dict, directory: str, filename: str) -> Outcome | None:
    """Step 2: gate, towncrier and the release commit in the release worktree."""
    rec, db = ctx.record, ctx.db
    if not gates.test_cmd({}, db, merge=True):
        return _fail(f"release needs [repos.{db}] test_command")
    reuse = tuple(x for x in (rec.commit, rel.get("commit")) if isinstance(x, str))
    version = rel["version"]
    with release_worktree(db, version, rel["branch"], str(rec.commit), reuse) as path:
        change = f"change {safe(rec.change, 100)}, " if rec.change else ""
        text = (
            f"pipeline {safe(db, 100)}: {change}release {safe(version, 100)} started: "
            "running the release gate"
        )
        try:
            notify_event("release-started", text, db=db, subject=db)
        except Exception as ex:  # noqa: BLE001 - a failed notification never stops the release
            log(f"pipeline {db}: notification failed: {type(ex).__name__}")
        try:
            tested = vcs(db).head(at=path)
        except Exception as ex:  # noqa: BLE001 - the reset never stops the release
            tested = None
            log(f"pipeline {db}: tested commit not read: {type(ex).__name__}: {ex}")
        ok, why, out = gates.release_gate(db, path, f"release-{version}")
        if not ok:
            return _fail(why, out)
        if tested:
            try:
                basegate.reset_covered_saved(db, tested)
            except Exception as ex:  # noqa: BLE001 - the reset never stops the release
                log(f"pipeline {db}: base gate count not reset: {type(ex).__name__}: {ex}")
        date = datetime.now(UTC).strftime("%Y-%m-%d")
        cmd = f"towncrier build --yes --version {version} --date {date}"
        start = datetime.now(UTC)
        run = run_command(db, path, cmd, _timeout(ctx), ticket=ctx.arg)
        _command_event(ctx, "towncrier", cmd, run.rc, start)
        if run.setup_failed:
            return _fail("gate_setup failed", run.output)
        if run.rc is None:
            return _fail(f"towncrier timed out after {_timeout(ctx)} s", run.output)
        if run.rc != 0:
            return _fail(f"towncrier exited {run.rc}", run.output)
        r = git("status", "--porcelain", "-z", "--untracked-files=all", cwd=path, check=False)
        if r.returncode:
            return _fail(f"git status failed: {(r.stderr or '').strip()[-200:]}")
        bad = _changelog_violation(r.stdout or "", directory, filename)
        if bad is not None:
            return _fail(f"release commit changes {bad} outside the changelog")
        branch = rel["branch"]
        r = git("symbolic-ref", "-q", "HEAD", cwd=path, check=False)
        if r.returncode == 0:
            return _fail(f"HEAD of the release worktree is attached to {(r.stdout or '').strip()}")
        if r.returncode != 1:
            return _fail(f"git symbolic-ref failed: {(r.stderr or '').strip()[-200:]}")
        r = git("rev-parse", "HEAD", cwd=path, check=False)
        before = (r.stdout or "").strip()
        if before not in reuse:
            return _fail(f"{branch} moved during the release ({before})")
        git("add", "-A", cwd=path, check=False)
        r = git(
            "-c",
            "core.hooksPath=/dev/null",
            "commit",
            "--no-verify",
            "-m",
            f"Release {version}",
            cwd=path,
            check=False,
        )
        if r.returncode:
            text = ((r.stderr or "") + (r.stdout or "")).strip()[-300:]
            return _fail(f"git commit failed: {text}")
        r = git("rev-parse", "HEAD", cwd=path, check=False)
        head = (r.stdout or "").strip()
        if not _COMMIT_RE.fullmatch(head):
            return _fail("git rev-parse HEAD failed after the release commit")
        bad = _diff_violation(db, str(rec.commit), head, directory, filename)
        if bad is not None:
            if bad.startswith("!"):
                return _fail(bad[1:])
            return _fail(f"release commit changes {bad} outside the changelog")
        with vcs(db)._branch_lock(branch):
            res = vcs(db).move_branch(
                branch,
                head,
                before,
                allowed=lambda b: b == branch,
                message=f"orch: release {version} commit",
            )
        if not res.ok:
            return _fail(
                f"publishing the release commit to {branch} failed ({res.kind}): {res.why}"
            )
        rel["commit"] = head
    return None


def _moved(ref: str, expected: str, actual: str | None) -> Outcome:
    return _fail(f"{ref} moved since the release commit ({expected} != {actual})")


def _rb_movable(ctx: StepContext, target: str) -> bool:
    """The release branch may move: the change kind asks gitops, the release kind its table."""
    if ctx.kind is CHANGE:
        return release_movable(ctx.db, target)
    return bool(
        "release" in ctx.cfg.get("steps", ())
        and target
        and target == ctx.cfg.get("release_branch")
        and target != base_of(ctx.db)
    )


def _release_merge(
    ctx: StepContext, rel: dict, rb: str, directory: str, filename: str
) -> Outcome | None:
    """Step 3: merge the release commit into the release branch (the merge service, REQ-653)."""
    from ...core.merge import MergeKind
    from .. import merge as app_merge

    spec = app_merge.release_spec(
        ctx, rel, MergeKind.RELEASE_INTO_RELEASE_BRANCH, rel["branch"], rb
    )
    res = app_merge.merge_release(ctx, rel, spec, paths=(directory, filename))
    if res.ok:
        return None
    if res.kind in ("check", "sync"):
        return _fail(res.why)
    return _fail(f"merge into {rb} failed ({res.kind}): {res.why}")


def _release_tag(ctx: StepContext, rel: dict) -> Outcome | None:
    """Step 4: the new annotated tag on the main merge."""
    tag = f"v{rel['version']}"
    if tag_exists(ctx.db, tag):
        return _fail(f"tag {tag} exists; the existing tag is unchanged")
    create_tag(ctx.db, tag, f"{ctx.db} {rel['version']}", rel["main_merge"])
    rel["tag"] = tag
    return None


def _is_ancestor(db: str, old: str, new: str) -> bool:
    r = git("merge-base", "--is-ancestor", old, new, cwd=ref_dir(db), check=False)
    return r.returncode == 0


def _merge_base_into_release(
    ctx: StepContext, rel: dict, base: str, directory: str, filename: str
) -> Outcome | None:
    """Step 5, part 3: fast-forward B to main_merge, merge the base, guard, set `release.back`."""
    db, branch, main_merge = ctx.db, rel["branch"], rel["main_merge"]
    ref = f"refs/heads/{branch}"
    tip = _rev(db, ref)
    if rel.get("back") is not None:
        if tip != rel["back"]:
            return _moved(ref, rel["back"], tip)
    elif tip == rel["commit"]:
        # a fast-forward: the release commit is a parent of the release merge
        with vcs(db)._branch_lock(branch):
            res = vcs(db).move_branch(
                branch,
                main_merge,
                rel["commit"],
                allowed=lambda b: b == branch,
                message=f"orch: release {rel['version']}",
            )
        if not res.ok:
            return _fail(f"moving {branch} to the release merge failed ({res.kind}): {res.why}")
        tip = main_merge
    elif tip != main_merge:
        return _moved(ref, rel["commit"], tip)
    old = _rev(db, f"refs/heads/{base}")
    if old is None:
        return _fail(f"branch {base} not found")
    reuse = tuple(x for x in (main_merge, rel.get("back")) if isinstance(x, str))
    with release_worktree(db, rel["version"], branch, rel["commit"], reuse) as path:
        state, paths = merge_base_into(path, f"refs/heads/{base}")
        if state != "merged":
            shown = one_line(clean(", ".join(paths[:5])), 250)
            return _fail(
                f"{base} moved since the release and the merge back conflicts in {shown}; "
                f"merge {branch} into {base} by hand, then orch pipeline skip release"
            )
        r = git("rev-parse", "HEAD", cwd=path, check=False)
        head = (r.stdout or "").strip()
        if not _COMMIT_RE.fullmatch(head):
            return _fail("git rev-parse HEAD failed after the merge back")
        bad = _diff_violation(db, old, head, directory, filename)
        if bad is not None:
            if bad.startswith("!"):
                return _fail(bad[1:])
            return _fail(f"merge back changes {bad} outside the changelog")
        if tip is None:
            return _fail(f"branch {branch} not found")
        with vcs(db)._branch_lock(branch):
            res = vcs(db).move_branch(
                branch,
                head,
                tip,
                allowed=lambda b: b == branch,
                message=f"orch: release {rel['version']} merge back",
            )
        if not res.ok:
            return _fail(f"publishing the merge back to {branch} failed ({res.kind}): {res.why}")
        rel["back"] = head
    return None


def _release_back(
    ctx: StepContext, rel: dict, base: str, rb: str, directory: str, filename: str
) -> Outcome | None:
    """Step 5: merge the release branch back into the base (a moved base is merged in first)."""
    from ...core.merge import MergeKind
    from .. import merge as app_merge

    if rel.get("merged_back") is not None:
        return None
    db, branch = ctx.db, rel["branch"]
    base_ref = f"refs/heads/{base}"
    fast = rel.get("back") is None and _is_ancestor(db, base_ref, f"refs/heads/{rb}")
    spec = app_merge.release_spec(
        ctx, rel, MergeKind.RELEASE_MERGE_BACK, rb if fast else branch, base
    )
    res = app_merge.merge_release(ctx, rel, spec, paths=(directory, filename))
    if res.ok:
        return None
    if res.kind in ("check", "sync"):
        return _fail(res.why)
    if fast and res.kind == "conflict":
        return _fail(
            f"{base} moved since the release; merge {rb} into {base} by hand, "
            "then orch pipeline skip release"
        )
    if res.kind == "conflict" and not fast and not _is_ancestor(db, base_ref, rel["back"]):
        return Outcome("wait", f"{base} moved during the merge back; merging again")
    return _fail(f"merge into {base} failed ({res.kind}): {res.why}")


def _release(ctx: StepContext) -> Outcome:
    """`release`: version, release commit, merges and tag, resumable (ADR-0026 Decision 6)."""
    rec = ctx.record
    if ctx.kind is CHANGE and not rec.change and "propose" in rec.steps[: rec.index]:
        log(f"pipeline {ctx.db}: run {rec.run} skips release: no change merge in this run")
        return Outcome("done", "skipped: no change merge in this run")
    try:
        return _release_steps(ctx)
    except (ValueError, RuntimeError, OSError) as ex:
        return _fail(one_line(clean(str(ex)), 250))


def _keep_release(ctx: StepContext, rel: dict) -> None:
    """Put the recorded release `rel` on the run record when it changed."""
    if rel and dict(ctx.record.release or {}) != rel:
        ctx.record = ctx.record.evolve(release=dict(rel))


def _release_steps(ctx: StepContext) -> Outcome:
    db = ctx.db
    base, rb = base_of(db), ctx.cfg.get("release_branch")
    commit = ctx.record.commit
    if not (isinstance(commit, str) and _COMMIT_RE.fullmatch(commit)):
        return _fail("no commit to release")
    if not isinstance(rb, str) or not rb:
        return _fail("no release_branch configured")
    rel: dict = dict(ctx.record.release) if ctx.record.release is not None else {}
    if "version" not in rel:
        with progress.phase(f"pipeline {db}", "release: version"):
            first = _release_version(ctx, commit, base, rb)
        if isinstance(first, Outcome):
            return first
        rel = first
        _keep_release(ctx, rel)
    try:
        out = _release_flow(ctx, rel, base, rb, commit)
    finally:
        _keep_release(ctx, rel)  # a hard stop or a hold resumes from what was recorded
    if out is not None:
        return out
    rec = ctx.record.evolve(release_version=rel["version"], tag=rel["tag"])
    if ctx.kind is RELEASE:
        rec = rec.evolve(
            last={
                "version": rel["version"],
                "tag": rel["tag"],
                "run": rec.run,
                "at": iso(ctx.now),
            }
        )
    ctx.record = rec
    change = _released_changes(ctx.s, ctx.db, run_stored(rec))
    _run_event(
        ctx.db,
        rec,
        ctx.kind,
        ctx.step,
        "released",
        version=rel["version"],
        tag=rel["tag"],
        changes=change,
    )
    return Outcome("done", f"released v{rel['version']}")


def _release_flow(ctx: StepContext, rel: dict, base: str, rb: str, commit: str) -> Outcome | None:
    """The steps of the release after its version; None when the release is complete."""
    db = ctx.db
    if not _release_state_ok(rel, ctx.record.release_version, ctx.record.tag):
        return _fail("state entry malformed: release")
    try:
        directory, filename = _towncrier_paths(db, commit)
    except ValueError as ex:
        return _fail(one_line(clean(str(ex)), 200))
    if "commit" not in rel:
        with progress.phase(
            f"pipeline {db}",
            f"release: release gate and changelog on {rel['branch']}",
            expect=progress.estimate("gate", db, {"stage": "release", "outcome": "passed"}),
        ):
            out = _release_commit(ctx, rel, directory, filename)
        if out is not None:
            return out
    base_key = pool.target_key(db, base)
    waited: list[str] = []

    def on_wait(busy: set[str]) -> None:
        branch = base if base_key in busy else rb
        waited.append(branch)
        # persist the recorded release before a long wait, so a hard kill resumes from it
        _keep_release(ctx, rel)
        _save(ctx.s, ctx.record)
        save_state(ctx.s)
        log(f"pipeline {db}: release waits for the merge queue of {one_line(clean(branch), 200)}")

    with pool.claim(
        {pool.target_key(db, rb), base_key}, wait=True, stopping=ctx.stopping, on_wait=on_wait
    ) as ok:
        if not ok:
            branch = waited[0] if waited else base
            return Outcome(
                "wait", f"release waits for the merge queue of {one_line(clean(branch), 200)}"
            )
        if "main_merge" not in rel:
            with progress.phase(f"pipeline {db}", f"release: merge into {rb}"):
                out = _release_merge(ctx, rel, rb, directory, filename)
            if out is not None:
                return out
        if "tag" not in rel:
            with progress.phase(f"pipeline {db}", f"release: tag v{rel['version']}"):
                out = _release_tag(ctx, rel)
            if out is not None:
                return out
        with progress.phase(f"pipeline {db}", f"release: merge back into {base}"):
            out = _release_back(ctx, rel, base, rb, directory, filename)
        return out
    return None


def _follow_up_done(db: str, message: str) -> Outcome:
    log(f"pipeline {db}: {message}")
    return Outcome("done", message)


def _follow_up_dir(db: str, commit: str, name: str) -> str | None:
    """The last archive folder `<date>-<name>` at `commit`; git failures propagate."""
    r = git("ls-tree", "--name-only", commit, "--", _ARCHIVE, cwd=repo_path(db))
    pattern = re.compile(r"\d{4}-\d{2}-\d{2}-" + re.escape(name))
    found = sorted(
        last for line in r.stdout.split("\n") if pattern.fullmatch(last := line.rsplit("/", 1)[-1])
    )
    return found[-1] if found else None


def _contained(db: str, rec: dict, tag: str) -> bool:
    """A record is contained in `tag` when its commit is an ancestor; no commit counts as yes."""
    commit = rec.get("commit")
    if commit is None:
        return True
    ref = f"refs/tags/{tag}"
    if git(
        "rev-parse", "--verify", "-q", f"{ref}^{{commit}}", cwd=ref_dir(db), check=False
    ).returncode:
        return True  # the tag is not in the repo: nothing to compare with, as before
    return _is_ancestor(db, commit, ref)


def _lowest_containing_tag(db: str, commit: str) -> str | None:
    """The lowest `v<x>.<y>.<z>` tag that contains `commit`, or None."""
    r = git("tag", "--contains", commit, "--list", "v*", cwd=ref_dir(db))
    found = []
    for line in r.stdout.split("\n"):
        m = _RELEASE_TAG_RE.fullmatch(line.strip())
        if m:
            found.append(((int(m[1]), int(m[2]), int(m[3])), line.strip()))
    return min(found)[1] if found else None


_VERSIONED_TITLE_RE = re.compile(r"\(v\d+\.\d+\.\d+\)")


def _follow_up(ctx: StepContext) -> Outcome:
    """`follow-up`: done at once; the request is filed by the pass (REQ-606, ADR-0129)."""
    return _follow_up_done(ctx.db, "follow-up: filed at the change merge")


def _follow_up_record(rec: object) -> dict | None:
    """The validated request, or None when its fields are not what the subscriber writes."""
    if not isinstance(rec, dict):
        return None
    db, name, commit = rec.get("db"), rec.get("name"), rec.get("commit")
    if not (isinstance(db, str) and db in all_dbs() and isinstance(name, str)):
        return None
    ticket = rec.get("ticket")
    if ticket is not None and _id_or_none(ticket) is None:
        return None
    if commit is None and ticket is not None:
        commit = None  # a migrated record without a commit counts as contained
    elif not (isinstance(commit, str) and _COMMIT_RE.fullmatch(commit)):
        return None
    try:
        check_change_name(name)
    except ValueError:
        return None
    run, tag = rec.get("run"), rec.get("tag")
    return {
        "db": db,
        "name": name,
        "change": rec.get("change") if isinstance(rec.get("change"), str) else None,
        "commit": commit,
        "ticket": ticket,
        "due": rec.get("due") is True,
        "run": run if isinstance(run, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,40}", run) else None,
        "tag": tag if isinstance(tag, str) and _RELEASE_TAG_RE.fullmatch(tag) else None,
    }


def _update_record(s, k: str, fn: Callable[[dict], None] | None = None) -> None:
    """Change (`fn`) or delete (None) the request `k` on disk, field by field, under the lock.

    A mark of a concurrent release job on another field survives; `s` and its base follow the
    disk record so that a later `save_state(s)` sees no change of it.
    """
    out: list[dict | None] = [None]

    def apply(doc: dict) -> dict:
        sec = doc.get("follow_ups")
        if isinstance(sec, dict) and k in sec:
            if fn is None:
                del sec[k]
            elif isinstance(sec[k], dict):
                fn(sec[k])
                out[0] = copy.deepcopy(sec[k])
        return doc

    _rewrite_state(apply, "follow-up")
    base = getattr(s, "_base", None)
    for sec in (s.get("follow_ups"), base.get("follow_ups") if isinstance(base, dict) else None):
        if isinstance(sec, dict):
            if out[0] is None:
                sec.pop(k, None)
            else:
                sec[k] = copy.deepcopy(out[0])


def _file_follow_up(s, k: str, rec: dict) -> None:
    """File the request; the record is dropped when done, kept (with its ticket or not) else."""
    db, name, commit = rec["db"], rec["name"], rec["commit"]
    try:
        folder = _follow_up_dir(db, commit, name)
        path = f"{_ARCHIVE}{folder}/tasks.md"
        listed = (
            git("ls-tree", "--name-only", commit, "--", path, cwd=repo_path(db)) if folder else None
        )
        if listed is None or not listed.stdout.strip():
            log(f"pipeline {db}: follow-up: no archived tasks.md of {name}")
            _update_record(s, k)
            return
        shown = git("show", f"{commit}:{path}", cwd=repo_path(db))
        section = follow_up_section(shown.stdout)
        if section is None:
            log(f"pipeline {db}: follow-up: no Workflow follow-up in tasks.md")
            _update_record(s, k)
            return
        tag = _lowest_containing_tag(db, commit)
        tid = ensure_ticket(
            db,
            f"follow-up:{name}:{commit}",
            f"Workflow follow-up of {name} ({tag or 'unreleased'})",
            follow_up_text(name, tag, None, path, commit, section),
            ["human-task"],
            2,
            None,
            "task",
            create=bd_create,
        )
    except Exception as ex:  # noqa: BLE001 - the record stays for the next pass
        log(f"pipeline {db}: follow-up: {name} not filed: {type(ex).__name__}; retried next pass")
        return
    if tag is not None:
        _update_record(s, k)  # a tagged ticket needs no versioning
    else:
        # `due` and the run of a release that tagged the commit meanwhile stay on disk.
        _update_record(s, k, lambda d: d.__setitem__("ticket", tid))
    spec = _record(s, rec["change"]) if rec["change"] else None
    target = _id_or_none(getattr(spec, "change_ticket", None))
    if target is not None:
        try:
            linked = dep_add(db, tid, target, "related")
        except Exception:  # noqa: BLE001 - a refused link does not fail the filing
            linked = False
        if not linked:
            log(f"pipeline {db}: follow-up: link to {target} not added")
    log(f"pipeline {db}: follow-up: created {tid}")


def _version_follow_up(s, k: str, rec: dict) -> None:
    """Version the ticket of a due request; the record is dropped when done, else kept."""
    db, tid = rec["db"], rec["ticket"]
    try:
        commit = rec["commit"]
        tag = rec["tag"] or (_lowest_containing_tag(db, commit) if commit else None)
        if tag is None or not _contained(db, rec, tag):
            log(f"pipeline {db}: follow-up: {tid} not in {tag or 'a release'}, kept")

            def unmark(d: dict) -> None:
                if d.get("run") == rec["run"] and d.get("tag") == rec["tag"]:  # no newer mark
                    d["due"] = False

            _update_record(s, k, unmark)
            return
        earlier = _lowest_containing_tag(db, commit) if commit else None
        row = issue(db, tid)
        if (
            earlier is not None
            and earlier != tag
            and not _VERSIONED_TITLE_RE.search(str(row.get("title") or ""))
        ):
            tag = earlier  # released in an earlier tag and still unversioned: that is its version
        if earlier is not None and earlier != tag:
            log(f"pipeline {db}: follow-up: {tid} already released in {earlier}, not versioned")
        elif _VERSIONED_TITLE_RE.search(str(row.get("title") or "")):
            log(f"pipeline {db}: follow-up: {tid} already carries a version, not versioned")
        elif row.get("status") == "closed":
            log(f"pipeline {db}: follow-up: {tid} closed before {tag}, not versioned")
        else:
            via = f" (pipeline run {rec['run']})" if rec["run"] else ""
            title_set(
                db,
                tid,
                f"Workflow follow-up of {rec['name']} ({tag})",
                f"released as {tag}{via}",
            )
            log(f"pipeline {db}: follow-up: {tid} versioned as {tag}")
    except Exception as ex:  # noqa: BLE001 - `due` stays for the next pass
        why = type(ex).__name__
        log(f"pipeline {db}: follow-up: {tid} not versioned: {why}; retried next pass")
        return
    _update_record(s, k)


def follow_ups(s) -> None:
    """File and version the follow-up requests once per pass, whatever the runs' state.

    A failure of one record is logged and keeps it; it never reaches the loop (REQ-604, REQ-605).
    """
    section = s.get("follow_ups")
    if not isinstance(section, dict):
        return
    for k, raw in list(section.items()):
        try:
            rec = _follow_up_record(raw)
            shown = one_line(clean(str(k)), 80)
            if rec is None:
                log(f"pipeline: follow-up: dropped a malformed record {shown}")
                _update_record(s, str(k))
            elif rec["ticket"] is None:
                _file_follow_up(s, str(k), rec)
            elif rec["due"]:
                _version_follow_up(s, str(k), rec)
        except Exception as ex:  # noqa: BLE001 - a hook or record never stops the loop
            log(f"pipeline: follow-up: record failed: {type(ex).__name__}; retried next pass")


def migrate_follow_ups() -> int:
    """Once: move the entries' `unreleased` records into `follow_ups` (REQ-606, ADR-0129).

    Runs not yet past `follow-up` get a request at their commit. A malformed record or run is
    skipped and logged. Returns the number of records written; 0 when already migrated.
    """
    written: list[int | None] = [None]

    def apply(doc: dict) -> dict:
        doc, written[0] = migrate_unreleased(doc)
        return doc

    _rewrite_state(apply, "follow-up")
    n = written[0] or 0
    if written[0] is not None:
        log(f"follow-up: migrated {n} records")
    return n


hooks.step_kind("release", builtin=True)(_release)
hooks.step_kind("follow-up", builtin=True)(_follow_up)
