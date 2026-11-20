"""Thin wrapper around the `bd` CLI; every repo has its own database."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import subprocess
import threading
import time
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ...core.text import one_line
from ...platform.config import all_dbs, repo_path
from ...platform.feature_registry import Feature, register_feature
from ...platform.instance import instance_id, known_instance_id
from ...platform.util import log, sh

HOLD_LABELS = frozenset({"awaiting-review", "needs-human", "ready-to-merge", "awaiting-repo"})


def bd_env(db: str) -> dict[str, str]:
    """Environment of orch's own `bd` calls; agents never get BEADS_ACTOR (REQ-413)."""
    env = {"BEADS_DIR": str(repo_path(db) / ".beads")}
    actor = known_instance_id()  # no file is created for a read-only command; a claim creates it
    return env | {"BEADS_ACTOR": actor} if actor else env


# Lock order (ADR-0046 Decisions 2, 11, 12): the state lock is the outermost and is never taken
# again inside itself. The bd lock of a database and the branch lock of a (repo, branch) are
# innermost: held around one subprocess or one ref read and move, never while taking another lock.
_db_locks: dict[str, threading.Lock] = {}
_db_locks_guard = threading.Lock()


def _db_lock(db: str) -> threading.Lock:
    with _db_locks_guard:
        return _db_locks.setdefault(db, threading.Lock())


# Own-call counters (ADR-0115 Decision 8, REQ-569): per db, only while counting is on. The guard
# is held only around dict updates, never while the bd lock is taken or wanted.
_counts_guard = threading.Lock()
_counts: dict[str, dict] = {}
_counting = False
_SUB_RE = re.compile(r"[a-z-]{1,32}")


def set_counting(on: bool) -> None:
    """Switch the own-call counters on or off; off drops the counts."""
    global _counting
    with _counts_guard:
        _counting = bool(on)
        if not on:
            _counts.clear()


def _count(db: str, argv: Sequence[str] | None = None, **add: float) -> None:
    with _counts_guard:
        if not _counting:
            return
        c = _counts.setdefault(db, {"calls": {}, "cache_hits": 0, "run_s": 0.0, "wait_s": 0.0})
        if argv is not None:
            sub = argv[0] if argv and _SUB_RE.fullmatch(argv[0]) else "other"
            c["calls"][sub] = c["calls"].get(sub, 0) + 1
        for k, v in add.items():
            c[k] += v


def take_counts() -> dict[str, dict]:
    """The dbs with calls or cache hits since the last take, and reset the counts."""
    with _counts_guard:
        out = {db: c for db, c in _counts.items() if c["calls"] or c["cache_hits"]}
        _counts.clear()
    return out


READ_SUBCOMMANDS = frozenset({"show", "list", "ready"})
# The pass cache (ADR-0115 Decisions 6, 7): stored stdout per db and argv, valid within one pass of
# the main loop thread. It takes no lock; clearing a db is one atomic `pop`.
_cache: dict[str, dict[tuple[str, ...], str]] = {}
_cache_owner: int | None = None
_fresh_local = threading.local()


@contextlib.contextmanager
def _fresh_reads() -> Iterator[None]:
    """Reads of this thread inside the block bypass the pass cache (REQ-568)."""
    before = getattr(_fresh_local, "on", False)
    _fresh_local.on = True
    try:
        yield
    finally:
        _fresh_local.on = before


fresh_reads = _fresh_reads  # the public name for callers outside this module


@contextlib.contextmanager
def pass_cache() -> Iterator[None]:
    """Serve repeated bd reads of the entering thread from stored output until the block ends."""
    global _cache_owner
    me = threading.get_ident()
    if _cache_owner == me:
        yield
        return
    if _cache_owner is not None:
        raise RuntimeError("a bd pass cache is already active in another thread")
    _cache.clear()
    _cache_owner = me
    try:
        yield
    finally:
        _cache.clear()
        _cache_owner = None


