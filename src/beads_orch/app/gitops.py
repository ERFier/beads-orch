"""Git: one worktree per ticket, the read-only snapshot, commits, gate and merge."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from dataclasses import replace
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from typing import Any, NamedTuple, TypeGuard

from ..adapters import gate as gate_adapter
from ..adapters.beads.bd import (
    all_issues,
    bd_close,
    bd_create,
    change_members,
    dep_add,
    depends_transitively,
    ensure_ticket,
    issue,
    label_add,
    label_rm,
    label_value,
    labels,
    notes_append,
    open_descendants,
    open_issues,
    ready,
    related,
    role_of,
    set_role,
    set_status,
)
from ..adapters.gatebackends import _ID_OK
from ..adapters.git import vcs
from ..adapters.git.ops import (
    REPLANNED_REFS,
    KeepError,
    _base_merge_on,
    _base_moved_since,
    _change_worktree,
    _common_git_dir,
    _head,
    _tree_file,
    merge_base_into,
    prune_replanned,
    ref_dir,
    reference_dbs,
    refresh_snapshot,
    remove_worktree,
    replanned_refs,
    throwaway_clone,
    update_checkout,
    wt_path,
)
from ..adapters.notify import event as notify_event
from ..adapters.notify import safe, ticket_text
from ..core import approval as core_approval
from ..core import dispatch
from ..core.text import OID_RE, change_value_ok, one_line
from ..core.units import MiniChangeRecord, ResolutionRecord, TicketRecord, UnitKind, UnitRef
from ..platform import confkeys, journal
from ..platform.config import (
    APPROVAL_DEFAULTS,
    C,
    Config,
    all_dbs,
    base_of,
    integration_branches,
    integration_conflict_role,
    key,
    repo_path,
    root_of,
)
from ..platform.hooks import Feature, emit, register_feature
from ..platform.util import bug_batch_of, git, log, replan_of, utc_z
from ..ports.units import ChangeUnit
from ..services import gate as gate_policy
from ..services.admission import change_merge_priority  # noqa: F401 - re-export (tests, ADR-0117)
from ..store import decisions
from ..store.changes import changes as change_repo
from ..store.merges import steps as merge_steps
from ..store.questions import questions as question_repo
from ..store.runs import runs as run_repo
from ..store.state import IdNumber, load_state, save_state
from ..store.tickets import tickets as ticket_repo
from . import approval, changeflow, pool, ticketflow
from . import decisions as app_decisions
from . import dispatch as app_dispatch
from . import gate as gates
from .admission import count as slot_count
from .admission import limit as slot_limit


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].rstrip("-")


def branch_prefix(i: dict) -> str:
    return label_value(i, "branch:") or C.general.get("branch_prefixes", {}).get(
        i.get("issue_type") or i.get("type") or "task", "feature"
    )


def branch_name(i):
    return f"{branch_prefix(i)}/{i['id']}-{slug(i.get('title', ''))}"


def worktree(db: str, i: dict, st: dict, base: str | None = None) -> tuple[Path, str]:
    tid = i["id"]
    st["branch"] = st.get("branch") or branch_name(i)
    path, branch = wt_path(db, tid), st["branch"]
    if not path.exists():
        vcs(db).worktree(path, branch, base or base_of(db))
    return path, branch


def paths_text(paths: list[str]) -> str:
    """Render conflict paths for a message: at most 20, then `(+N more)`.

    Paths are untrusted (raw names from a tree an agent wrote): each goes through `one_line`."""
    if not paths:
        return "(no paths reported)"
    text = ", ".join(one_line(p, 200) for p in paths[:20])
    if len(paths) > 20:
        text += f" (+{len(paths) - 20} more)"
    return text


def prune_closed_replanned(db: str) -> list[str]:
    """Delete the kept tips of every replanned ticket whose tree (itself and its sub-tickets)
    is closed, merged or not; returns the deleted refs. A tree with open work, a ticket that is
    not found and a repo whose tickets cannot be read keep their refs. Only refs/orch/replanned."""
    rd = ref_dir(db)
    r = git("for-each-ref", "--format=%(refname)", f"{REPLANNED_REFS}/", cwd=rd, check=False)
    roots = set()
    for line in r.stdout.splitlines():
        parts = line.strip().split("/")
        if len(parts) == 5:  # refs/orch/replanned/<tid>/<n>
            roots.add(parts[3])
    if not roots:
        return []
    try:
        rows = all_issues(db)
    except Exception:  # noqa: BLE001 - unreadable status keeps the refs
        return []
    gone: list[str] = []
    for root in sorted(roots):
        tree = [x for x in rows if x.get("id") == root or str(x.get("id")).startswith(root + ".")]
        if any(x.get("id") == root for x in tree) and all(
            x.get("status") == "closed" for x in tree
        ):
            try:
                gone += [name for name, _ in replanned_refs(db, root)]
            except KeepError:
                continue
            prune_replanned(db, root)
    return gone


@contextmanager
def snapshot_lease(dbs) -> Iterator[Path]:
    """Lease a snapshot slot, reset `dbs` in it and yield its root for the run's duration."""
    with pool.lease_snapshot_slot(_max_slots()) as k:
        root = pool.slot_root(C.snap, k)
        refresh_snapshot(dbs, root)
        yield root


def _max_slots() -> int:
    from ..platform import schedule  # lazy: agentcli must not import it (REQ-255)

    return schedule.current().max_parallel


@contextmanager
def reference_lease(rc, db) -> Iterator[tuple[Path, list[Path]]]:
    """The snapshot root and reference dirs of a run; no slot is leased without references."""
    dbs = reference_dbs(rc, db)
    if not dbs:
        yield C.snap, []
        return
    with snapshot_lease(dbs) as root:
        yield root, [root / d for d in dbs]


def commit_body(tid, res, tool, decision=None):
    parts = [res.get("summary") or ""]
    if res.get("origin"):
        parts.append(f"Origin: {res['origin']}")
    if decision:
        parts.append(f"Decision: {decision['text']}")
    parts.append(f"Ticket: {tid}")
    trailer = C.tools.get(tool, {}).get("coauthor")
    if trailer:
        parts.append(f"Co-Authored-By: {trailer}")
    return "\n\n".join(p for p in parts if p)


# ------------------------------------------------------------------ gate and merge


SCOPES = journal.SCOPES


class FixCandidate(NamedTuple):
    """An open ticket's own test command and description, used only for comparison."""

    id: str
    test: str
    description: str


def path_tokens(text: str) -> list[str]:
    """At most 100 distinct path tokens, for whole-token comparison only."""
    tokens: dict[str, None] = {}
    for token in re.split(r"[\s,;()`'\"]+", text):
        token = token.split("::", 1)[0].rstrip(".:").removeprefix("./")
        if token:
            tokens[token] = None
            if len(tokens) == 100:
                break
    return list(tokens)


def files_paths(description: str) -> list[str]:
    """Tokens from the first Files: line and its immediately following list."""
    lines = iter(description.splitlines())
    for line in lines:
        if line.strip().upper().startswith("FILES:"):
            text = [line.split(":", 1)[1]]
            for following in lines:
                if not following.strip().startswith(("- ", "* ")):
                    break
                text.append(following)
            return path_tokens("\n".join(text))
    return []


def id_order(tid: str) -> tuple:
    """Order dotted or hyphenated ticket ids with numeric parts sorted numerically."""
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in re.split(r"[.-]", tid))


def shared_failure_fix(
    failing: Sequence[str],
    changed: Collection[str],
    candidates: Sequence[FixCandidate],
    ready_order: Sequence[str],
) -> str | None:
    """Choose a ticket naming all failing files; ticket text is never used for I/O."""
    files = list(dict.fromkeys(tid.split("::", 1)[0] for tid in failing))
    if not files or any(file in changed for file in files):
        return None
    matches = [
        c.id
        for c in candidates
        if set(files) <= set(path_tokens(c.test)) | set(files_paths(c.description))
    ]
    return min(
        matches,
        key=lambda tid: (0, ready_order.index(tid)) if tid in ready_order else (1, id_order(tid)),
        default=None,
    )


def run_fix(db: str, path: str | Path, ticket: str) -> str | None:
    """Run the repo's fix_command in a ticket worktree; return the failure cause, if any."""
    command = C.repos.get(db, {}).get("fix_command")
    if not isinstance(command, str) or not command:
        return None
    rc, _out, setup_failed, _check_failed = gate_adapter.stage_run(
        db,
        str(path),
        C.repos[db].get("gate_setup", ""),
        command,
        C.general.get("timeout_s", confkeys.default("general.timeout_s")),
        ticket=ticket,
    )
    if setup_failed:
        return "gate_setup failed"
    if rc is None:
        return "timed out"
    return None if rc == 0 else f"exit {rc}"


CANDIDATES_LINE_RE = re.compile(r"^Candidates:[ \t]*(?P<ids>[^\n]+)$", re.MULTILINE)
CANDIDATES_MAX = 50


def parse_candidates_line(text: str) -> tuple[list[str], list[str]]:
    """Return `(ids, dropped)` from the first `Candidates:` line of a hand-written proposal.

    Only that line is read, never free text. An id is kept when it fullmatches `_ID_OK`, does
    not start with `-`, is not a duplicate and fits into `CANDIDATES_MAX`.
    """
    m = CANDIDATES_LINE_RE.search(text)
    if m is None:
        return [], []
    ids: list[str] = []
    dropped: list[str] = []
    for part in re.split(r"[,\s]+", m.group("ids")):
        if not part or part in ids:
            continue
        if _ID_OK.fullmatch(part) and not part.startswith("-") and len(ids) < CANDIDATES_MAX:
            ids.append(part)
        else:
            dropped.append(part[:80])
    return ids, dropped


def _hand_written(db: str, e: dict, rec: ChangeUnit) -> list[str]:
    """Ids of the `Candidates:` line of the proposal at the record's base commit."""
    commit, key = getattr(rec, "commit", None), e["change"]
    if not (isinstance(commit, str) and OID_RE.fullmatch(commit) and isinstance(key, str)):
        return []
    folder = key.split(":", 1)[-1]
    if folder.startswith(("/", "-")) or ".." in folder.split("/"):
        return []
    names = ("spec.md",) if getattr(rec, "format", None) == "speckit" else ("proposal.md",)
    for name in names:
        try:
            r = git("show", f"{commit}:{folder}/{name}", cwd=repo_path(db), check=False)
        except OSError:
            continue
        if r.returncode == 0:
            ids, dropped = parse_candidates_line(r.stdout or "")
            if dropped:
                shown = one_line(core_approval.clean(", ".join(dropped)), 200)
                log(f"pipeline {db}: close-candidates: dropped from the Candidates line: {shown}")
            return ids
    return []


COVERAGE_LINE_RE = re.compile(
    r"^(?P<pre>[ \t>*+-]*)Coverage:[ \t]*(?P<id>\S+)[ \t]+(?P<kind>[A-Za-z]+)"
    r"[ \t]*[:\-–]?[ \t]*(?P<rest>[^\n]*)$",
    re.MULTILINE | re.IGNORECASE,
)
_DEFERRAL_RE = re.compile(
    r"non-?goals?|out of scope|defer(?:red|ral|rals|s)?|later|remaining|not covered|follow-?up",
    re.IGNORECASE,
)


def _names_id(line: str, tid: str) -> bool:
    """Whether `line` names the id `tid` as a whole id, not as the prefix of a longer one."""
    pat = rf"(?<![\w/:\[\]-])(?<!\w\.){re.escape(tid)}(?![\w/\[\]-]|[.:]\w)"
    return re.search(pat, line) is not None


_FENCE_RE = re.compile(r"^(?:[ \t>*+-]|\d{1,9}[.)](?=[ \t]))*(?P<fence>`{3,}|~{3,})")


def _outside_fences(text: str) -> str:
    """`text` with every line of a fenced code block emptied, so an example in a fence is never
    a declaration. Line count and positions are kept. An unclosed fence hides the rest of the
    text, which fails closed (the declarations are then missing)."""
    out: list[str] = []
    opened: str | None = None
    for line in text.split("\n"):
        m = _FENCE_RE.match(line)
        if opened is None:
            if m:
                opened = m.group("fence")
                out.append("")
            else:
                out.append(line)
            continue
        out.append("")
        # a closing fence: the same character, at least as long, nothing else on the line
        if (
            m
            and m.group("fence")[0] == opened[0]
            and len(m.group("fence")) >= len(opened)
            and not line[m.end() :].strip()
        ):
            opened = None
    return "\n".join(out)


