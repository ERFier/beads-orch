"""The base gate: a full gate on the base tip after `base_gate_every` standalone merges.

With `standalone_test_command` set, a ticket merge into the base runs a cheaper gate (ADR-0175).
Each such merge is counted per repo in the state section `base_gate`; a full gate on the base tip
resets the count. When the count reaches `base_gate_every`, `run_due` runs `test_command` with
scope `full` in a detached worktree of the base tip, journals it with stage `base` and ticket
`base:<db>`, and files one P1 bug with the label `base-gate` when it fails (ADR-0175
Decisions 3 and 4). It moves no branch and holds no merge; every error is logged and swallowed.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Collection
from pathlib import Path

from ..adapters import gate as gate_adapter
from ..adapters.beads.bd import ensure_ticket, has_label, open_issues
from ..adapters.git import vcs
from ..platform import hooks, journal
from ..platform.config import C, base_of
from ..platform.statelock import rewrite_state
from ..platform.util import git, log, utc_z
from ..services.gate import _ID_OK, gate_test_ids
from ..store.state import load_state
from . import gate as gates

#: How many ticket ids of the counted merges the section keeps (the oldest are dropped).
SINCE_MAX = 50
#: The default of `base_gate_every`.
DEFAULT_EVERY = 10
#: The label of the bug a failed base gate files.
BUG_LABEL = "base-gate"


def _standalone(db: str) -> bool:
    cmd = C.repos.get(db, {}).get("standalone_test_command")
    return isinstance(cmd, str) and bool(cmd.strip())


def _every(db: str) -> int:
    v = C.repos.get(db, {}).get("base_gate_every", DEFAULT_EVERY)
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 1 else DEFAULT_EVERY


def _strs(v: object) -> list[str]:
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def _entry(state: dict, db: str) -> dict:
    sec = state.get("base_gate")
    if not isinstance(sec, dict):
        sec = state["base_gate"] = {}
    e = sec.get(db)
    if not isinstance(e, dict):
        e = sec[db] = {}
    n = e.get("count")
    e["count"] = n if isinstance(n, int) and not isinstance(n, bool) and n >= 0 else 0
    since, commits = _strs(e.get("since")), _strs(e.get("commits"))
    if len(commits) != len(since):  # malformed: the commits are lost, the ids stay
        commits = [""] * len(since)
    e["since"], e["commits"] = since, commits
    e["count"] = max(e["count"], len(since))
    return e


def _read(state: dict, db: str) -> dict:
    """The entry of `db` without creating it; a missing or malformed section reads as empty."""
    sec = state.get("base_gate")
    e = sec.get(db) if isinstance(sec, dict) else None
    if isinstance(e, dict):
        return _entry({"base_gate": {db: dict(e)}}, db)
    return {"count": 0, "since": [], "commits": []}


def _read_last(state: dict, db: str) -> dict:
    sec = state.get("base_gate")
    e = sec.get(db) if isinstance(sec, dict) else None
    last = e.get("last") if isinstance(e, dict) else None
    return last if isinstance(last, dict) else {}


def count(state: dict, db: str, tid: str, commit: str | None = None) -> None:
    """Count one standalone merge of ticket `tid` that left the base at `commit`.

    Nothing is counted without `standalone_test_command`."""
    if not _standalone(db):
        return
    e = _entry(state, db)
    e["count"] += 1
    e["since"] = [*e["since"], tid][-SINCE_MAX:]
    e["commits"] = [*e["commits"], commit or ""][-SINCE_MAX:]


def reset_covered(
    state: dict,
    db: str,
    gated: str,
    included: Callable[[str], bool],
    *,
    passed: bool = True,
    pending: dict | None = None,
) -> None:
    """A full gate ran on the tip `gated`: drop the newest counted merge whose commit satisfies
    `included` and every older one (also those beyond the cap); later merges stay. With none
    included the count is kept. `last` is set to `gated`; a failure to be filed is `pending`."""
    if not _standalone(db):
        return
    e = _entry(state, db)
    idx = [i for i, c in enumerate(e["commits"]) if c and included(c)]
    if idx:
        i = idx[-1]
        e["count"] = len(e["since"]) - i - 1
        e["since"], e["commits"] = e["since"][i + 1 :], e["commits"][i + 1 :]
    e["last"] = {"commit": gated, "passed": passed, "at": utc_z()}
    if pending is not None:
        e["pending"] = pending


def drop_unreachable(state: dict, db: str, reachable: Callable[[str], bool]) -> list[str]:
    """Drop every counted merge whose commit is unknown ("") or not `reachable`; return the
    dropped ticket ids. The count becomes the number of merges left. Nothing without
    `standalone_test_command`."""
    if not _standalone(db):
        return []
    e = _entry(state, db)
    keep: list[tuple[str, str]] = []
    dropped: list[str] = []
    for tid, c in zip(e["since"], e["commits"], strict=True):
        if c and reachable(c):
            keep.append((tid, c))
        else:
            dropped.append(tid)
    e["since"], e["commits"] = [t for t, _ in keep], [c for _, c in keep]
    e["count"] = len(keep)
    return dropped


def reset(state: dict, db: str, commit: str) -> None:
    """Drop every counted merge and note `commit` as the last full gate."""
    if not _standalone(db):
        return
    e = _entry(state, db)
    e["count"], e["since"], e["commits"] = 0, [], []
    e["last"] = {"commit": commit, "passed": True, "at": utc_z()}


def _atomic(fn: Callable[[dict], object]) -> None:
    """Apply `fn(state_doc)` to the state file under its lock.

    The merge jobs and the base gate each hold their own copy of the state; a whole-copy save
    would overwrite the section of another writer. This touches only the file."""

    def update(disk: dict) -> dict:
        fn(disk)
        return disk

    rewrite_state(update, "state")


def count_saved(db: str, tid: str, commit: str | None = None) -> None:
    """`count` on the stored state, atomically."""
    _atomic(lambda doc: count(doc, db, tid, commit))


def reset_covered_saved(
    db: str, gated: str, *, passed: bool = True, pending: dict | None = None
) -> None:
    """`reset_covered` on the stored state, atomically; the ancestry is asked outside the lock."""
    v = vcs(db)
    asked: dict[str, bool] = {}
    for c in _read(load_state(), db)["commits"]:
        if c:
            asked[c] = v.is_ancestor(c, gated)
    _atomic(
        lambda doc: reset_covered(
            doc, db, gated, lambda c: asked.get(c, False), passed=passed, pending=pending
        )
    )


def counted_commits(db: str) -> frozenset[str]:
    """The commits of the merges counted for `db` now (the empty ones left out)."""
    return frozenset(c for c in _read(load_state(), db)["commits"] if c)


def drop_unreachable_saved(db: str, base: str, counted: Collection[str]) -> int:
    """`drop_unreachable` on the stored state, atomically: a counted merge whose commit is no
    longer on `refs/heads/<base>` (or has none) is dropped. Only the commits in `counted` (the
    snapshot taken when the base gate started) are asked, outside the lock; a merge counted
    meanwhile is not asked and stays. Returns the number dropped."""
    v = vcs(db)
    asked: dict[str, bool] = {}
    for c in _read(load_state(), db)["commits"]:
        if c and c in counted and c not in asked:
            asked[c] = v.is_ancestor(c, f"refs/heads/{base}")
    dropped: list[str] = []

    def apply(doc: dict) -> None:
        dropped[:] = drop_unreachable(doc, db, lambda c: asked.get(c, True))

    _atomic(apply)
    if dropped:
        log(f"base:{db}: dropped {len(dropped)} counted merges no longer on {base}")
    return len(dropped)


def _pending(state: dict, db: str) -> dict | None:
    sec = state.get("base_gate")
    e = sec.get(db) if isinstance(sec, dict) else None
    p = e.get("pending") if isinstance(e, dict) else None
    ok = isinstance(p, dict) and isinstance(p.get("commit"), str) and isinstance(p.get("out"), str)
    return p if ok else None


def _clear_pending(db: str) -> None:
    def apply(doc: dict) -> None:
        _entry(doc, db).pop("pending", None)

    _atomic(apply)


def due(state: dict, db: str, every: int) -> bool:
    """True when at least `every` standalone merges are counted for `db`."""
    return _read(state, db)["count"] >= every


def _safe_ids(since: list[str]) -> list[str]:
    """The newest `SINCE_MAX` counted ticket ids that are safe to show (REQ-95 (k))."""
    ok = [x for x in since if isinstance(x, str) and _ID_OK.fullmatch(x) and not x.startswith("-")]
    return ok[-SINCE_MAX:]


def bug_text(base: str, commit: str, out: str, since: list[str]) -> tuple[str, str]:
    """The title and description of the bug of a failed base gate (REQ-6, REQ-95 (k)).

    The failing test ids and the counted ticket ids appear only inside one escaped JSON block,
    so no line of the description can start a `TEST:` line.
    """
    title = f"Full gate fails on {base} at {commit[:12]}"
    data = {"commit": commit, "failing_tests": gate_test_ids(out), "tickets": _safe_ids(since)}
    block = json.dumps(data, ensure_ascii=True, sort_keys=True, indent=2)
    lines = [
        f"The full gate (`test_command`) failed on the tip of `{base}`.",
        "",
        "Failing tests, commit and the standalone merges since the last full gate (display only):",
        "```json",
        block,
        "```",
    ]
    return title, "\n".join(lines)


def file_bug(db: str, base: str, commit: str, out: str, since: list[str]) -> str | None:
    """File the P1 bug of a failed base gate unless an open `base-gate` issue exists."""
    for x in open_issues(db):
        if has_label(db, x, BUG_LABEL):
            log(f"base gate failed again; open bug {x.get('id')}")
            return None
    title, desc = bug_text(base, commit, out, since)
    key = f"base-gate:{db}:{commit}"  # a retry after a crash finds the bug again
    new = ensure_ticket(db, key, title, desc, [BUG_LABEL], 1, itype="bug")
    log(f"base gate failed on {base} at {commit[:12]}: bug {new}")
    return str(new)


_OBJECT_ID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


def _head(path: Path) -> str:
    return git("rev-parse", "HEAD", cwd=str(path)).stdout.strip()


def _gate(db: str, path: Path, since: str | None) -> tuple[bool, str, str, str]:
    """Run `test_command` with scope `full` in `path`: (ok, why, kind, output tail)."""
    ticket = f"base:{db}"
    cmd = gates.test_cmd({}, db, merge=True)
    if not cmd:
        return True, "", "code", ""
    files = gate_adapter.gate_files(
        str(path), "full", changed=True, changed_base=since, report=True
    )
    gates_info: dict[str, str] = {}

    def report(run: gate_adapter.GateRun) -> None:
        tests = None
        if not run.rerun:
            try:
                tests, problem = journal.junit_summary(Path(files.report))
            except Exception:  # noqa: BLE001 - a report must not change the gate result
                tests, problem = None, "failed"
            if problem:
                log(f"{ticket}: gate report: {problem}")
        gates.journal_run(run, db=db, ticket=ticket, stage="base", scope="full", tests=tests)

    try:
        ok, why, kind, flaky = gate_adapter.execute(
            db,
            cmd,
            str(path),
            report,
            files=files,
            stage="base",
            ticket=ticket,
            backend_stage="base",
            changed=gate_adapter.changed_paths(str(path), since),
            info=gates_info,
        )
    finally:
        gate_adapter.remove_gate_files(files)
    if flaky is not None:
        gates.record_flaky(db, {"id": ticket}, cmd, *flaky)
    return ok, why, kind, gates_info.get("output", "")


def _file_pending(db: str, p: dict) -> None:
    """File the bug of a stored failure; the record goes only after the tracker took it."""
    since = [x for x in p.get("since", []) if isinstance(x, str)]
    file_bug(db, str(p.get("base") or base_of(db)), p["commit"], p["out"], since)
    _clear_pending(db)


def _run_one(state: dict, db: str) -> None:
    base = base_of(db)
    e = _read(state, db)
    since_ids = list(e["since"])
    last = _read_last(state, db)
    since = last.get("commit")  # the baseline stays whatever the last gate's outcome was
    if isinstance(since, str) and since and not _OBJECT_ID.fullmatch(since):
        log(f"base gate {db}: stored baseline commit is not an object id, running a full gate")
    since = since if isinstance(since, str) and _OBJECT_ID.fullmatch(since) else None
    if not gates.test_cmd({}, db, merge=True):
        log(f"base gate {db}: no test_command, skipped")
        return
    try:
        counted: frozenset[str] | None = counted_commits(db)
    except Exception as ex:  # noqa: BLE001 - the leftover merges never stop the loop
        counted = None
        log(f"base:{db}: unreachable merges not dropped: {type(ex).__name__}: {ex}")
    with vcs(db).detached(base) as path:
        commit = _head(path)
        log(f"base:{db}: base gate started on {base} at {commit[:12]}")
        ok, why, kind, out = _gate(db, path, since)
    bug = not ok and kind != "env"
    # `why` holds the finding of the first run, `out` the tail of the last (rerun) run
    text = f"{why}\n{out}"[-6000:]
    pending = {"commit": commit, "base": base, "out": text, "since": since_ids} if bug else None
    reset_covered_saved(db, commit, passed=ok, pending=pending)
    if counted is not None:
        try:
            drop_unreachable_saved(db, base, counted)
        except Exception as ex:  # noqa: BLE001 - the leftover merges never stop the loop
            log(f"base:{db}: unreachable merges not dropped: {type(ex).__name__}: {ex}")
    if ok:
        return
    if not bug:
        log(f"base:{db}: base gate failed (env), no bug filed: {why[:300]}")
        return
    _file_pending(db, pending or {})


def due_dbs() -> list[str]:
    """The repos whose count is due or whose bug is still to be filed; unreadable gives none."""
    try:
        state = load_state()
        return [
            d
            for d in C.repos
            if _standalone(d) and (due(state, d, _every(d)) or _pending(state, d) is not None)
        ]
    except Exception as ex:  # noqa: BLE001 - never stops the loop
        log(f"base gate: {type(ex).__name__}: {ex}")
        return []


def run_due(s: dict | None = None) -> None:
    """Run the base gate of every repo whose count is due; never raises (REQ-750).

    A bug that could not be filed earlier is retried first. Works on a fresh copy of the state:
    the merge jobs count in their own copies."""
    try:
        dbs = [d for d in C.repos if _standalone(d)]
    except Exception as ex:  # noqa: BLE001 - never stops the loop
        log(f"base gate: {type(ex).__name__}: {ex}")
        return
    for db in dbs:
        try:
            state = load_state()
            p = _pending(state, db)
            if p is not None:
                _file_pending(db, p)
            if not due(load_state(), db, _every(db)):
                continue
            _run_one(load_state(), db)
        except Exception as ex:  # noqa: BLE001 - a base gate error never stops the loop
            log(f"base:{db}: base gate error: {type(ex).__name__}: {ex}")


hooks.register_feature(
    hooks.Feature(
        "gate-selection",
        since="0.66.0",
        keys=("repos.*.standalone_test_command",),
        default_on=False,
        docs="docs/guide/how/gate-selection.md",
        summary="a cheaper gate for standalone merges and a full base gate after every N of them",
        tunes=("repos.*.standalone_test_command", "repos.*.base_gate_every"),
    ),
    module=__name__,
)