def _run(
    db: str,
    argv: list[str],
    *,
    check: bool,
    timeout: float | None = None,
    store: bool = False,
) -> subprocess.CompletedProcess:
    """The one path to a bd subprocess: under the db lock; a write clears the db's cache.

    With `store`, a successful read is stored while the lock is still held, so a write of another
    thread cannot clear the db's entries between the read and its store.
    """
    asked = time.monotonic()
    started = asked
    ended = asked
    try:
        with _db_lock(db):  # one bd call at a time per database
            started = time.monotonic()
            ended = started
            try:
                if not argv or argv[0] not in READ_SUBCOMMANDS:
                    _cache.pop(db, None)
                r = sh(
                    ["bd", *argv],
                    cwd=repo_path(db),
                    check=check,
                    extra_env=bd_env(db),
                    timeout=timeout,
                )
                if store and not r.returncode:
                    _cache.setdefault(db, {})[tuple(argv)] = r.stdout
                return r
            finally:
                ended = time.monotonic()
    finally:
        # counted after the bd lock is released: the count guard never nests with it
        _count(db, argv, wait_s=started - asked, run_s=ended - started)


def bd(db, *args, js=False, check=True, fresh=False):
    argv = list(args) + (["--json"] if js else [])
    cacheable = (
        not fresh
        and not getattr(_fresh_local, "on", False)
        and bool(args)
        and args[0] in READ_SUBCOMMANDS
        and _cache_owner == threading.get_ident()
    )
    key = tuple(argv)
    stdout = _cache.get(db, {}).get(key) if cacheable else None
    if stdout is not None:
        _count(db, cache_hits=1)
    if stdout is None:
        r = _run(db, argv, check=check, store=cacheable)
        stdout = r.stdout
        if r.returncode:
            return None if js else stdout
    if not js:
        return stdout
    out = stdout.strip()
    if not out:
        return None
    return json.loads(out)


GC_ARGV = ("gc", "--skip-decay", "--force")
GC_TIMEOUT_S = 3600


def _tree_bytes(root: Path, skip: Path | None) -> int:
    """Sum of file sizes under root without skip; symlinks count 0 and are not followed."""
    total = 0
    if root.is_symlink():
        return 0
    stack = [root]
    while stack:
        d = stack.pop()
        if skip is not None and d == skip:
            continue
        try:
            with os.scandir(d) as it:
                entries = list(it)
        except OSError:
            continue
        for e in entries:
            try:
                if e.is_symlink():
                    continue
                if e.is_dir(follow_symlinks=False):
                    stack.append(Path(e.path))
                elif e.is_file(follow_symlinks=False):
                    total += e.stat(follow_symlinks=False).st_size
            except OSError:
                continue
    return total


def store_bytes(db: str) -> int:
    """Size of the repo's .beads without .beads/backup."""
    beads = repo_path(db) / ".beads"
    return _tree_bytes(beads, beads / "backup")


def backup_bytes(db: str) -> int:
    """Size of .beads/backup alone."""
    return _tree_bytes(repo_path(db) / ".beads" / "backup", None)


@dataclass(frozen=True)
class GcResult:
    ok: bool
    duration_s: float
    store_before: int
    store_after: int
    reason: str


def gc(db: str) -> GcResult:
    """Run the fixed `bd gc` under the repo's bd lock; never parses its output (REQ-565)."""
    before = store_bytes(db)
    t0 = time.monotonic()
    ok, reason, detail = True, "", ""
    try:
        r = _run(db, list(GC_ARGV), check=False, timeout=GC_TIMEOUT_S)
        if r.returncode:
            ok = False
            reason = f"exit {r.returncode}"
            detail = one_line(r.stderr or r.stdout or "", 200)
    except subprocess.TimeoutExpired:
        ok, reason = False, "timeout"
    except (OSError, subprocess.SubprocessError) as e:
        ok, reason, detail = False, type(e).__name__, one_line(e, 200)
    duration = time.monotonic() - t0
    after = store_bytes(db)
    if not ok:
        # bd's own text goes to the log only, never into the result or the journal (REQ-111 f)
        log(f"bd gc {db} failed: {reason}" + (f": {detail}" if detail else ""))
    return GcResult(ok, duration, before, after, reason)


def one(d):
    return (d[0] if d else {}) if isinstance(d, list) else (d or {})


def locate(tid: str) -> str | None:
    """The database whose `bd show` returns `tid`, in configured order, or None."""
    for db in all_dbs():
        if one(bd(db, "show", tid, js=True, check=False)).get("id") == tid:
            return db
    return None


def issue(db, tid):
    return one(bd(db, "show", tid, js=True))