def _coverage_lines(text: str) -> dict[str, list[tuple[str, str, bool]]]:
    """Every `Coverage:` line per id, in order: `(kind, rest, column0)`, `kind` lower-cased.
    Indented, list-item or quoted lines count too (so they cannot hide a conflict). Lines in
    fenced code blocks are not declarations."""
    lines: dict[str, list[tuple[str, str, bool]]] = {}
    for m in COVERAGE_LINE_RE.finditer(_outside_fences(text)):
        lines.setdefault(m.group("id"), []).append(
            (m.group("kind").lower(), m.group("rest").strip(), not m.group("pre"))
        )
    return lines


def _declared_coverage(text: str) -> dict[str, tuple[str, str]]:
    """One `(kind, rest)` per id. Conflicting lines resolve conservatively: when any line of
    an id is not `full` the result is not `full` (its first non-full line, with the first
    non-empty remainder), never the first line alone."""
    declared: dict[str, tuple[str, str]] = {}
    for tid, entries in _coverage_lines(text).items():
        rest = next((r for _, r, _ in entries if r), "")
        # a `full` line with any remainder is ambiguous: it counts as partial
        non_full = [k if k != "full" else "partial" for k, r, _ in entries if k != "full" or r]
        declared[tid] = (non_full[0], rest) if non_full else ("full", "")
    return declared


def candidate_coverage(text: str | None, ids: list[str]) -> dict[str, tuple[str, str]]:
    """Per candidate id: `("full", "")` or `("partial", remaining)`, read from `text`.

    `text` None (the proposal was unreadable, see `change_proposal_text`) counts every id as
    partial: an unreadable declaration never closes a candidate.

    `Coverage: <id> full` or `Coverage: <id> partial: <what remains>` lines declare it (any
    other kind counts as partial, so the candidate stays open). An id without a line counts
    as full only when no line of the proposal that names the id also names a non-goal or
    deferral; otherwise it is partial with an empty remainder (the caller says so in its
    note). Only these lines are read, never other free text as instructions.
    """
    if text is None:
        return {tid: ("partial", "") for tid in ids}
    declared = _declared_coverage(text)
    out: dict[str, tuple[str, str]] = {}
    for tid in ids:
        if tid in declared:
            kind, rest = declared[tid]
            out[tid] = ("full", "") if kind == "full" else ("partial", rest)
            continue
        deferred = any(
            _names_id(line, tid)
            and _DEFERRAL_RE.search(line)
            and not line.startswith(("Candidates:", "Bugs:"))
            for line in _outside_fences(text).splitlines()
        )
        out[tid] = ("partial", "") if deferred else ("full", "")
    return out


def coverage_problem(text: str, ids: list[str]) -> str | None:
    """Why the proposal text declares the coverage of `ids` wrongly, or None (merge gate).

    Every candidate needs one `Coverage: <id> full` or `Coverage: <id> partial: <what
    remains>` line, `partial` with a non-empty remainder. The undeclared fallback of
    `candidate_coverage` stays for hand-written and already merged proposals only.
    """
    declared = _declared_coverage(text)
    missing = [t for t in ids if t not in declared]
    if missing:
        return "coverage not declared for " + ", ".join(missing[:5])
    lines = _coverage_lines(text)
    for tid in ids:
        if len(lines[tid]) > 1:
            return f"coverage of {tid} is declared more than once"
        if not lines[tid][0][2]:
            return f"coverage of {tid} is not on a line of its own"
    for tid in ids:
        if lines[tid][0][0] == "full" and lines[tid][0][1]:
            return f"coverage of {tid} is full with a remainder"
        kind, rest = declared[tid]
        if kind not in ("full", "partial"):
            return f"coverage of {tid} is neither full nor partial"
        if kind == "partial" and not rest:
            return f"coverage of {tid} is partial without the part that remains"
    return None


def _record_at(s: dict, state_key: object) -> ChangeUnit | None:
    """The change record stored under the state key `<db>:<key>`, else None."""
    db, sep, key = state_key.partition(":") if isinstance(state_key, str) else ("", "", "")
    return change_repo(s).get(db, key) if sep and db and key else None


def _current(s: dict, rec: ChangeUnit) -> ChangeUnit:
    """The record as the repository holds it now; `rec` itself when it is not stored."""
    return change_repo(s).get(rec.ref.db, rec.ref.key) or rec


def _put(s: dict, rec: ChangeUnit, **fields: object) -> ChangeUnit:
    """Write the next version of the held record with `fields` changed and return it."""
    return change_repo(s).put(_current(s, rec).evolve(**fields))


def _apply(s: dict, rec: ChangeUnit, step: Callable[[Any], ChangeUnit]) -> ChangeUnit:
    """Write the record `step` makes from the held record (a transition of `core/units`)."""
    return change_repo(s).put(step(_current(s, rec)))


def _conflict_of(rec: ChangeUnit) -> list[str] | None:
    """The paths in conflict, None when there are none."""
    res = rec.resolution
    return list(res.paths) if res is not None and res.paths else None


def _ticket_of(rec: ChangeUnit) -> str | None:
    """The resolution ticket: "" once handed back to the human, None when never created."""
    return rec.resolution.ticket if rec.resolution is not None else None


def _resolution_with(rec: ChangeUnit, **fields: object) -> ResolutionRecord:
    base = rec.resolution or ResolutionRecord(UnitRef(UnitKind.RESOLUTION, rec.ref.db, rec.ref.key))
    return replace(base, **fields)  # type: ignore[arg-type]


def _clear_paths(s: dict, rec: ChangeUnit) -> ChangeUnit:
    """Drop the paths in conflict and keep the resolution ticket."""
    return _put(s, rec, resolution=_resolution_with(_current(s, rec), paths=()))


def _drop_ticket(s: dict, rec: ChangeUnit) -> ChangeUnit:
    """Forget the resolution ticket (absent, not "") and keep the paths in conflict."""
    return _put(s, rec, resolution=_resolution_with(_current(s, rec), ticket=None))


def _stored_branch(rec: ChangeUnit) -> str:
    """The integration branch the record names; a record without one is a caller's error."""
    if not rec.integration_branch:
        raise KeyError("integration_branch")
    return rec.integration_branch


def change_candidates(s, db: str, entry: dict) -> list[str]:
    """The candidate ids a finished change covers (ADR-0026 Decision 10); never free text."""
    name = entry.get("name")
    if name:
        for p in reversed(entry.get("proposed") or []):
            if isinstance(p, dict) and p.get("change") == name:
                cands = p.get("candidates", [])
                if not isinstance(cands, list):
                    return []
                return [
                    x
                    for x in cands
                    if isinstance(x, str) and _ID_OK.fullmatch(x) and not x.startswith("-")
                ]
    rec = _record_at(s, entry.get("change")) if isinstance(s, dict) else None
    return _hand_written(db, entry, rec) if rec is not None else []


def change_candidate_ids(s: dict, db: str, k: str) -> list[str]:
    """The ids `close-candidates` closes for the change of spec record `k` (ADR-0034 Decision 3).

    Reads plain state, never free text.
    """
    proposed = run_repo(s).proposed_candidates(db)
    try:
        name = dispatch.check_change_name(k.rsplit("/", 1)[-1])
    except ValueError:
        name = None
    return change_candidates(
        s,
        db,
        {"change": k, "name": name, "proposed": proposed},
    )


MERGE_HOLD_KINDS = frozenset({"env", "checkout", "children", "proposal", "foreign", "archive"})
MERGE_WAIT_KINDS = frozenset({"moved", "change", "approval-moved"})


def parse_id_lines(stdout: str, prefix: str) -> dict[str, set[IdNumber]]:
    """Parse grep output into the distinct bounded numbers per ref."""
    found: dict[str, set[IdNumber]] = {}
    token = re.compile(
        rf"(?:[A-Za-z0-9_]*\x1b\[[0-?]*[ -/]*[@-~]|\x1b\[[0-?]*[ -/]*[@-~])?"
        rf"{re.escape(prefix)}(\d+)"
    )
    for line in stdout.splitlines():
        location, sep, match = line.rpartition(":")
        ref, ref_sep, _ = location.partition(":")
        if not sep or not ref_sep:
            continue
        id_match = token.fullmatch(match)
        if id_match is None:
            continue
        digits = id_match[1]
        if re.fullmatch(r"\d{1,6}", digits) is None:
            continue
        found.setdefault(ref, set()).add(IdNumber(int(digits), len(digits)))
    return found


def adr_file_number(path: str) -> IdNumber | None:
    """The bounded leading number of an ADR file name, if any."""
    match = re.match(r"(\d{1,6})(?!\d)", PurePosixPath(path).name)
    return IdNumber(int(match[1]), len(match[1])) if match else None


def id_scan(db: str, prefix: str) -> dict[str, set[IdNumber]]:
    """Scan every local head in the configured id paths, outside the state lock."""
    repo = C.repos[db]
    paths = [p for p in (repo.get("adr_dir"), repo.get("security_dir")) if p]
    if not paths:
        raise ValueError(f"repo {db} configures no adr_dir or security_dir")
    cwd = ref_dir(db)

    def read(*args: str) -> str:
        result = git(*args, cwd=cwd, check=False)
        if result.returncode != 0 and not (args[0] == "grep" and result.returncode == 1):
            raise RuntimeError(
                f"ids: cannot read the branches of {db}: "
                f"{one_line(core_approval.clean(result.stderr), 200)}"
            )
        return result.stdout if result.returncode == 0 else ""

    refs = read("for-each-ref", "--format=%(refname)", "refs/heads/").splitlines()
    if not refs:
        return {}
    found = parse_id_lines(
        read(
            "grep",
            "-o",
            "-E",
            "-e",
            f"(\x1b\\[[0-?]*[ -/]*[@-~])?[A-Za-z0-9_]*{prefix}[0-9]+[A-Za-z0-9_]*",
            *refs,
            "--",
            *paths,
        ),
        prefix,
    )
    if prefix == "ADR-" and repo.get("adr_dir"):
        for line in read("grep", "-l", "-e", "", *refs, "--", repo["adr_dir"]).splitlines():
            ref, sep, path = line.partition(":")
            number = adr_file_number(path) if sep else None
            if number is not None:
                found.setdefault(ref, set()).add(number)
    return found


def _worktree_of(s: dict, db: str, i: dict, base: str | None) -> tuple[Path, str]:
    """`worktree` for the ticket's record: the branch it chose is written back."""
    repo = ticket_repo(s)
    rec = repo.ticket(db, i["id"])
    st: dict[str, Any] = {"branch": rec.branch}
    try:
        return worktree(db, i, st, base=base)
    finally:
        if st.get("branch") != rec.branch:
            repo.put(rec.evolve(branch=st.get("branch")))


def review_trailers(rec: TicketRecord) -> tuple[str, ...]:
    """(f"Reviewed-by: {coauthor}",) when the record's `review_tool` is a configured tool with
    a non-empty coauthor; () otherwise."""
    tool = rec.review_tool
    if not isinstance(tool, str) or tool not in C.tools:
        return ()
    coauthor = C.tools[tool].get("coauthor")
    if not isinstance(coauthor, str) or not coauthor:
        return ()
    return (f"Reviewed-by: {coauthor}",)


def decided_tip(s: dict, db: str, tid: str) -> str:
    """The tip of the stored approval decision, "" when there is no valid entry."""
    entry = approval.stored(s, db, tid)
    tip = entry["fingerprint"].get("tip") if entry else ""
    return tip if isinstance(tip, str) else ""