def show_many(db: str, ids: Sequence[str], *, check: bool = True) -> list[dict]:
    """Show several issues with one call, preserving the caller's failure policy."""
    rows = bd(db, "show", *ids, js=True, check=check)
    if rows is None:
        return []
    return rows if isinstance(rows, list) else [rows]


def list_issues(
    db: str,
    *,
    label: str | None = None,
    limit: int = 0,
    include_closed: bool = True,
    check: bool = True,
) -> list[dict]:
    """List issues with the same argument order as the existing raw list calls."""
    args = ["list"]
    if include_closed:
        args.append("--all")
    if label is not None:
        args += ["--label", label]
    args += ["--limit", str(limit)]
    rows = bd(db, *args, js=True, check=check)
    if rows is None:
        return []
    return rows.get("issues", []) if isinstance(rows, dict) else rows


def list_probe(db: str) -> object:
    """Raw `bd list --limit 1` result for the doctor: parsed JSON or None, exceptions pass."""
    return bd(db, "list", "--limit", "1", js=True, check=False)


def recover_claim(db: str, tid: str) -> object:
    """Hand an interrupted run's claim back: open, no assignee; a failure is ignored."""
    return bd(db, "update", tid, "--status", "open", "--assignee", "", check=False)


def reopen(db: str, tid: str) -> None:
    """Reopen one issue."""
    bd(db, "reopen", tid)


def set_assignee(db: str, tid: str, who: str) -> None:
    """Restore or clear an assignee with the existing single-argument flag form."""
    bd(db, "update", tid, f"--assignee={who}")


def memories(db: str, *, check: bool = False) -> dict[str, str]:
    """Read memories as data, accepting both Beads' mapping and row-list shapes."""
    rows = bd(db, "memories", js=True, check=check)
    if isinstance(rows, list):
        rows = {
            e.get("key", "?"): e.get("value") or e.get("body", "")
            for e in rows
            if isinstance(e, dict)
        }
    return {str(k): str(v) for k, v in rows.items()} if isinstance(rows, dict) else {}


def labels(i):
    return i.get("labels") or []


def label_value(i, prefix):
    return next((lb[len(prefix) :] for lb in labels(i) if lb.startswith(prefix)), None)


def role_of(i):
    return label_value(i, "role:")


def bd_create(
    db,
    title,
    desc,
    lbls,
    prio=2,
    parent=None,
    itype="task",
    inherit_labels: bool = True,
    metadata: dict | None = None,
):
    args = ["create", title, "-t", itype, "-d", desc, "-p", str(prio)]
    if lbls:
        args += ["-l", ",".join(lbls)]
    if parent:
        args += ["--parent", parent]
    if not inherit_labels:
        args.append("--no-inherit-labels")
    if metadata:
        args += ["--metadata", json.dumps(metadata)]
    return one(bd(db, *args, js=True))["id"]


ORCH_KEY_PREFIX = "orch-key: "


def find_keyed_row(db: str, key: str, closed_ok: bool) -> dict | None:
    """The row of the ticket whose description carries the marker of `key`, else None.

    `closed_ok` also searches closed tickets (a human may close a task while orch is down).
    A failing lookup raises: it is never read as "no ticket".
    """
    marker = ORCH_KEY_PREFIX + key
    with _fresh_reads():
        rows = all_issues(db) if closed_ok else open_issues(db)
    for x in rows:
        if marker in (x.get("description") or "").splitlines():
            return x
    return None


def find_keyed(db: str, key: str, closed_ok: bool) -> str | None:
    """The id of the ticket of `key`, else None (see `find_keyed_row`)."""
    row = find_keyed_row(db, key, closed_ok)
    return None if row is None else str(row["id"])


def key_part(text: str) -> str:
    """A short stable digest of free text, for the part of a key that names it."""
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def ensure_ticket(
    db: str,
    key: str,
    title: str,
    desc: str,
    lbls: list[str],
    prio: int = 2,
    parent: str | None = None,
    itype: str = "task",
    create=None,
    closed_ok: bool = True,
    legacy=None,
    **extra,
) -> str:
    """Create the ticket of `key` once; later calls with the same key return that ticket.

    The last description line is `orch-key: <key>`; a crash between creating and saving state
    then finds the ticket again instead of creating a second one. `closed_ok=False` reuses only
    an open ticket, for keys whose episode can recur (a new hold at the same step). `legacy`
    is an optional callable returning the id of a ticket made before the marker existed (or
    None); it is asked after the marker lookup. A failed lookup raises and creates nothing, so
    callers keep their hold/retry behaviour.
    """
    found = find_keyed(db, key, closed_ok)
    if found is None and legacy is not None:
        found = legacy()
    if found is not None:
        return found
    make = create or bd_create
    return make(db, title, f"{desc}\n\n{ORCH_KEY_PREFIX}{key}", lbls, prio, parent, itype, **extra)


def create_child(
    db: str,
    title: str,
    desc: str,
    lbls: list[str],
    prio: int,
    parent: str,
    itype: str,
    fallback_parent: str | None,
    metadata: dict | None = None,
    key: str | None = None,
    closed_ok: bool = False,
) -> tuple[str, bool]:
    """Create below a parent, falling back per ADR-0041 Decision 3 (REQ-247/REQ-248).

    With `key` a ticket carrying the marker is reused. It counts as created below the parent
    only when it really is a child of it; a fallback ticket adopted after a crash is reported
    as placed elsewhere and gets its related link. A failing lookup raises.
    """
    extra: dict = {"metadata": metadata} if metadata else {}
    below = False
    new: str | None = None
    if key is not None:
        row = find_keyed_row(db, key, closed_ok)  # a failing lookup raises: nothing is created
        if row is not None:  # adopted after a crash: is it really below the parent?
            new = str(row["id"])
            below = row.get("parent") == parent
        desc = f"{desc}\n\n{ORCH_KEY_PREFIX}{key}"
    if new is None:
        # inherit_labels=False applies only below the parent; the fallback creation omits it
        try:
            new = bd_create(
                db, title, desc, lbls, prio, parent, itype, inherit_labels=False, **extra
            )
            below = True
        except (RuntimeError, OSError, subprocess.SubprocessError) as error:
            log(
                f'{parent}: child "{one_line(title, 60)}" not created below {parent}: '
                f"{one_line(error, 200)}"
            )
            new = bd_create(db, title, desc, lbls, prio, fallback_parent, itype, **extra)
    if below:
        return new, True
    try:
        if not dep_add(db, new, parent, "related"):  # idempotent: an existing link is kept
            log(f"{new}: could not add related link to {parent}")
    except (RuntimeError, OSError, subprocess.SubprocessError):
        log(f"{new}: could not add related link to {parent}")
    return new, False


_CLAIMED_BY = re.compile(r"already claimed by (\S+)")
_no_claim_flag: set[str] = set()


def claim(db: str, tid: str) -> str | None:
    """Set the ticket in_progress for this instance: None, or the assignee that holds it."""
    instance_id()  # creates `<data>/instance` before bd_env reads it
    if db in _no_claim_flag:
        set_status(db, tid, "in_progress")
        return None
    r = _run(db, ["update", tid, "--claim"], check=False)
    if r.returncode == 0:
        _held.add((db, tid))
        return None
    err = (r.stderr or "") + (r.stdout or "")
    if "unknown flag" in err:
        log(f"{db}: bd update has no --claim, claiming with --status in_progress")
        _no_claim_flag.add(db)
        set_status(db, tid, "in_progress")
        return None
    m = _CLAIMED_BY.search(err)
    if m:
        if m.group(1) == instance_id():  # a self-claim bd refuses: not another actor
            set_status(db, tid, "in_progress")
            _held.add((db, tid))
            return None
        return m.group(1)
    with _fresh_reads():
        holder = issue(db, tid).get("assignee") or ""
    if holder and holder != instance_id():
        return holder
    raise subprocess.CalledProcessError(r.returncode, r.args, r.stdout, r.stderr)


_claim_logged: set[tuple[str, str]] = set()


def claimed(db: str, tid: str) -> bool:
    """Claim the ticket; False, logged once per ticket and assignee, when another actor holds it."""
    try:
        holder = claim(db, tid)
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as error:
        # a failing bd write never stops the loop: the job ends as a retry without an attempt
        log(f"{tid}: claim failed, retrying later: {one_line(error, 200)}")
        return False
    if holder is None:
        return True
    if (tid, holder) not in _claim_logged:
        _claim_logged.add((tid, holder))
        log(f"{tid}: claimed by {holder}, skipped")
    return False


_held: set[tuple[str, str]] = set()


def _holds(db: str, tid: str) -> bool:
    """Whether this process claimed the ticket (a person's assignee never counts)."""
    return (db, tid) in _held