def do_merge(db, tid, s, target=None, *, decided: str | None = None, approved: bool = False):
    """Bring the branch up to date, re-run the gate, merge it into the base branch.

    The merge is built by `merge_into`, never in the main checkout (ADR-0019). A target that
    moved meanwhile goes back to ensure_base once; a second move returns "moved".
    `target` is the branch to merge into; callers that decide on approval pass the value they
    computed with `ticket_base`, so the decision and the merge use the same target.
    Returns (ok, why, kind) with kind in
    {conflict, gate, env, checkout, children, moved, ""}. Open sub-tickets are checked first.
    `decided` is set for an automatic merge under "policy": only that tip or orch's own base
    merge on it is merged, any other head returns "moved" so the next pass decides again (REQ-130).
    `approved` marks a human approval (ADR-0030): it needs `decided`, and a head other than the
    approved one returns "approval-moved" instead.
    """
    if approved and decided is None:
        raise ValueError("an approved merge needs the approved tip (decided).")
    i = issue(db, tid)
    ticket_repo(s).ticket(db, tid)  # the entry exists, as the repository created it
    ce = change_epic(db, tid, s)
    if (
        ce is None and isinstance(i, dict) and i.get("id")
    ):  # before any target is used: a held ticket never merges
        problem = adopt_member(db, i, s, hold=True)[1]
        if problem is not None:
            return False, f"{tid} is held: {problem}", "change"
    if ce is not None:
        target = base_of(db)
    elif target is None:
        target = ticket_base(db, i, s)
    elif i.get("parent") or label_value(i, "change:") is not None:
        # a parent or a `change:` label may have been added after the merge was queued
        now = ticket_base(db, i, s)  # a queued target may be stale after a reparent
        if target != now and now != base_of(db):
            # never loosen to the base branch here: that skips the integration approval rules
            log(f"{tid}: merge target {target} replaced by {now} (current change membership)")
            target = now
    if not movable(db, target, s):
        raise ValueError(f"{target} is not a branch orch may move in {db}.")
    if ce is not None:
        from . import merge as app_merge  # inside: app.merge imports gitops

        return app_merge.merge_change(db, tid, s, ce, decided=decided, approved=approved)
    kids = open_descendants(tid, open_issues(db))
    if kids:
        return False, f"Open sub-tickets: {', '.join(kids)}. Close them before merging.", "children"
    from . import merge as app_merge  # inside: app.merge imports gitops

    if approved:  # the merge queue found the stored approval of a unit that waited for it
        _fire_at(db, tid, s, "human-approval", "human-approved")
    return app_merge.merge_ticket(db, tid, s, target, decided=decided, approved=approved)


def _prepare_decision(s: dict, db: str, tid: str, i: dict, dscope: str) -> str | None:
    """Create the ticket's decision record before a merge; the error text, or None."""
    repo = ticket_repo(s)
    rec = repo.ticket(db, tid)
    if not rec.decision:
        return None
    v = label_value(i, "change:")
    try:
        nxt = app_decisions.ensure_record(db, tid, rec, v if v and change_value_ok(v) else None)
    except Exception as e:  # noqa: BLE001
        return f"decision record not created: {type(e).__name__}"
    if nxt is not rec:
        repo.put(nxt)
    return None


def _proposal_outside(db: str, tid: str, s: dict, target: str, branch: str) -> str | None:
    """REQ-156 (f): why the active pipeline proposal may not merge, or None when it may."""
    p = app_dispatch.active_proposal(s, db)
    if p is None or p["ticket"] != tid:
        return None
    folder = p.get("folder")
    folder = folder.strip("/") if isinstance(folder, str) else ""
    r = git(
        "diff",
        "--no-renames",
        "--no-ext-diff",
        "--name-only",
        "-z",
        f"{target}...{branch}",
        "--",
        cwd=ref_dir(db),
        check=False,
    )
    paths = [x for x in r.stdout.split("\0") if x] if r.returncode == 0 else ["(diff failed)"]
    bad = [x for x in paths if not folder or not x.startswith(folder + "/")]
    if not bad:
        return None
    shown = ", ".join(core_approval.clean(x).replace("\n", " ") for x in bad[:5])
    return f"proposal changes {shown} outside {folder}"