GATE_KEY = "test"
RELEASE_AFTER_KEY = "release_after_merge"
METADATA_FLAGS = (
    ("create", "--metadata"),
    ("update", "--set-metadata"),
    ("update", "--unset-metadata"),
)
_metadata_support: dict[str, bool] = {}


def missing_metadata_flags(create_help: str, update_help: str) -> list[str]:
    """The metadata flags that `bd create --help` / `bd update --help` do not list."""
    texts = {"create": create_help, "update": update_help}
    return [
        flag
        for cmd, flag in METADATA_FLAGS
        if not re.search(rf"(?<![\w-]){re.escape(flag)}(?![\w-])", texts[cmd])
    ]


def metadata_support(db: str) -> bool:
    """Whether bd lists the three metadata flags; probed once per database and process."""
    if db in _metadata_support:
        return _metadata_support[db]
    try:
        helps = [bd(db, cmd, "--help") for cmd in ("create", "update")]
        ok = not missing_metadata_flags(helps[0], helps[1])
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
        ok = False
    _metadata_support[db] = ok
    if not ok:
        log(f"{db}: bd has no issue metadata; gate commands stay TEST: lines")
    return ok


def unset_metadata(db, tid, key):
    bd(db, "update", tid, "--unset-metadata", key)


def read_back_metadata(db: str, tid: str, key: str, value: str) -> bool:
    """Whether the ticket's metadata `key` is the string `value`; False on any bd failure."""
    try:
        with _fresh_reads():
            meta = (issue(db, tid) or {}).get("metadata")
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
        return False
    stored = meta.get(key) if isinstance(meta, dict) else None
    if key == RELEASE_AFTER_KEY and value == "true" and stored is True:
        return True  # real bd stores a bare `true` as the JSON boolean (ADR-0103 Decision 6)
    return isinstance(stored, str) and stored == value


def write_gate_command(db: str, tid: str, cmd: str) -> str:
    """Store `cmd` as the ticket's `test` field (ADR-0082 Decision 3).

    Returns "field" when it reads back identically, "description" after the fallback that
    prepends `TEST: <cmd>` to the description, "" when both failed. Never raises.
    """
    written = False
    if not metadata_support(db):
        reason = "no metadata"
    else:
        try:
            set_metadata(db, tid, GATE_KEY, cmd)
            written = True
        except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
            reason = "write failed"
        else:
            if read_back_metadata(db, tid, GATE_KEY, cmd):
                return "field"
            reason = "value did not read back"
    try:
        if written:
            unset_metadata(db, tid, GATE_KEY)
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
        log(f"{tid}: could not unset the test field")
    try:
        desc = (issue(db, tid) or {}).get("description") or ""
        bd(db, "update", tid, "--description", f"TEST: {cmd}\n{desc}" if desc else f"TEST: {cmd}")
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
        log(f"{tid}: gate command not written ({reason})")
        return ""
    log(f"{tid}: gate command written as TEST: line ({reason})")
    return "description"


def set_status(db, tid, s):
    args = ["update", tid, "--status", s]
    release = s != "in_progress" and _holds(db, tid)
    if release:
        args += ["--assignee", ""]
    bd(db, *args)
    if release:
        _held.discard((db, tid))


def set_metadata(db: str, tid: str, key: str, value: str) -> None:
    """Set one metadata key of an issue; the value is one argument behind the fixed flag."""
    bd(db, "update", tid, "--set-metadata", f"{key}={value}")


def label_add(db, tid, lb):
    bd(db, "label", "add", tid, lb)


def comment_add(db: str, tid: str, text: str) -> None:
    bd(db, "comments", "add", tid, text)


def notes_append(db: str, tid: str, text: str) -> None:
    bd(db, "update", tid, "--append-notes", text)


def title_set(db: str, tid: str, title: str, note: str) -> None:
    bd(db, "update", tid, "--title", title, "--append-notes", note)


def label_rm(db, tid, lb, *, check: bool = False):
    bd(db, "label", "remove", tid, lb, check=check)


def set_priority(db: str, tid: str, prio: int) -> None:
    if type(prio) is not int or not 0 <= prio <= 4:
        raise ValueError(f"priority must be 0-4: {prio!r}")
    bd(db, "update", tid, "--priority", str(prio))


def set_parent(db: str, tid: str, parent: str) -> None:
    """Reparent a ticket (`bd update <tid> --parent <parent>`); the id stays."""
    for x in (tid, parent):
        if not isinstance(x, str) or not x or x.startswith("-") or not re.fullmatch(r"[\w.-]+", x):
            raise ValueError(f"not a ticket id: {x!r}")
    bd(db, "update", tid, "--parent", parent)


def bd_close(db, tid, reason):
    _held.discard((db, tid))  # a closed ticket is no longer claimed; no extra bd write
    if not reason.startswith(("Merged into ", "Change merged into ")):
        bd(db, "close", tid, "--reason", reason)
        return
    # The work is merged: a blocker added meanwhile must not leave the ticket open.
    r = _run(db, ["close", tid, "--reason", reason], check=False)
    if r.returncode == 0:
        return
    err = (r.stderr or "") + (r.stdout or "")
    if "blocked" not in err:
        bd(db, "close", tid, "--reason", reason)  # raises the usual error
        return
    log(f"{tid}: closing merged ticket despite open blockers: {one_line(err, 200)}")
    bd(db, "close", tid, "--reason", reason, "--force")


def dep_add(db, blocked, blocker, dep_type=None) -> bool:
    """Add the dependency; a typed one never raises and returns whether `bd` accepted it."""
    extra = ["--type", dep_type] if dep_type else []
    r = _run(db, ["dep", "add", blocked, blocker, *extra], check=dep_type is None)
    return r.returncode == 0


def set_role(db, tid, old, new):
    if old:
        label_rm(db, tid, f"role:{old}")
    label_add(db, tid, f"role:{new}")


def open_issues(db):
    d = bd(db, "list", "--limit", "0", js=True)
    if d is None:
        raise RuntimeError(f"bd list in {db} returned no output")
    if isinstance(d, dict):
        d = d.get("issues", [])
    return [i for i in d if i.get("status") != "closed"]


def all_issues(db: str) -> list[dict]:
    """Every issue of the repo, closed ones included (`open_issues` without the status filter)."""
    d = bd(db, "list", "--all", "--limit", "0", js=True)
    if d is None:
        raise RuntimeError(f"bd list --all in {db} returned no output")
    if isinstance(d, dict):
        d = d.get("issues", [])
    if not isinstance(d, list) or not all(isinstance(i, dict) for i in d):
        raise RuntimeError(f"bd list --all in {db} returned rows of an unexpected shape")
    return d


def find_backlog(db: str, title: str) -> list[dict]:
    """Open issues of db with exactly this title and the `backlog` label."""
    return [
        x
        for x in open_issues(db)
        if x.get("title") == title and "backlog" in (x.get("labels") or [])
    ]


FLAKY_DESC = (
    "orch rewrites the notes as a per-test summary on every gate that failed and passed on its "
    "rerun (gate_rerun): how often each test flaked, first and last date and ticket, and the "
    "newest output tail. Fix or stabilise the tests named in the notes; close this ticket when "
    "they are fixed. Comment on this ticket instead of editing the notes: orch overwrites them."
)

FLAKY_HEADER = "orch flaky summary (rewritten on every flake)"
FLAKY_MAX_TESTS = 50
FLAKY_NAME_MAX = 120
FLAKY_TAIL_BYTES = 2000
_DATE = r"\d{4}-\d{2}-\d{2}"
_FLAKY_SUMMARY = re.compile(
    rf"^- (?P<test>.+): (?P<n>\d+)x, first (?P<d1>{_DATE}) (?P<t1>\S+), "
    rf"last (?P<d2>{_DATE}) (?P<t2>\S+)$"
)
_FLAKY_LEGACY = re.compile(rf"^(?P<d>{_DATE}) (?P<t>\S+) (?P<cmd>.*)$")
_FLAKY_FENCE = re.compile(r"^(`{3,})")
_FLAKY_FIXED = (FLAKY_HEADER, "Newest output (", "… and ")