def foreign_commits(
    db: str, tid: str, s: dict, head: str, target: str, *, own: Iterable[str] = ()
) -> str | None:
    """REQ-106 (j): the refusal text when `head` carries unmerged commits of another open unit's
    branch, else None. A commit already in `target` or in the repo's base branch is merged, not
    foreign. Uses only refs and orch's records; a failing git answer refuses."""
    cwd = repo_path(db)
    tickets = list(ticket_repo(s).tickets())
    parts = tid.split(".")
    ancestors = {".".join(parts[:i]) for i in range(1, len(parts))}
    exempt = {target, *own}
    for rec in tickets:
        if rec.ref.db == db and (rec.ref.key == tid or rec.ref.key in ancestors) and rec.branch:
            exempt.add(rec.branch)
    mine = _common_git_dir(db)
    if mine is None or head.startswith("-"):
        return f"foreign commits not checked: git failed for {core_approval.clean(target)}"
    cand: set[str] = set()
    for d in C.repos:
        if d != db and _common_git_dir(d) != mine:
            continue
        open_ids = {str(x.get("id")) for x in open_issues(d)}
        for rec in tickets:
            if rec.ref.db == d and rec.ref.key in open_ids and rec.branch:
                cand.add(rec.branch)
        for ch in change_repo(s).changes(d):
            if ch.integration and not ch.done and ch.integration_branch:
                cand.add(ch.integration_branch)
    for b in sorted(x for x in cand if isinstance(x, str) and x and x not in exempt):
        ref = f"refs/heads/{b}"
        failed = f"foreign commits not checked: git failed for {core_approval.clean(b)}"
        v = git("rev-parse", "-q", "--verify", ref, cwd=cwd, check=False)
        if v.returncode == 1 and not v.stdout.strip():
            continue
        if v.returncode != 0:
            return failed
        m = git("merge-base", "--all", head, ref, cwd=cwd, check=False)
        if m.returncode == 1 and not m.stdout.strip():
            continue
        bases = m.stdout.split()
        if m.returncode != 0 or not bases:
            return failed
        if not all(re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", x) for x in bases):
            return failed
        for base in bases:
            # A shared commit already in the target, or in the repo's base branch (reviewed and
            # merged there: two units that both merged a newer base share it), is not foreign.
            for into in dict.fromkeys((target, base_of(db))):
                a = git(
                    "merge-base", "--is-ancestor", base, f"refs/heads/{into}", cwd=cwd, check=False
                )
                if a.returncode == 0:
                    break
                if a.returncode != 1:
                    return failed
            else:
                return f"foreign commits from {core_approval.clean(b)}"
    return None


def _proposal_coverage(db: str, tid: str, s: dict, branch: str) -> str | None:
    """Why the active pipeline proposal declares candidate coverage wrongly, or None.

    Only a regular tree entry counts as a declaration; a present non-regular
    `proposal.md` or `spec.md` fails closed (ADR-0150)."""
    p = app_dispatch.active_proposal(s, db)
    if p is None or p["ticket"] != tid:
        return None
    ids, folder = p.get("candidates"), p.get("folder")
    if not (isinstance(ids, list) and ids and all(isinstance(x, str) for x in ids)):
        return None
    folder = folder.strip("/") if isinstance(folder, str) else ""
    if folder and not folder.startswith("-") and ".." not in folder.split("/"):
        for name in ("proposal.md", "spec.md"):
            kind, text = _tree_file(ref_dir(db), branch, f"{folder}/{name}")
            if kind == "not-a-file":
                return "proposal " + core_approval.clean(
                    f"coverage not readable: {folder}/{name} is not a regular file"
                )
            if kind == "text":
                why = coverage_problem(text or "", ids)
                return None if why is None else f"proposal {core_approval.clean(why)}"
    # no readable proposal/spec (or a malformed folder): fail closed, like missing lines
    return "proposal " + core_approval.clean("coverage not declared for " + ", ".join(ids[:5]))


def hold_after_env_fault(db, tid, why, kind):
    """Keep ready-to-merge and add needs-human for an env/checkout merge fault."""
    label_add(db, tid, "ready-to-merge")
    head = f"{ticket_text(db, tid, _title_of(db, tid))} merge blocked ({kind}): "
    head += f"re-run `orch approve {tid}`."
    hold_human(
        db,
        tid,
        f"merge blocked ({kind}): {why[-300:]}",
        notify_name="merge-blocked-env",
        text=f"{head}\n{core_approval.clean(why[-300:])}",
    )


def merge_unit(db: str, i: dict, s: dict) -> approval.Unit:
    """The unit a merge into the base branch decides on (ADR-0024 Decision 3 and 5)."""
    tid = i["id"]
    ce = change_epic(db, tid, s)
    if ce is None:
        held = ticket_repo(s).get(db, tid)
        branch = (held.branch if held is not None else None) or branch_name(i)
        return approval.Unit(db, tid, "ticket", branch, (tid,))
    ids = set(ce.tickets)
    ids.update(x["id"] for x in all_issues(db) if str(x.get("id", "")).startswith(f"{tid}."))
    archive = getattr(ce, "archive", None)
    if archive is not None and archive.ticket:
        ids.add(archive.ticket)
    ids.discard(tid)
    return approval.Unit(db, tid, "change", _stored_branch(ce), (tid, *sorted(ids)))


def _fail_closed(db: str, s: dict, tid: str, reason: str) -> tuple[core_approval.Decision, bool]:
    """Store and return the "human" decision for an error outside `evaluate` (REQ-129 b)."""
    try:
        cfg = approval.policy(db)
        threshold, fp = cfg.threshold, approval.fingerprint("", cfg)
    except Exception:  # noqa: BLE001
        threshold, fp = APPROVAL_DEFAULTS["threshold"], {"tip": "", "config": ""}
    d = core_approval.Decision(True, None, threshold, (f"inputs-unavailable:{reason}",), (), reason)
    old = approval.stored(s, db, tid)
    new = not (old and old["human"] is True and old["error"] == reason)
    if new:
        repo = ticket_repo(s)
        repo.put(repo.ticket(db, tid).evolve(approval=approval._to_entry(d, fp)))
    return d, new


def hold_for_approval(
    db: str, i: dict, s: dict, *, sticky: bool = False
) -> tuple[bool, core_approval.Decision | None]:
    """Hold a merge into the base branch for approval, or clear it (ADR-0024 Decision 3).

    Precondition: `ticket_base(db, i, s) == base_of(db)`. Returns (held, decision); the decision
    is None unless the mode is "policy". Under "policy" `held` is False only for a decision
    whose `human` is False.
    """
    tid = i["id"]
    forced = approval.forced(s, db, tid)
    mode = True if forced else approval.mode(db)
    decision, new = None, False
    if mode == "policy":
        try:
            decision, new = approval.evaluate(db, merge_unit(db, i, s), s, sticky=sticky)
            if decision is None:
                raise RuntimeError("no decision")
        except Exception as e:  # noqa: BLE001
            decision, new = _fail_closed(db, s, tid, f"internal error {type(e).__name__}")
        if not decision.human:
            return False, decision
    elif mode is not True:
        return False, None
    label_add(db, tid, "ready-to-merge")
    ce = change_epic(db, tid, s)
    name = PurePosixPath(ce.ref.key).name if ce is not None else ""
    if decision is None:
        if ce is not None:
            text = f"{ticket_text(db, tid, i.get('title'))}: change {safe(name, 100)} ready"
            notify_event(
                "ready-to-merge",
                f"{text} → orch approve {tid}",
                db=db,
                subject=key(db, tid),
            )
        else:
            notify_event(
                "ready-to-merge",
                f"{ticket_text(db, tid, i.get('title'))}\n→ orch approve {tid}",
                db=db,
                subject=key(db, tid),
            )
        why = f" (pipeline step {forced})" if forced else ""
        log(f"{tid}: ready to merge, waiting for approval{why}")
    elif new:
        status, reason = _record_summary(db, tid, s)
        if status == "skipped":
            log(f"{tid}: summary skipped: {reason}")
        if status != "pending":
            notify_ready(db, i, s)
        log(f"{tid}: ready to merge, waiting for approval ({_why(decision)})")
    if not sticky:  # the merge queue's re-check of a held unit is no new transition
        # the approval gate holds the unit for a human
        _fire_at(db, tid, s, "approval", "approval-decided", ("human-needed",))
    return True, decision


def _record_summary(db: str, tid: str, s: dict) -> tuple[str, str | None]:
    """Set the unit's `approval_summary` for a new "human" decision (ADR-0024 Decision 4)."""
    entry = approval.stored(s, db, tid)
    fp = entry.get("fingerprint") if entry else None
    tip = fp.get("tip") if isinstance(fp, dict) else None
    tip = tip if isinstance(tip, str) else ""
    repo = ticket_repo(s)
    rec = repo.ticket(db, tid)
    old = rec.approval_summary
    if "summary" not in C.roles:
        status, reason = "skipped", "no summary role configured"
    elif not core_approval._OBJECT_ID.match(tip):
        status, reason = "skipped", "no commit to summarize"
    elif isinstance(old, dict) and old.get("status") == "done" and old.get("tip") == tip:
        return "done", None
    else:
        status, reason = "pending", None
    repo.put(
        rec.evolve(
            approval_summary={
                "status": status,
                "tip": tip,
                "text": None,
                "reason": reason,
                "tool": None,
                "at": utc_z(),
            }
        )
    )
    return status, reason


def notify_ready(db: str, i: dict, s: dict) -> None:
    """The ready-to-merge notification of a "human" decision with the stored summary's lines."""
    tid = i["id"]
    ce = change_epic(db, tid, s)
    name = PurePosixPath(ce.ref.key).name if ce is not None else ""
    entry = approval.stored(s, db, tid)
    if ce is not None:
        lines = [f"{ticket_text(db, tid, i.get('title'))}: change {safe(name, 100)} ready"]
    else:
        lines = [ticket_text(db, tid, i.get("title"))]
    if entry:
        lines.append(core_approval.decision_text(entry).split("; top:")[0])
    held = ticket_repo(s).get(db, tid)
    sm = held.approval_summary if held is not None else None
    text = sm.get("text") if isinstance(sm, Mapping) and sm.get("status") == "done" else None
    first = (
        [x.strip()[:200] for x in text.split("\n") if x.strip()][:3]
        if isinstance(text, str)
        else []
    )
    lines += first or ["no summary available"]
    lines.append(f"→ orch approve {tid}")
    notify_event(
        "ready-to-merge",
        "\n".join(core_approval.clean(x) for x in lines),
        db=db,
        subject=key(db, tid),
    )


def summary_worktree(db: str, unit: approval.Unit, tip: str) -> AbstractContextManager[Path]:
    """Return the summary's detached throwaway clone (ADR-0024 Decision 4)."""
    return throwaway_clone(db, "_summary-" + slug(unit.id), tip)


def _why(d: core_approval.Decision) -> str:
    if d.error:
        return f"score unavailable: {core_approval.clean(d.error)}"
    rules = ", ".join(core_approval.clean(r) for r in d.rules) or "none"
    return f"score {d.score}/{d.threshold}; rules: {rules}"


def merge_keys(db: str, tid: str, target: str, s: dict) -> set[str]:
    """Pool keys a merge of `tid` into `target` owns: the target and, for a change merge, the
    change's integration branch."""
    keys = {pool.target_key(db, target)}
    ce = change_epic(db, tid, s)
    if ce is not None:
        # A member merge into its integration branch only reads the base when it syncs; it must
        # not hold the base key, or the base's own merge queue job starves (beads-orch-0gvgo).
        name = ce.integration_branch or integration_branch(ce.key, ce)
        keys.add(pool.target_key(db, name))
    return keys


def merge_or_hold(db, i, s):
    tid = i["id"]
    # Make the state durable before anything shows the unit to the merge queue: a merge job that
    # starts at once must read the current review_tool, and the caller's later save must adopt
    # (not overwrite) what that job writes.
    save_state(s)
    target = ticket_base(db, i, s)
    # A member of an integration change merges into its branch without approval (ADR-0019).
    if target == base_of(db):
        held, _ = hold_for_approval(db, i, s)
        if held:
            return
    # No merge here: every merge of a shared branch runs in the merge queue job of its target,
    # which holds the target key (ADR-0052). Mark the unit ready to merge; approval rules and
    # decided tips apply there.
    label_add(db, tid, "ready-to-merge")
    log(f"{tid}: ready to merge into {target}, queued for the merge queue")
    # no human is needed (the held case is fired in hold_for_approval)
    _fire_at(db, tid, s, "approval", "approval-decided")


def _shared_fix(db: str, i: dict, s: dict, why: str) -> tuple[str, list[str]] | None:
    """Fix ticket of the change that names the test files a gate failed in, after a dependency."""
    tid = i["id"]
    if change_of(db, tid, s) is None:
        return None
    v = label_value(i, "change:")
    if v is None or not change_value_ok(v):
        return None
    failing = gate_policy.finding_test_ids(why)
    if not failing:
        return None
    branch = ticket_repo(s).ticket(db, tid).branch
    if not isinstance(branch, str) or not branch:
        branch = branch_name(i)
    target = ticket_base(db, i, s)
    r = git(
        "diff",
        "--name-only",
        "--no-renames",
        "-z",
        f"refs/heads/{target}...refs/heads/{branch}",
        "--",
        cwd=repo_path(db),
        check=False,
    )
    if r.returncode != 0:
        return None
    changed = {p for p in r.stdout.split("\0") if p}
    cands = []
    for row in change_members(db, v):
        rid = row.get("id")
        if not isinstance(rid, str) or not rid or rid.startswith("-") or related(tid, rid):
            continue
        d = gates.gate_row(db, row)
        cands.append(
            FixCandidate(rid, (gates.gate_command(d) or ("",))[0], d.get("description") or "")
        )
    ready_order = [r["id"] for r in ready(db)]
    while True:
        fix = shared_failure_fix(failing, changed, cands, ready_order)
        if fix is None:
            return None
        if not depends_transitively(db, fix, tid):
            break
        cands = [c for c in cands if c.id != fix]
    if not dep_add(db, tid, fix, "blocks"):
        log(f"{tid}: dependency on {fix} refused by bd; routed as before")
        return None
    return fix, list(dict.fromkeys(f.split("::", 1)[0] for f in failing))


def route_merge_failure(db, i, s, why, kind) -> str:
    """Route a failed merge: "waiting" (keeps ready-to-merge), "held" or "sent back"."""
    tid = i["id"]
    if kind in MERGE_WAIT_KINDS:
        label_add(db, tid, "ready-to-merge")
        log(f"{tid}: merge waits ({kind}) — {why[:300]}")
        return "waiting"
    if kind in MERGE_HOLD_KINDS or change_epic(db, tid, s) is not None:
        hold_after_env_fault(db, tid, why, kind)
        return "held"
    if kind == "gate":
        shared = _shared_fix(db, i, s, why)
        if shared is not None:
            fix, files = shared
            where = ", ".join(files)
            label_add(db, tid, "ready-to-merge")
            repo = ticket_repo(s)
            repo.put(repo.ticket(db, tid).noted(f"Held behind {fix}: merge gate failed in {where}"))
            log(f"{tid}: merge gate failed in {where}, held behind {fix}")
            return "waiting"
    reopen_after_merge_failure(db, i, s, why, kind)
    return "sent back"


def _title_of(db: str, tid: str) -> str | None:
    try:
        title = issue(db, tid).get("title")
    except Exception:  # noqa: BLE001 - the title is optional in a notification
        return None
    return title if isinstance(title, str) else None


def hold_human(
    db: str,
    tid: str,
    why: str,
    *,
    notify_name: str = "needs-human",
    text: str | None = None,
    label: bool = True,
    subject: str | None = None,
    log_why: str | None = None,
) -> None:
    """The one way to hold a ticket for a human: label, notification and `needs_human` event.

    `log_why`, when given, is the shortened text of the one-line log and of the notification; the
    event keeps `why` in full.
    """
    if label:
        label_add(db, tid, "needs-human")
    if text is None:
        shown = why if log_why is None else log_why
        text = f"{ticket_text(db, tid, _title_of(db, tid))}: {core_approval.clean(shown)}"
    notify_event(notify_name, text, db=db, subject=subject or key(db, tid))
    log(f"{tid}: needs human — {why if log_why is None else log_why}")
    emit("needs_human", db=db, tid=tid, why=why)


def hold_without_gate(db: str, tid: str, reason: str) -> None:
    """Hold a ticket whose gate command could not be stored (ADR-0181 Decision 2).

    The note and the log name the reason, never the command. Never raises."""
    try:
        log(f"{tid}: gate command not stored ({reason}); held")
        why = f"Gate command not stored ({reason})."
        try:
            notes_append(
                db, tid, f"{why} Set it with: bd update {tid} --set-metadata test=<command>"
            )
        except Exception as e:  # noqa: BLE001 - the label still holds the ticket
            log(f"{tid}: gate-command note not written: {one_line(str(e), 100)}")
        hold_human(db, tid, why)
    except Exception as e:  # noqa: BLE001 - a hold never stops the loop
        log(f"{tid}: hold for missing gate command failed: {one_line(str(e), 100)}")


def needs_human(db, tid, why, title: str | None = None, *, log_why: str | None = None):
    text = None
    if title is not None:
        shown = why if log_why is None else log_why
        text = f"{ticket_text(db, tid, title)}: {core_approval.clean(shown)}"
    hold_human(db, tid, why, text=text, log_why=log_why)


#: What the effect of a send-back edge needs: the issue row, the state, the finding, the path.
_SEND: ContextVar[SimpleNamespace] = ContextVar("send_back")


def _fire_at(
    db: str, tid: str, s: dict, node: str, outcome: str, flags: tuple[str, ...] = ()
) -> Any:
    """Fire `outcome` for a ticket that waits at `node`; nothing for a unit elsewhere.

    A unit not on the work path (a change's epic, a record from before the flow engine) moves
    no node here. The caller saves `s`."""
    rec = ticket_repo(s).get(db, tid)
    if rec is None or rec.node != node:
        return None
    return ticketflow.fire(db, tid, outcome, flags=flags, state=s)


def send_back(
    db: str, i: dict, s: dict, why: str, path: str | None = None, *, conflict: bool = False
) -> bool:
    """Send i back to its implementer; False (needs-human, nothing sent) when the engine holds.

    The flow engine decides by the send-back counter and its bound (`"max_sendbacks"` in
    `[general]`):
    `base-conflict` from the node `post-run-checks`, or from `merge` when `conflict` (the merge
    service's base sync conflict, counted in `conflict_sendbacks`, ADR-0157); `merge-failed` from
    any other (a unit not yet there is placed at `merge`). Its edge's effect records the finding
    (`_fx_send_back`)."""
    tid = i["id"]
    repo = ticket_repo(s)
    rec = repo.ticket(db, tid)
    if rec.node != "post-run-checks" and rec.node != "merge":
        rec = repo.put(rec.evolve(node="merge"))
    is_conflict = rec.node == "post-run-checks" or conflict
    outcome = "base-conflict" if is_conflict else "merge-failed"
    token = _SEND.set(SimpleNamespace(i=i, s=s, why=why, path=path, conflict=is_conflict))
    try:
        moved = ticketflow.fire(db, tid, outcome, state=s)
    finally:
        _SEND.reset(token)
    return moved is not None and moved.after == "implement"


@ticketflow.effect("post-run-checks>implement:base conflict")
@ticketflow.effect("post-run-checks>needs-human:conflicts used up")
@ticketflow.effect("merge>implement:send-back")
@ticketflow.effect("merge>needs-human:send-backs used up")
@ticketflow.effect("merge>implement:base conflict")
@ticketflow.effect("merge>needs-human:conflicts used up")
def _fx_send_back(db, tid, transition, w) -> None:
    if (x := _SEND.get(None)) is None:
        return  # fired outside `send_back`, as the engine's own tests do: nothing to act on
    apply_send_back(
        db, x.i, x.s, x.why, x.path, held=transition.after != "implement", conflict=x.conflict
    )


def apply_send_back(
    db: str,
    i: dict,
    s: dict,
    why: str,
    path: str | None = None,
    *,
    held: bool,
    conflict: bool = False,
) -> None:
    """Record a send-back the flow engine decided (it counts it): the finding and the base to
    detect a retry without change, or, when held, the needs-human hold."""
    tid = i["id"]
    repo = ticket_repo(s)
    rec = repo.ticket(db, tid)
    first = why.splitlines()[0] if why else ""
    rec = repo.put(
        rec.evolve(
            findings=why, review_tool=None, history=(*rec.history, f"Sent back: {why[:300]}")
        )
    )
    if held:
        label_rm(db, tid, "ready-to-merge")
        limit = "conflict send-back limit reached" if conflict else "send-back limit reached"
        needs_human(db, tid, f"{limit}: {first}", i.get("title"))
        return
    p = path or wt_path(db, tid)
    tree = _head(p, "HEAD^{tree}")
    base = _head(p, f"refs/heads/{ticket_base(db, i, s)}")
    sent_back = {"tree": tree, "base": base} if tree and base else None
    repo.put(rec.evolve(sent_back=sent_back))


def _reproduce_command(why: str) -> str | None:
    """The gate command of a finding orch itself composed; None for anything else.

    Only the first line counts, and only when it starts with the gate's or the attempt check's
    own head (after the merge gate's `After merging <branch>: `) naming the same command as
    `Reproduce with: ` (a merge-conflict note or other text
    in front never qualifies). None for a backend replay (`orch gate run`).
    """
    line = re.sub(r"^After merging [^\s:]+: ", "", next(iter(why.splitlines()), ""))
    marker = " Reproduce with: "
    at = line.find(marker)
    if at < 0 or not line.endswith("."):
        return None
    cmd = line[at + len(marker) : -1]
    heads = (f"Acceptance gate failed ({cmd}).", f"Attempt check failed ({cmd}).")
    if not cmd.strip() or cmd.startswith("orch gate run") or not line.startswith(heads):
        return None
    return cmd


def path_in_scope(test_id: str, scope: Collection[str]) -> bool:
    """True when the file of a test id equals a declared Files entry or lies below a directory."""
    path = test_id.split("::", 1)[0]
    path = path[2:] if path.startswith("./") else path
    for d in scope:
        d = d[2:] if d.startswith("./") else d
        d = d.rstrip("/")
        if d and (path == d or path.startswith(d + "/")):
            return True
    return False


def target_red(db: str, i: dict, s: dict, path: str) -> bool:
    """True when the failing tests of the latest send-back also fail on the target's tip.

    Only a failure in test files outside the ticket's declared `Files:` scope counts (a failure
    in a declared file is its own); without a declared scope nothing is held.
    The finding's gate command is re-run in a temporary detached worktree of the target tip.
    On True, st["target_red"] holds the target and tip: the ticket waits until the
    target moves, without an attempt (see `target_red_held`).
    """
    tid = i["id"]
    why = ticket_repo(s).ticket(db, tid).findings
    failing = gate_policy.finding_test_ids(why) if isinstance(why, str) else []
    cmd = _reproduce_command(why) if isinstance(why, str) else None
    target = ticket_base(db, i, s)
    ref = f"refs/heads/{target}"
    tip = _head(path, ref)
    desc = i.get("description")
    if not isinstance(desc, str):
        try:
            desc = issue(db, tid).get("description")
        except Exception:  # noqa: BLE001 - no scope known: the normal failed attempt
            desc = None
    declared = set(files_paths(desc)) if isinstance(desc, str) else set()
    if not failing or cmd is None or not tip or not declared:
        return False
    if any(path_in_scope(f, declared) for f in failing):
        return False
    rp = repo_path(db)
    root = gate_adapter.run_root()
    root.mkdir(parents=True, exist_ok=True)
    top = Path(tempfile.mkdtemp(prefix="orch-target-red-", dir=root))
    wt = top / "wt"
    try:
        git("worktree", "add", "--quiet", "--detach", str(wt), tip, cwd=rp)
        timeout = C.general.get("timeout_s", confkeys.default("general.timeout_s"))
        run = gate_adapter.run_command(db, wt, cmd, timeout, ticket=tid)
    except Exception as e:  # noqa: BLE001 - a failing check falls back to the normal attempt
        log(f"{tid}: target-red check failed: {type(e).__name__}")
        return False
    finally:
        git("worktree", "remove", "--force", str(wt), cwd=rp, check=False)
        shutil.rmtree(top, ignore_errors=True)
        git("worktree", "prune", cwd=rp, check=False)
    if run.rc in (0, None) or run.setup_failed:
        return False
    red_here = set(gate_policy.gate_test_ids(run.output))
    if not all(f in red_here for f in failing):
        return False  # the target is red, but not through the tests this send-back named
    repo = ticket_repo(s)
    held = repo.ticket(db, tid)  # fresh: the check ran commands, not writes, but stay safe
    repo.put(
        held.evolve(
            target_red={"target": target, "tip": tip, "tests": failing},
            history=(
                *held.history,
                f"Target red: {', '.join(failing)} also fail on {target} ({tip[:12]}); "
                "held without an attempt until the target changes",
            ),
        )
    )
    log(f"{tid}: send-back failure also fails on {target}; held until it changes")
    return True


def target_red_held(db: str, i: dict, s: dict) -> str | None:
    """Detail while the ticket's recorded target-red tip is still the target's tip, else None."""
    held = ticket_repo(s).get(db, i["id"])
    rec = held.target_red if held is not None else None
    if not isinstance(rec, Mapping):
        return None
    target, tip = rec.get("target"), rec.get("tip")
    if not isinstance(target, str) or not isinstance(tip, str):
        return None
    if _head(repo_path(db), f"refs/heads/{target}") != tip:
        return None
    return f"{target} still red at {tip[:12]}"


def reopen_after_merge_failure(db, i, s, why, kind=""):
    tid = i["id"]
    if not send_back(db, i, s, why, conflict=kind == "conflict"):
        return
    label_rm(db, tid, "ready-to-merge")
    role = role_of(i)
    if role and role.startswith("impl-") and role != "impl-complex":
        set_role(db, tid, role, "impl-complex")
    set_status(db, tid, "open")
    notify_event(
        "merge-blocked",
        f"{ticket_text(db, tid, i.get('title'))} sent back: {core_approval.clean(why[:300])}",
        db=db,
        subject=key(db, tid),
    )
    log(f"{tid}: sent back — {why.splitlines()[0]}")


def integration_branch(k: str, rec: ChangeUnit | None = None) -> str:
    """Name of the integration branch for the record key `k` = "<db>:<path>" (ADR-0019).

    A `replan/<ticket>` record builds on `<prefix>/replan-<ticket>` with the prefix stored in
    the record (ADR-0105, REQ-522)."""
    path = PurePosixPath(k.split(":", 1)[1])
    prefixes = C.general.get("branch_prefixes", {})
    replanned = replan_of(k)
    if replanned:
        # an entry without the replan format keeps its prefix among the unknown fields
        stored = getattr(rec, "branch_prefix", None) or (
            rec.extra.get("branch_prefix") if rec else None
        )
        prefix = stored if isinstance(stored, str) and stored else None
        prefix = prefix or prefixes.get("feature", "feature")
        return f"{prefix}/replan-{replanned}"
    batch = bug_batch_of(k)
    if batch:  # a bug batch builds on a fix branch (ADR-0097)
        return f"{prefixes.get('fix', 'fix')}/bugs-{batch}"
    return f"{prefixes.get('feature', 'feature')}/{path.name}"


def ensure_integration(db: str, rec: ChangeUnit, s: dict) -> bool:
    """Check the integration branch name and create the branch from the base once (ADR-0019).

    The branch name or the reason the change is blocked is written to the record."""
    k = rec.key
    cwd = repo_path(db)

    def exists(name: str) -> bool:
        ref = f"refs/heads/{name}"
        return git("rev-parse", "--verify", "--quiet", ref, cwd=cwd, check=False).returncode == 0

    named = rec.integration_branch
    if isinstance(named, str) and named and exists(named):
        return True
    name = integration_branch(k, rec)
    folder = PurePosixPath(rec.ref.key).name
    why = None
    if (
        folder.startswith("-")
        or name.startswith("-")
        or git("check-ref-format", "--branch", name, cwd=cwd, check=False).returncode != 0
    ):
        why = f"change folder name {folder!r} gives no valid branch name ({name})"
    elif (
        named != name
        and exists(name)
        # Its own branch without the record: no commits beyond the base is adopted (mf3l).
        and git(
            "merge-base",
            "--is-ancestor",
            f"refs/heads/{name}",
            f"refs/heads/{base_of(db)}",
            cwd=cwd,
            check=False,
        ).returncode
        != 0
    ):
        why = f"branch {name} exists and was not created by orch; delete or rename it"
    if why:
        why += f". Remove needs-human from {rec.epic} to continue."
        _put(s, rec, blocked=why)
        needs_human(db, rec.epic, why)
        return False
    if named != name:
        rec = _put(s, rec, integration_branch=name)
    if exists(name):
        return True
    r = git("branch", name, f"refs/heads/{base_of(db)}", cwd=cwd, check=False)
    if r.returncode != 0:
        _put(s, rec, integration_branch=None)
        log(f"{k}: git branch {name} failed: {(r.stderr or '').strip()}")
        return False
    return True


def _is_replan(rec: ChangeUnit) -> bool:
    return isinstance(rec, MiniChangeRecord) or getattr(rec, "format", None) == "replan"


def is_member(rec: ChangeUnit, tid: str) -> bool:
    """True when `tid` is a recorded ticket of `rec`, below its epic, or a sub-ticket of a member
    (a replan creates `<member>.N`; a replanned bug-batch member keeps its id, ADR-0097 D7)."""
    epic = rec.epic
    members = rec.tickets
    if tid in members or (epic and (root_of(tid) == epic or tid.startswith(epic + "."))):
        return True
    parts = tid.split(".")
    return any(".".join(parts[:i]) in members for i in range(1, len(parts)))


def change_of(db: str, tid: str, s: dict, held: bool = False) -> ChangeUnit | None:
    """The open integration record that `tid` belongs to, else None.

    A `blocked` record is skipped unless `held` is true (the hold checks need it)."""
    open_recs = [
        r
        for r in change_repo(s).changes(db)
        if r.integration and not (r.done or (r.blocked and not held))
    ]
    for rec in open_recs:  # an explicit entry (an adopted member) wins over an id match
        if tid in rec.tickets:
            return rec
    for rec in open_recs:
        if is_member(rec, tid):
            return rec
    return None


def replan_record_of(db: str, tid: str, s: dict, held: bool = False) -> ChangeUnit | None:
    """The open `replan` record whose epic is `tid`, else None (ADR-0105, REQ-522).

    A `blocked` record is skipped unless `held` is true."""
    for rec in change_repo(s).changes(db):
        if not _is_replan(rec) or not rec.integration:
            continue
        if rec.done or (rec.blocked and not held) or rec.epic != tid:
            continue
        return rec
    return None


def finish_closed_replans(db: str, s: dict, closed: Callable[[str], bool]) -> None:
    """Finish an open `replan` record whose epic is closed. A closed epic whose integration
    branch is contained in the base was merged (the close can land before the mini-change effect
    records it): the branch is deleted, as after a merge. Otherwise the epic was closed without
    a merge and the integration branch stays (ADR-0105 Decision 3, REQ-523)."""
    for rec in change_repo(s).changes(db):
        epic = rec.epic
        if replan_of(rec.key) is None or not _is_replan(rec) or rec.done:
            continue
        if not isinstance(epic, str) or not closed(epic):
            continue
        if merge_steps(s).get(UnitRef(UnitKind.TICKET, db, epic)) is not None:
            continue  # the merge service finishes it first (REQ-656)
        if rec.node == "tickets":
            changeflow.fire(s, rec.ref, "epic-closed")
        else:  # a record from before the flow engine: the effect without a node move
            _finish_closed_replan(s, rec.ref)
        _fire_at(db, epic, s, "replan", "replan-done")  # the sub-tickets carry the work


@changeflow.effect("change", "tickets>done:epic closed")
def _fx_epic_closed(s: dict, ref: UnitRef, _t: object) -> None:
    """Edge `tickets>done:epic closed`: a mini change whose epic closed is finished. A branch
    contained in the base was merged and is deleted; otherwise it is kept (REQ-523)."""
    _finish_closed_replan(s, ref)


def _finish_closed_replan(s: dict, ref: UnitRef) -> None:
    db = ref.db
    rec = change_repo(s).get(db, ref.key)
    if rec is None:
        return
    epic = rec.epic
    name = rec.integration_branch or integration_branch(rec.key, rec)
    base = base_of(db)
    ancestor = git(
        "merge-base", "--is-ancestor", f"refs/heads/{name}", f"refs/heads/{base}",
        cwd=ref_dir(db), check=False,
    )  # fmt: skip
    _apply(s, rec, lambda r: r.finished())
    if ancestor.returncode == 0:
        res = git("branch", "-D", name, cwd=repo_path(db), check=False)
        if res.returncode:
            log(f"{rec.key}: could not delete {name}: {res.stderr[-300:]}")
        else:
            log(f"{rec.key}: {epic} merged into {base}; {name} deleted")
        return
    log(f"{rec.key}: {epic} closed without a merge; {name} kept")


def open_replan_change(db: str, i: dict, s: dict) -> str | None:
    """Open or extend the mini change `<db>:replan/<ticket>` after a replan (ADR-0105, REQ-521).

    Returns the record key, or None when nothing was written. The members are ids read from one
    `bd list` below the replanned ticket, never ids from the replanner's result."""
    tid = i["id"]
    own = f"{db}:replan/{tid}"
    found = change_of(db, tid, s, held=True)
    if found is not None and found.key != own:
        return None
    if any(r.key != own and r.epic == tid and not r.done for r in change_repo(s).changes(db)):
        return None
    base = base_of(db)

    def why_not(reason: str) -> None:
        log(f"{tid}: sub-tickets merge into {base} one by one: {reason}")

    if not integration_branches(db):
        why_not("no integration branches")
        return None
    try:
        rows = open_issues(db)
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as e:
        log(f"{tid}: sub-ticket list unreadable: {e}")
        return None
    kinds = {n: c.get("kind") for n, c in C.roles.items() if isinstance(c, dict)}
    subs = sorted(
        r["id"]
        for r in rows
        if str(r.get("id", "")).startswith(tid + ".")
        and kinds.get(role_of(r)) in ("work", "replan")
    )
    if len(subs) < 2:
        if subs:
            why_not("one sub-ticket")
        return None
    repo = ticket_repo(s)
    for sid in subs:
        started = repo.get(db, sid)
        if started is not None and started.branch:
            why_not(f"{sid} already started")
            return None
    k = own
    crepo = change_repo(s)
    existing = crepo.get(db, f"replan/{tid}")
    members = dict(existing.tickets) if existing is not None else {}
    for sid in subs:
        members.setdefault(sid, ())
    if isinstance(existing, MiniChangeRecord):
        bp = branch_prefix(i)
        if (
            dict(existing.tickets) != members
            or existing.epic != tid
            or not existing.integration
            or existing.branch_prefix != bp
        ):  # a replayed pass writes nothing new
            crepo.put(
                existing.evolve(tickets=members, epic=tid, integration=True, branch_prefix=bp)
            )
    else:
        # no record yet, or an entry that did not carry the replan format: write it as one
        kept = (
            {
                f: getattr(existing, f)
                for f in ("integration_branch", "blocked", "resolution", "done", "extra")
            }
            if existing is not None
            else {}
        )
        crepo.put(
            MiniChangeRecord(
                UnitRef(UnitKind.MINI_CHANGE, db, f"replan/{tid}"),
                version=existing.version + 1 if existing is not None else 1,
                tickets=members,
                epic=tid,
                integration=True,
                branch_prefix=branch_prefix(i),
                node="tickets",
                **kept,
            )
        )
    lim = slot_limit(db)
    slot = "" if lim is None else f", change slot {slot_count(s, db)} of {lim}"
    log(f"{tid}: sub-tickets build on {branch_prefix(i)}/replan-{tid} (mini change{slot})")
    return k


def _resolution_exempt(db: str, tid: str, s: dict, found: ChangeUnit | None) -> bool:
    """True for the resolution ticket of `found`, its review and a question blocking it."""
    ct = _ticket_of(found) if found is not None else None
    if not ct:
        return False
    rv = ticket_repo(s).review(db, tid) if tid != ct else None
    if tid == ct or (rv is not None and rv.review_of == ct):
        return True  # the resolution ticket and its review pass the hold (ADR-0038)
    return any(q.id == tid for q in question_repo().questions(db, ct))  # its blocking question


def held_change(db: str, tid: str, s: dict, row: dict | None = None) -> ChangeUnit | None:
    """The record when `tid` is a member of a change in conflict or blocked, or when its change
    cannot take it (adopt_member: one question, needs-human); the resolution ticket, its review
    and a question blocking it are never held (ADR-0038)."""
    if row is None and any(r.integration for r in change_repo(s).changes(db)):
        try:
            row = issue(db, tid)
        except Exception:  # noqa: BLE001 - bd down: the recorded membership alone decides
            row = None
    if isinstance(row, dict) and isinstance(row.get("id"), str):
        rec, problem = adopt_member(db, row, s, hold=True)
        if problem is not None:
            # a hold every caller can detect, also when no change record is known (a chain bd
            # cannot resolve): a transient record that is never stored
            if rec is None:
                return MiniChangeRecord(UnitRef(UnitKind.MINI_CHANGE, db, tid), blocked=problem)
            return rec if rec.blocked else rec.evolve(blocked=problem)
    found = change_of(db, tid, s, held=True)
    if found is None or not (_conflict_of(found) or found.blocked):
        return None
    if _resolution_exempt(db, tid, s, found):
        return None
    return found


def resolution_of(db: str, tid: str, s: dict) -> ChangeUnit | None:
    """The record whose resolution ticket is `tid`, else None."""
    found = change_of(db, tid, s, held=True)
    if found is not None and tid and _ticket_of(found) == tid:
        return found
    return None


def _parent_chain(db: str, i: dict, stop: set[str]) -> tuple[list[str], bool]:
    """The bd parent ids of ticket row `i`, nearest first, ending at the first id in `stop` or at
    the root. The flag is false when the chain cannot be resolved: a cycle, a parent bd cannot
    show, or a chain beyond 256 levels."""
    chain: list[str] = []
    row: dict = i
    while len(chain) < 256:
        parent = row.get("parent")
        if not isinstance(parent, str) or not parent:
            return chain, True
        if parent in chain or parent == i.get("id"):
            return chain, False
        if not _ID_OK.fullmatch(parent) or parent.startswith("-"):
            return chain, False
        chain.append(parent)
        if parent in stop:
            return chain, True
        try:
            nxt = issue(db, parent)
        except Exception:  # noqa: BLE001 - a parent bd cannot show makes the chain unresolvable
            return chain, False
        if not isinstance(nxt, dict) or nxt.get("id") != parent:
            return chain, False
        row = nxt
    return chain, False


def _target_change(
    db: str, i: dict, s: dict, *, by_label: bool = True
) -> tuple[ChangeUnit | None, str | None]:
    """The record a ticket points at, in any state, and why that cannot be told (else None).

    The nearest bd parent that is a change epic wins; the record named by a `change:` label
    counts only when the parent chain reaches none. A chain that cannot be resolved is a problem,
    never a silent fall back to the label or the base branch."""
    tid = i["id"]
    records = [r for r in change_repo(s).changes(db) if r.integration and r.epic != tid]
    epics = {r.epic for r in records if r.epic}
    if epics and isinstance(i.get("parent"), str):
        chain, ok = _parent_chain(db, i, epics)
        if not ok:
            return None, f"its parent chain ({' > '.join(chain)}) cannot be resolved"
        for rec in records:
            if chain and rec.epic == chain[-1]:
                return rec, None
    label = label_value(i, "change:") if by_label else None
    if label is not None:
        named = [r for r in records if PurePosixPath(r.ref.key).name == label]
        return next((r for r in named if not r.done), named[0] if named else None), None
    return None, None


def _hold_member(db: str, i: dict, why: str) -> None:
    """File one question and set needs-human for a ticket its change cannot take. A replayed
    pass finds both and does nothing; only ids and fixed text go into the question."""
    tid = i["id"]
    text = f"{tid} cannot join its change: {why}. Which branch should it be based on?"
    if not any(q.question == text for q in question_repo().questions(db, tid)):
        from ..services.questions import AskRequest
        from . import questions as app_questions

        blocked = issue(db, tid)
        try:
            app_questions.router().ask(
                AskRequest(
                    db=db,
                    blocks=tid,
                    question=text,
                    context="The ticket is under a change epic or carries its change label.",
                    options={
                        "A": "base it on the base branch by hand, outside the change",
                        "B": "fix the change or the ticket's parent, then retry",
                    },
                    suggest="B",
                    answerer="human",
                ),
                blocked if isinstance(blocked, dict) else i,
            )
        except Exception as e:  # noqa: BLE001 - the hold below still stops the ticket
            log(f"{tid}: question about its change membership not filed ({type(e).__name__})")
    live = issue(db, tid)
    if "needs-human" not in labels(live if isinstance(live, dict) else i):
        needs_human(db, tid, f"{tid} cannot join its change: {why}")


def _held_problem(
    db: str, i: dict, s: dict, hold: bool, rec: ChangeUnit | None, why: str
) -> tuple[ChangeUnit | None, str | None]:
    """The (record, problem) of a ticket its change cannot take; with `hold` the hold is set,
    except for the resolution ticket of the change, its review and a question blocking it."""
    if hold:
        recorded = change_of(db, i["id"], s, held=True)
        if _resolution_exempt(db, i["id"], s, rec or recorded):
            return recorded, None
        _hold_member(db, i, why)
    return rec, why


def _finished_member(db: str, i: dict, s: dict, hold: bool) -> tuple[ChangeUnit | None, str | None]:
    """An open ticket recorded in (or below a member of) a finished change, with no current
    parent or label naming another change, is held like any ticket that change cannot take.
    The change's epic and the tickets orch files for it are not members here."""
    tid = i["id"]
    if _orch_own(i, s):
        return None, None
    for r in change_repo(s).changes(db):
        if r.integration and r.done and tid != r.epic and is_member(r, tid):
            return _held_problem(db, i, s, hold, r, f"change {r.epic or r.key} is finished")
    return None, None


def _no_target(
    db: str, i: dict, s: dict, hold: bool, recorded: ChangeUnit | None
) -> tuple[ChangeUnit | None, str | None]:
    """No current parent or label names a change: a recorded member of a blocked change is held,
    one of a finished change is held, any other recorded member keeps its record."""
    if recorded is None:
        return _finished_member(db, i, s, hold)
    if recorded.blocked and i["id"] != recorded.epic and not _orch_own(i, s):
        return _held_problem(
            db, i, s, hold, recorded, f"change {recorded.epic or recorded.key} is blocked"
        )
    return recorded, None


def adopt_member(
    db: str, i: dict, s: dict, *, hold: bool = False, by_label: bool = True, prefix: bool = True
) -> tuple[ChangeUnit | None, str | None]:
    """Make a ticket moved under a change epic (or labelled `change:<name>`) a member.

    The current parent chain (else the `change:` label) is read before any stored membership,
    id prefix or descendant match. An open, unblocked target other than today's record takes the
    ticket into its `tickets` and the old record drops it. Returns (record, problem): `problem`
    names why the change cannot take the ticket (finished, blocked, unresolvable chain); nothing
    changes then. With `hold` a problem files one question and sets needs-human (_hold_member)
    unless the ticket is the resolution ticket of that change, its review or a question blocking
    it. `by_label` false ignores the label; `prefix` false leaves a member matched by id prefix
    alone (the spec sync finds it as a late child of the epic)."""
    tid = i["id"]
    recorded = change_of(db, tid, s, held=True)
    if i.get("parent") is None and not labels(i):
        found = change_of(db, tid, s)
        if found is not None:
            return found, None
        return _no_target(db, i, s, hold, recorded)
    rec, problem = _target_change(db, i, s, by_label=by_label)
    if rec is None:
        if problem is None:
            return _no_target(db, i, s, hold, recorded)
        return _held_problem(db, i, s, hold, None, problem)
    if rec.done:  # an open recorded or prefix member of a finished change is held as well
        return _held_problem(db, i, s, hold, rec, f"change {rec.epic or rec.key} is finished")
    if rec.blocked:
        return _held_problem(db, i, s, hold, rec, f"change {rec.epic or rec.key} is blocked")
    same = recorded is not None and recorded.key == rec.key
    if recorded is not None and same:
        if not prefix or tid in recorded.tickets or _orch_own(i, s) or tid == rec.epic:
            return recorded, None
        # matched by id prefix only: record it, so completion and the security review see it
        return _apply(s, rec, lambda cur: cur.evolve(tickets={**cur.tickets, tid: ()})), None
    if recorded is not None:
        _apply(
            s,
            recorded,
            lambda cur: cur.evolve(tickets={k: v for k, v in cur.tickets.items() if k != tid}),
        )
    return _apply(s, rec, lambda cur: cur.evolve(tickets={**cur.tickets, tid: ()})), None


_OWN_ROLES = ("role:plan", "role:system-plan", "role:spec-archive", "role:system-spec-archive")


def _orch_own(i: dict, s: dict) -> bool:
    """True for a ticket orch files for a change itself: its security review, its fix planning
    or a planning ticket. A label alone never makes these members (REQ-248 f)."""
    lbls = labels(i)
    if any(x in _OWN_ROLES for x in lbls):
        return True
    general = getattr(C, "general", {})
    role = general.get("security_review_role", confkeys.default("general.security_review_role"))
    if isinstance(role, str) and role and f"role:{role}" in lbls:
        return True
    desc = i.get("description")
    return isinstance(desc, str) and any(
        ln.startswith(("orch-key: security-review:", "orch-key: security-fixes:"))
        for ln in desc.splitlines()
    )


def reconcile_members(db: str, s: dict) -> None:
    """Adopt every open ticket whose parent chain reaches a change epic, or that carries a
    change's `change:` label, into the change record, before the change's open tickets and
    security review are collected. The change's own review and planning tickets never join by
    label (REQ-248 f)."""
    if not any(r.integration and not r.done for r in change_repo(s).changes(db)):
        return
    try:
        rows = open_issues(db)
    except Exception as e:  # noqa: BLE001 - a bd failure must not stop the spec sync
        log(f"{db}: change membership not reconciled: {type(e).__name__}")
        return
    for i in rows:
        if not isinstance(i.get("id"), str):
            continue
        if i.get("parent"):
            adopt_member(db, i, s, by_label=not _orch_own(i, s), prefix=False)
        elif label_value(i, "change:") is not None and not _orch_own(i, s):
            adopt_member(db, i, s, prefix=False)


def ticket_base(db: str, i: dict, s: dict) -> str:
    """Integration branch for a ticket of an integration change, else the base branch."""
    adopt_member(db, i, s)
    found = change_of(db, i["id"], s)
    if found is None:
        return base_of(db)
    return found.integration_branch or integration_branch(found.key, found)


def ticket_worktree(db: str, i: dict, s: dict) -> tuple[Path, str] | None:
    """Worktree of a ticket, on its integration branch for a change member (ADR-0019).

    None (no attempt counted, ticket stays open) when the change is blocked or in conflict, or
    its branch cannot be created.
    """
    tid = i["id"]
    ticket_repo(s).ticket(db, tid)  # the entry exists, as the repository created it
    if adopt_member(db, i, s, hold=True)[1] is not None:
        return None  # the change cannot take it: held for a human, no worktree, no agent
    if held_change(db, tid, s) is not None:
        return None
    found = change_of(db, tid, s)
    if found is None:
        own = replan_record_of(db, tid, s, held=True)
        if own is not None:
            if _conflict_of(own) or own.blocked:
                return None
            if not wt_path(db, tid).exists():
                if not ensure_integration(db, own, s):
                    return None
                own = _current(s, own)
                branch = _stored_branch(own)
                with pool.claim({pool.target_key(db, branch)}, wait=False) as ok:
                    if ok and sync_integration(db, own, s)[0] in ("conflict", "retry"):
                        return None
                if not ok:
                    log(f"{tid}: {branch} is merging; base merge left to its merges")
                return _worktree_of(s, db, i, branch)
    if found is not None and resolution_of(db, tid, s) is None:
        if not wt_path(db, tid).exists() and not ensure_integration(db, found, s):
            return None
        found = _current(s, found)
        branch = ticket_base(db, i, s)
        with pool.claim({pool.target_key(db, branch)}, wait=False) as ok:
            if ok and sync_integration(db, found, s)[0] in ("conflict", "retry"):
                return None
        if not ok:
            log(f"{tid}: {branch} is merging; dispatch deferred until the base is synced")
            return None
        path, br = _worktree_of(s, db, i, branch)
        why = update_checkout(path, f"refs/heads/{branch}")
        if why.startswith("conflict:"):
            # the conflict is the agent's to resolve: dispatch's sync_with_base leaves it in place
            return path, br
        if why:
            log(
                f"{tid}: rerun deferred, worktree {path} not updated from {branch} ({why}); "
                "its work is kept: commit or discard it, or remove the worktree, then rerun"
            )
            return None
        return path, br
    return _worktree_of(s, db, i, ticket_base(db, i, s))


def change_epic(db: str, tid: str, s: dict) -> ChangeUnit | None:
    """The open record whose epic is `tid` and whose change merge is pending."""
    for rec in change_repo(s).changes(db):
        if rec.done:
            continue
        if rec.epic == tid and getattr(rec, "change_merge", None) == "pending":
            return rec
    return None


def approval_branch(db: str, tid: str, i: dict, s: dict) -> str:
    """The integration branch of a change epic, else the ticket's branch; read-only."""
    ce = change_epic(db, tid, s)
    if ce:
        return ce.integration_branch or integration_branch(ce.key, ce)
    held = ticket_repo(s).get(db, tid)
    branch = held.branch if held is not None else None
    return branch if isinstance(branch, str) and branch else branch_name(i)


def approval_tip(db: str, tid: str, i: dict, s: dict) -> str | None:
    """The commit id of the approval branch when it is a full object id, else None."""
    tip = _head(str(ref_dir(db)), f"refs/heads/{approval_branch(db, tid, i, s)}^{{commit}}")
    return tip if OID_RE.fullmatch(tip) else None


def rebound_tip(db: str, tid: str, i: dict, s: dict, tip: str) -> str:
    """The current approval_tip when it is `tip` or orch's own base merge on it, else `tip`."""
    try:
        head = approval_tip(db, tid, i, s)
        if head is None or head == tip:
            return tip
        ce = change_epic(db, tid, s)
        base = base_of(db) if ce is not None else ticket_base(db, i, s)
        if _base_merge_on(str(ref_dir(db)), head, {tip}, base):
            return head
    except Exception as e:  # noqa: BLE001 - never raises
        log(f"{tid}: approval tip not re-bound: {e}")
    return tip


def movable(db: str, target: str, s: dict) -> bool:
    """True only for the base branch or an orch-created integration branch of an open record."""
    if not target:
        return False
    if target == base_of(db):
        return True
    return any(
        not rec.done and rec.integration_branch == target for rec in change_repo(s).changes(db)
    )


def release_movable(db: str, target: str) -> bool:
    """True only for the configured release branch of a repo that can release.

    Two sources count: the change pipeline with a `release` step (its `release_branch`), and a
    separate `[repos.<db>.release]` table (its validated `release_branch`). The base branch is
    never movable here.

    Separate from `movable`, so `do_merge` can never move the release branch (ADR-0026 D6).
    """
    pipe = C.pipelines.get(db)
    rel = getattr(C, "releases", {}).get(db)
    return bool(
        target
        and target != base_of(db)
        and (
            (pipe and "release" in pipe["steps"] and target == pipe.get("release_branch"))
            or (rel and target == rel.get("release_branch"))
        )
    )


def _conflict_role(db: str) -> str:
    """The repo's `integration_conflict_role`; "" when it is unset or no config is loaded."""
    try:
        return integration_conflict_role(db)
    except (AttributeError, KeyError):
        return ""


def _ticket(db: str, tid: str) -> dict | None:
    """The issue, or None when bd fails or returns nothing usable (the caller keeps its state)."""
    try:
        i = issue(db, tid)
    except Exception:  # noqa: BLE001 - a bd failure never ends an episode or stops the loop
        return None
    return i if isinstance(i, dict) and i else None


def _hand_merge_text(base: str, name: str, paths: list[str]) -> str:
    return (
        f"Merging {base} into {name} conflicts in: {paths_text(paths)}. "
        f"Merge it into {name} by hand; orch continues when {name} contains {base}."
    )


def _end_episode(db: str, rec: ChangeUnit, s: dict, contained: bool) -> None:
    """End of a conflict episode in `check_changes` (ADR-0038 Decision 8).

    `contained`: the integration branch contains the base again. The ticket then is not needed;
    an open one (a hand merge) is closed with its open review, and orch's own worktree and branch
    go. Otherwise the conflict still there after the ticket closed falls back to the human once
    (`conflict_ticket` becomes "", the epic gets `needs-human` naming the ticket). The one
    exception is a ticket that closed with `Merged into <name>` while the base head differs from
    the head it recorded at creation: that drops the conflict only, so the next sync_integration
    merges the newer base. The same close reason with an unchanged base goes to the human, since
    a retry would only create the same ticket again. A bd failure keeps the state for the next pass.
    """
    k = rec.key
    ct, epic, name = _ticket_of(rec), rec.epic, _stored_branch(rec)
    if not ct:
        if contained and ct is not None:
            _drop_ticket(s, rec)  # "" (fallen back) or absent: the episode is over
        return
    i = _ticket(db, ct)
    if i is None:
        log(f"{k}: resolution ticket {ct} status unknown; retried next pass")
        return
    closed = i.get("status") == "closed"
    base = base_of(db)
    if contained:
        if not closed:
            reason = f"Not needed: {name} contains {base} (merged by hand)"
            repo = ticket_repo(s)
            try:
                for rid in repo.reviews_of(db, ct):
                    r = _ticket(db, rid)
                    if r is None:
                        raise RuntimeError(f"review {rid} status unknown")
                    if r.get("status") != "closed":
                        bd_close(db, rid, reason)
                    repo.unlink_review(db, rid)
                bd_close(db, ct, reason)
            except Exception as e:  # noqa: BLE001
                log(f"{k}: resolution ticket {ct} not closed: {one_line(str(e), 200)}")
                return
            known = ticket_repo(s).get(db, ct)
            remove_worktree(db, ct, (known.branch if known is not None else None) or branch_name(i))
        _drop_ticket(s, rec)
    elif closed:
        merged = str(i.get("close_reason") or "") == f"Merged into {name}"
        if merged and _base_moved_since(db, i, base):
            # orch merged the resolution itself while the base moved on: merge the newer base next
            _apply(s, rec, lambda r: r.conflict_cleared())
            log(f"{k}: resolution {ct} merged; the base moved, merging it again")
            return
        # "" = fallen back to the human: no second ticket for this episode
        _apply(s, rec, lambda r: r.handed_back())
        if merged:  # a merge that left the base out, with the base unchanged, would loop
            outcome = f"was merged, but {name} still does not contain {base}"
        else:
            outcome = "was closed without a merge"
        needs_human(
            db,
            epic,
            f"{_hand_merge_text(base, name, _conflict_of(rec) or [])} "
            f"Resolution ticket {ct} {outcome}.",
        )


def _usable_priority(p: object) -> TypeGuard[int]:
    return isinstance(p, int) and not isinstance(p, bool) and 0 <= p <= 4


def _priority_or_none(db: str, tid: str) -> object:
    """The bd priority of `tid`; None when it cannot be read (the rule then ignores it)."""
    try:
        return issue(db, tid).get("priority")
    except Exception as e:  # noqa: BLE001 - a priority lookup never blocks the change
        log(f"{db}:{tid}: priority unreadable: {type(e).__name__}: {one_line(str(e), 200)}")
        return None


def change_expedited(marks: object, db: str, name: str | None, epic: str | None) -> bool:
    """Whether an expedite mark covers a ticket of this change: the change's name or its epic."""
    if not isinstance(marks, list):
        return False
    for m in marks:
        if not dispatch.valid_mark(m) or m["db"] != db:
            continue
        if m["kind"] == "change" and name is not None and m["id"] == name:
            return True
        if m["kind"] == "ticket" and epic is not None and m["id"] == epic:
            return True
    return False


def _create_resolution(
    db: str, rec: ChangeUnit, s: dict, role: str, base: str, name: str, paths: list[str]
) -> bool:
    """Create the one resolution ticket of a conflict episode; False when bd_create fails.

    The description is orch's text only: paths are cleaned and stay inline (ADR-0038)."""
    k = rec.key
    rp = repo_path(db)
    shown = paths_text([one_line(p, 200) for p in paths])
    try:
        heads = [
            git("rev-parse", f"refs/heads/{ref}", cwd=rp).stdout.strip() for ref in (base, name)
        ]
        epic = issue(db, rec.epic)
        lbls = [f"role:{role}"]
        change = label_value(epic, "change:")
        if change is not None:
            lbls.append(f"change:{change}")
        try:
            marks_state: dict | None = load_state()
        except Exception as e:  # noqa: BLE001 - an unreadable state only drops the expedite mark
            log(f"{db}:{k}: state unreadable for priority: {type(e).__name__}")
            marks_state = None
        from ..services import propagation as carry_policy
        from . import propagation as flags  # inside: app imports gitops

        prio = flags.first_priority(
            carry_policy.RESOLUTION,
            flags.merge_parent(
                db, rec, change, marks_state, tolerant=True, reader=lambda d, t: issue(d, t)
            ),
            (),
            marks_state,
        )
        desc = (
            f"Merging {one_line(base, 200)} ({heads[0]}) into "
            f"{one_line(name, 200)} ({heads[1]}) conflicts in: {shown}."
        )
        tid = ensure_ticket(
            db,
            f"conflict:{rec.epic}:{base}:{name}",
            f"Merge {base} into {name}",
            desc,
            lbls,
            prio,
            rec.epic,
            "task",
            create=bd_create,
            closed_ok=False,
            inherit_labels=False,  # an epic's ready-to-merge would send the branch to the queue
        )
    except Exception as e:  # noqa: BLE001
        log(f"{k}: resolution ticket not created: {type(e).__name__}: {one_line(str(e), 200)}")
        return False
    flags.publish_created("gitops", db, tid, carry_policy.RESOLUTION, rec.epic)
    _apply(s, rec, lambda r: r.resolving(tid))
    log(f"{k}: base conflict in {shown} \u2192 {tid} ({role})")
    return True


def _branch_allowed(s: dict, rec: ChangeUnit, branch: str) -> bool:
    """True when `branch` is the integration branch of the record as the repository holds it
    now and that record is not done (REQ-612)."""
    cur = change_repo(s).get(rec.ref.db, rec.ref.key)
    return cur is not None and cur.integration_branch == branch and not cur.done


def sync_integration(db: str, rec: ChangeUnit, s: dict) -> tuple[str, list[str]]:
    """Merge the base in a detached worktree, publishing only to this open record's branch."""
    rec = _current(s, rec)
    k = rec.key
    base, name = base_of(db), _stored_branch(rec)
    rp = repo_path(db)
    base_ref, name_ref = f"refs/heads/{base}", f"refs/heads/{name}"
    if git("merge-base", "--is-ancestor", base_ref, name_ref, cwd=rp, check=False).returncode == 0:
        if _conflict_of(rec):
            _clear_paths(s, rec)
            label_rm(db, rec.epic, "needs-human")
            log(f"{k}: base conflict resolved")
        return "ok", []
    with vcs(db)._branch_lock(name):
        old = git("rev-parse", name_ref, cwd=rp).stdout.strip()
    path = _change_worktree(db, name)
    try:
        if path.exists():
            git("worktree", "remove", "--force", str(path), cwd=rp, check=False)
            git("worktree", "prune", cwd=rp)
        path.parent.mkdir(parents=True, exist_ok=True)
        git("worktree", "add", "--detach", str(path), name_ref, cwd=rp)
        state, paths = merge_base_into(path, base_ref, msg=f"Merge branch '{base}' into {name}")
        if state != "merged":
            if _conflict_of(rec) != paths:
                rec = _apply(s, rec, lambda r: r.in_conflict(paths))
                role = _conflict_role(db)
                if _ticket_of(rec):
                    return "conflict", paths  # the open resolution ticket owns the conflict
                if (
                    role
                    and _ticket_of(rec) is None
                    and _create_resolution(db, rec, s, role, base, name, paths)
                ):
                    return "conflict", paths
                # A failed bd_create leaves conflict_ticket absent on purpose (this fallback
                # stands): a later pass with changed paths retries the ticket, and the episode
                # end clears the hold and the label (ADR-0038).
                needs_human(db, rec.epic, _hand_merge_text(base, name, paths))
            return "conflict", paths
        new = git("rev-parse", "HEAD", cwd=path).stdout.strip()
        if rec.ref.db != db or not _branch_allowed(s, rec, name):
            raise ValueError(f"Integration branch is not movable: {name}")
        with vcs(db)._branch_lock(name):
            moved = vcs(db).move_branch(
                name,
                new,
                old,
                allowed=lambda b: _branch_allowed(s, rec, b),
                message=f"orch: merge {base} into {name}",
            )
            ok, kind, why = moved.ok, moved.kind, moved.why
        if ok:
            return "merged", []
        if kind == "env":
            log(f"{k}: base merge could not be published: {why}")
        return "retry", []
    finally:
        try:
            git("worktree", "remove", "--force", str(path), cwd=rp)
        except (OSError, subprocess.SubprocessError) as e:
            log(f"{k}: temporary worktree {path} not removed: {e}")


_WT_LOGGED: dict[Path, str] = {}


def _update_member_worktrees(db: str, rec: ChangeUnit, s: dict, branch: str) -> None:
    """Update the idle, clean member worktrees of `rec` from its integration branch.

    Members are `rec.tickets` and every worktree directory `change_of` assigns to the change. A
    busy member (claimed key, running job or running review holding its key) is skipped; a failed
    update is retried each pass and logged once per reason (beads-orch-t0ato)."""
    jobs = pool.running_jobs()
    running = {j.tid for j in jobs}
    for gone in [w for w in _WT_LOGGED if not w.exists()]:
        del _WT_LOGGED[gone]
    root = wt_path(db, "x").parent
    names = set(rec.tickets)
    if root.is_dir():
        names |= {
            p.name
            for p in root.iterdir()
            if p.is_dir()
            and not p.is_symlink()
            and (cr := change_of(db, p.name, s)) is not None
            and cr.key == rec.key
        }
    out = git("worktree", "list", "--porcelain", cwd=repo_path(db), check=False).stdout
    heads: dict[str, str] = {}
    cur = ""
    for line in out.splitlines():
        if line.startswith("worktree "):
            cur = str(Path(line[9:]).resolve())
        elif line.startswith("branch refs/heads/"):
            heads[cur] = line[18:]
    for tid in sorted(names):
        path = wt_path(db, tid)
        key = pool.ticket_key(db, tid)
        own = ticket_repo(s).ticket(db, tid).branch
        if (
            not path.is_dir()
            or path.is_symlink()
            or not own
            or heads.get(str(path.resolve())) != own
            or decided_tip(s, db, tid)  # approved: only the merge service moves its tip
        ):
            continue
        if any(j.tid == tid or key in j.keys for j in jobs):
            continue
        if running.intersection(ticket_repo(s).reviews_of(db, tid)):
            continue  # a running review reads and tests this worktree
        with pool.claim({key}, wait=False) as ok:
            if not ok:
                continue
            why = update_checkout(path, f"refs/heads/{branch}")
        if not why:
            _WT_LOGGED.pop(path, None)
        elif _WT_LOGGED.get(path) != why:
            _WT_LOGGED[path] = why
            log(f"{tid}: worktree {path} not updated from {branch} ({why}); its work is kept")


def sync_open_changes(s: dict) -> None:
    """Sync the base into every open integration branch of each repo (ADR-0019 amendment).

    The base moves only when something merges into it, so a pass that finds a branch without the
    base commits catches every such move, including those of a change none of whose members runs.
    A branch with a running merge is retried on the next pass; a conflict takes the ADR-0038
    path of `sync_integration`."""
    for rec in list(change_repo(s).changes()):
        if not rec.integration or rec.done or rec.blocked or not rec.epic:
            continue
        db, name = rec.ref.db, rec.integration_branch
        if db not in all_dbs() or not name or _conflict_of(rec) or _ticket_of(rec) is not None:
            continue
        rp = repo_path(db)
        if git(
            "rev-parse", "--verify", "--quiet", f"refs/heads/{name}", cwd=rp, check=False
        ).returncode:
            continue
        base_ref = f"refs/heads/{base_of(db)}"
        try:
            contained = (
                git(
                    "merge-base",
                    "--is-ancestor",
                    base_ref,
                    f"refs/heads/{name}",
                    cwd=rp,
                    check=False,
                ).returncode
                == 0
            )
            if not contained:
                with pool.claim({pool.target_key(db, name)}, wait=False) as ok:
                    if ok:
                        state = sync_integration(db, rec, s)[0]
                        if state == "merged":
                            sha = git("rev-parse", "--short", base_ref, cwd=rp).stdout.strip()
                            log(f"{rec.key}: synced {base_of(db)} {sha}")
                        rec = _current(s, rec)
            if _conflict_of(rec) or _ticket_of(rec) is not None:
                continue
            _update_member_worktrees(db, rec, s, name)
        except Exception as e:  # noqa: BLE001
            log(f"{rec.key}: base sync failed: {type(e).__name__}: {one_line(str(e), 200)}")


def check_changes(s: dict) -> None:
    """Clear the holds of integration records: a conflict once the base is merged by hand,
    `blocked` once the epic lost `needs-human` (ADR-0019 Decision 4)."""
    repo = change_repo(s)
    for rec in list(repo.changes()):
        if not rec.integration or rec.done:
            continue
        db, epic = rec.ref.db, rec.epic
        if db not in all_dbs() or not epic:
            continue
        k = rec.key
        if _conflict_of(rec) or _ticket_of(rec) is not None:
            name = rec.integration_branch
            if not name:
                continue
            r = git(
                "merge-base",
                "--is-ancestor",
                f"refs/heads/{base_of(db)}",
                f"refs/heads/{name}",
                cwd=repo_path(db),
                check=False,
            )
            contained = r.returncode == 0
            _end_episode(db, rec, s, contained)
            now = _current(s, rec)
            if contained and _conflict_of(now):
                _clear_paths(s, now)
                label_rm(db, epic, "needs-human")
                log(f"{k}: base conflict resolved")
        elif rec.blocked:
            if "needs-human" in labels(issue(db, epic)):
                continue
            rec = _apply(s, rec, lambda r: r.unblocked())
            if ensure_integration(db, rec, s):
                continue
            now = _current(s, rec)
            if now.blocked:
                _put(s, now, blocked=None, integration=False)
                label_rm(db, epic, "needs-human")
                decisions.drop_change(s, db, PurePosixPath(rec.ref.key).name)
                log(f"{k}: no integration branch; the change uses {base_of(db)}")
    sync_open_changes(s)
    _prune_replanned_refs()


def _prune_replanned_refs() -> None:
    """Delete the kept tips of closed ticket trees (ADR-0058); never stops the loop."""
    for db in all_dbs():
        try:
            for ref in prune_closed_replanned(db):
                log(f"{ref}: ticket tree closed, kept tip removed")
        except Exception as e:  # noqa: BLE001
            log(f"replanned refs of {db} not pruned: {type(e).__name__}")


def _integration_repos(cfg: Config) -> list[dict]:
    repos = cfg.repos if isinstance(cfg.repos, dict) else {}
    return [
        r for r in repos.values() if isinstance(r, dict) and r.get("integration_branches") is True
    ]


def _gate_scope_configured(cfg: Config) -> bool:
    return all("integration_test_command" in r for r in _integration_repos(cfg))


register_feature(
    Feature(
        "gate-scope",
        "0.19.0",
        ("repos.*.integration_test_command",),
        docs="docs/guide/how/integration-branches.md, docs/extending.md",
        summary="a repo with integration branches gates them with integration_test_command",
        applies=lambda cfg: bool(_integration_repos(cfg)),
        configured=_gate_scope_configured,
    ),
    module=__name__,
)

register_feature(
    Feature(
        "acceptance-gate",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/gate.md, docs/reference/configuration.md",
        summary="the ticket's test command gates every attempt and every merge",
        default_on=True,
        tunes=(
            "repos.*.test_command",
            "repos.*.attempt_test_command",
            "repos.*.attempt_check_command",
            "repos.*.gate_setup",
            "repos.*.gate_rules",
            "repos.*.reuse_gate_results",
            "general.gate_shell",
            "general.gate_hang_idle_s",
            "general.gate_hang_factor",
        ),
        commands=("gate",),
    ),
    module=__name__,
)

register_feature(
    Feature(
        "flaky-tests",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/flaky-tests.md, docs/reference/configuration.md",
        summary="a failed gate is rerun once and a pass is recorded as flaky",
        default_on=True,
        tunes=("repos.*.gate_rerun",),
    ),
    module=__name__,
)

register_feature(
    Feature(
        "fix-command",
        since="0.61.0",
        keys=("repos.*.fix_command",),
        docs="docs/guide/how/fix-command.md, docs/reference/configuration.md",
        summary="a per-repo autofix command runs before each agent commit",
    ),
    module=__name__,
)

register_feature(
    Feature(
        "integration-branches",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/integration-branches.md, docs/reference/configuration.md",
        summary="one change branch per change, merged outside your checkout",
        default_on=True,
        tunes=("repos.*.integration_branches", "repos.*.integration_conflict_role"),
        prompts=("merge-resolver.md",),
    ),
    module=__name__,
)