def _flaky_parse(notes: str) -> dict[str, list]:
    """Read summary lines and legacy raw entries; everything else is dropped.

    Returns test -> [count, first date, first ticket, last date, last ticket]. Parsed values are
    only written back into the notes, never used as commands, paths or arguments.
    """
    stats: dict[str, list] = {}

    def add(test: str, n: int, d1: str, t1: str, d2: str, t2: str) -> None:
        cur = stats.get(test)
        if cur is None:
            stats[test] = [n, d1, t1, d2, t2]
            return
        cur[0] += n
        if d1 < cur[1]:
            cur[1], cur[2] = d1, t1
        if d2 >= cur[3]:
            cur[3], cur[4] = d2, t2

    fence = ""
    pending = ""  # a line that may be the test ids of the next legacy entry
    for line in notes.splitlines():
        if fence:
            if line.strip() == fence:
                fence = ""
            continue
        m = _FLAKY_FENCE.match(line)
        if m:
            fence = m.group(1)
            pending = ""
            continue
        m = _FLAKY_SUMMARY.match(line)
        if m:
            add(m["test"], int(m["n"]), m["d1"], m["t1"], m["d2"], m["t2"])
            pending = ""
            continue
        m = _FLAKY_LEGACY.match(line)
        if m:
            names = [x.strip()[:FLAKY_NAME_MAX] for x in pending.split(",") if x.strip()]
            for name in names or [m["cmd"][:FLAKY_NAME_MAX]]:
                add(name, 1, m["d"], m["t"], m["d"], m["t"])
            pending = ""
            continue
        pending = "" if line.startswith(_FLAKY_FIXED) else line
    return stats


_FLAKY_LINEBREAK = re.compile(r"[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]+")


def _flaky_name(name: str) -> str:
    """A test id on one line: line breaks become a space, so it cannot forge a summary line."""
    return _FLAKY_LINEBREAK.sub(" ", name)[:FLAKY_NAME_MAX]


def _flaky_render(stats: dict[str, list], today: str, tid: str, tail: str) -> str:
    items = sorted(stats.items())  # test ascending, then newest last date first (stable)
    items.sort(key=lambda kv: kv[1][3], reverse=True)
    lines = [FLAKY_HEADER]
    for test, (n, d1, t1, d2, t2) in items[:FLAKY_MAX_TESTS]:
        lines.append(f"- {test}: {n}x, first {d1} {t1}, last {d2} {t2}")
    if len(items) > FLAKY_MAX_TESTS:
        lines.append(f"… and {len(items) - FLAKY_MAX_TESTS} more tests")
    cut = tail.encode("utf-8")[-FLAKY_TAIL_BYTES:].decode("utf-8", "ignore")
    fence = "`" * max(3, max((len(r) for r in re.findall(r"`+", cut)), default=0) + 1)
    lines.append(f"Newest output ({today} {tid}):")
    lines.append(f"{fence}\n{cut}\n{fence}")
    return "\n".join(lines)


def flaky_note(db: str, tid: str, cmd: str, tail: str, tests: Sequence[str] = ()) -> str:
    """Create or reuse `Flaky tests in the <db> gate` (P3, bug, backlog); rewrite its notes.

    The notes are a bounded per-test summary (design Decision 8): old summary lines and legacy
    raw entries are parsed, the new flake is added, and the result replaces the notes through
    `bd update --notes`, as one argument.
    """
    title = f"Flaky tests in the {db} gate"

    def earlier() -> str | None:  # a ticket filed before it carried an orch-key
        ids = sorted(x["id"] for x in find_backlog(db, title))
        return ids[0] if ids else None

    nid = ensure_ticket(
        db,
        f"flaky:{db}",
        title,
        FLAKY_DESC,
        ["backlog"],
        3,
        None,
        "bug",
        closed_ok=False,
        legacy=earlier,
    )
    stats = _flaky_parse(str(issue(db, nid).get("notes") or ""))
    today = date.today().isoformat()
    names = [_flaky_name(t) for t in tests if t] or [_flaky_name(cmd)]
    for name in dict.fromkeys(names):
        cur = stats.get(name)
        if cur is None:
            stats[name] = [1, today, tid, today, tid]
        else:
            cur[0] += 1
            cur[3], cur[4] = today, tid
    bd(db, "update", nid, "--notes", _flaky_render(stats, today, tid, tail))
    return nid


def open_descendants(tid: str, issues: Iterable[dict]) -> list[str]:
    """Sorted ids of issues below `tid` (id prefix `tid + "."`) that are not closed (ADR-0012)."""
    return sorted(
        i["id"]
        for i in issues
        if str(i.get("id", "")).startswith(tid + ".") and i.get("status") != "closed"
    )


def is_epic(i: dict) -> bool:
    return (i.get("issue_type") or i.get("type")) == "epic"


UNMERGED_LABELS = ("awaiting-review", "ready-to-merge")


def closed_with_labels(db: str, lbls=UNMERGED_LABELS) -> list[dict]:
    d = bd(db, "list", "--all", "--label-any", ",".join(lbls), "--limit", "0", js=True) or []
    if isinstance(d, dict):
        d = d.get("issues", [])
    return [i for i in d if i.get("status") == "closed"]


def ready(db):
    d = bd(db, "ready", "--limit", "0", js=True) or []  # bd ready defaults to 100 rows
    return d.get("issues", []) if isinstance(d, dict) else d


def related(a: str, b: str) -> bool:
    """Whether the ids are equal or one is a dotted ancestor of the other (ADR-0012)."""
    return a == b or a.startswith(b + ".") or b.startswith(a + ".")


def change_members(db: str, change: str) -> list[dict]:
    """Rows of the open issues that carry the label `change:<change>`, in `bd list` order."""
    return [x for x in open_issues(db) if has_label(db, x, f"change:{change}")]


def blocks_ids(i: dict) -> list[str]:
    """Ids of the `blocks` dependencies of issue `i`."""
    deps = i.get("dependencies")
    if not isinstance(deps, list):
        return []
    return [
        d["id"]
        for d in deps
        if isinstance(d, dict)
        and d.get("dependency_type") == "blocks"
        and isinstance(d.get("id"), str)
        and d["id"]
    ]


def open_blockers(db: str, i: dict) -> list[str]:
    """Sorted ids of the `blocks` dependencies of `i` that are not closed."""
    out = []
    for d in i.get("dependencies") or []:
        if not (isinstance(d, dict) and d.get("dependency_type") == "blocks"):
            continue
        bid = d.get("id")
        if not isinstance(bid, str) or not bid:
            continue
        status = d.get("status") or issue(db, bid).get("status")
        if status != "closed":
            out.append(bid)
    return sorted(out)


class BlocksGraphIncomplete(Exception):
    """No chain was found, but a ticket on the way could not be read, so none can be ruled out."""

    def __init__(self, src: str, dst: str, unread: list[str]):
        super().__init__(
            f"cannot read {', '.join(unread)} while looking for a chain {src} -> {dst}"
        )
        self.unread = unread


def blocks_chain(db: str, src: str, dst: str) -> list[str]:
    """Shortest chain [src, ..., dst], each waiting for the next; [] if none (BFS, visited set).

    Fails closed: when no chain is found and a ticket reached on the way could not be read,
    raises BlocksGraphIncomplete instead of reporting that there is no chain.
    """
    if src == dst:
        return [src]
    prev: dict[str, list[str]] = {src: [src]}
    queue = [src]
    unread: list[str] = []
    for x in queue:
        try:
            deps = blocks_ids(issue(db, x))
        except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
            unread.append(x)
            continue
        for d in deps:
            if d not in prev:
                prev[d] = [*prev[x], d]
                if d == dst:
                    return prev[d]
                queue.append(d)
    if unread:
        raise BlocksGraphIncomplete(src, dst, unread)
    return []


def depends_transitively(db: str, tid: str, other: str, limit: int = 200) -> bool:
    """Whether `tid` depends on `other` through `blocks`; True too once `limit` ids were seen."""
    seen = {tid}
    queue = [tid]
    while queue:
        x = queue.pop(0)
        try:
            deps = blocks_ids(issue(db, x))
        except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
            deps = []
        for d in deps:
            if d == other:
                return True
            if d not in seen:
                seen.add(d)
                queue.append(d)
                if len(seen) >= limit:
                    return True
    return False


def has_label(db, x, lb):
    """Whether row `x` carries label `lb`; a list row (it has `status`) without labels has none."""
    if "status" in x:
        return lb in labels(x)
    return lb in (x.get("labels") or labels(issue(db, x["id"])))


register_feature(
    Feature(
        "bd-maintenance",
        since="0.51.0",
        keys=("repos.*.bd_gc.every_h",),
        docs="docs/guide/how/bd-maintenance.md, docs/reference/configuration.md",
        summary="scheduled bd gc keeps a repo's Beads store small",
        applies=lambda c: False,
    ),
    module=__name__,
)
