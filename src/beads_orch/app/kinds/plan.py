"""The plan and replan kinds: plan a change or a failed ticket into tickets.

Moved from `kinds` in legacy-dissolution P2-10; shared helpers are in `common`.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import PurePosixPath
from typing import Any

from ...adapters import specs as adapters_specs
from ...adapters.beads.bd import (
    HOLD_LABELS,
    ORCH_KEY_PREFIX,
    BlocksGraphIncomplete,
    all_issues,
    bd_close,
    blocks_chain,
    blocks_ids,
    claimed,
    dep_add,
    issue,
    label_rm,
    label_value,
    labels,
    open_issues,
    role_of,
    set_role,
    set_status,
    write_gate_command,
)
from ...adapters.git.ops import (
    KeepError,
    keep_replanned,
    remove_worktree,
)
from ...core.text import change_value_ok, one_line
from ...platform.config import (
    C,
    all_dbs,
)
from ...platform.hooks import kind
from ...platform.util import log
from ...store.changes import changes as change_repo
from ...store.state import remove_plan_hold
from ...store.tickets import tickets as ticket_repo
from .. import gitops as _gitops
from .. import specs
from ..agents import (
    Part,
    render_parts,
    result_path,
    run_agent,
    ticket_context_parts,
)
from ..gitops import (
    needs_human,
    snapshot_lease,
    ticket_base,
)
from .common import (
    _PATH_TOKEN,
    _choose_for,
    _drop_worktree,
    _fit,
    _prompt_info,
    _questions,
    _refused_over,
    _run_time,
    _scope_sections,
    _work,
    handle_unavailable,
)
from .review import (
    THREAT_EPIC_KEY,
)


def meta_prompt_parts(
    db,
    i,
    st,
    rc,
    s,
    kind_name,
    *,
    snap,
    ref=None,
    kept=None,
    run_time: frozenset[str] = frozenset(),
    tool: str | None = None,
    **kw,
) -> Any:
    """The parts of a `plan`/`replan` prompt; fitted to the budget of `tool` when one is given."""
    parts = render_parts(rc, db, snap=snap, run_time=run_time, **kw)
    if ref:
        if "SNAPSHOT" in run_time:
            text = f"\n(filled at run time from {ref.key})"
        else:
            text = "\n" + specs.prompt_section(ref, s, db, snap)
        parts.append(
            Part(f"spec input {ref.key} (filled at run time from the snapshot)", "spec", text)
        )
    ctx = ticket_context_parts(db, i, st, change_tickets=(kind_name == "replan"))
    parts.append(ctx[0]._replace(text="\n\n" + ctx[0].text))
    parts.extend(ctx[1:])
    if kept:
        parts.append(
            Part(
                "earlier attempt ref (git)",
                "earlier-attempt",
                "\n\n## Earlier attempt of this ticket\n"
                "The branch of this ticket is deleted when this replan finishes, so a "
                "sub-ticket's branch does not contain its commits. They are kept at "
                f"`{kept}` (a git ref in the repo, not a branch). Never plan a sub-ticket "
                "as 'extend the existing ...' without saying so: write into its description "
                f"'the earlier attempt is at {kept}; take what this ticket names from it' "
                "and name the files or commits to take.",
            )
        )
    return _fit(db, i["id"], tool, parts)


def _process_meta(db, i, role, rc, s, kind_name):
    with _work(s, db, i["id"]) as w:
        return _process_meta_run(db, i, role, rc, s, kind_name, w)


def _process_meta_run(db, i, role, rc, s, kind_name, w):
    tid, st = i["id"], w.st
    kept = None
    if kind_name == "replan":
        try:
            kept = w.call(keep_replanned, db, tid, st.get("branch"), ticket_base(db, i, s))
        except KeepError as e:  # the branch stays: nothing is replanned over unkept work
            st["history"].append(f"Replan not started: {e}")
            return needs_human(db, tid, f"replan not started, the branch is kept: {e}")
    tool = _choose_for(
        s,
        db,
        tid,
        role,
        rc,
        lambda: meta_prompt_parts(
            db,
            i,
            st,
            rc,
            s,
            kind_name,
            snap=C.snap,
            ref=adapters_specs.spec_ref(i, db),
            kept=kept,
            run_time=_run_time(),
            TICKET=tid,
            DB=db,
        ),
    )
    if tool is None:
        return
    epic = _change_epic(db, tid) if kind_name == "plan" else ""
    snap_ids: set[str] | None = set()
    held: dict[str, set[str]] = {}
    if kind_name in ("plan", "replan"):
        try:
            rows = all_issues(db)
            snap_ids = {x["id"] for x in rows if isinstance(x.get("id"), str)}
            held = {
                x["id"]: {lb for lb in labels(x) if lb in HOLD_LABELS}
                for x in rows
                if x.get("id") in (tid, epic)
            }
        except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
            snap_ids = None
    before = snap_ids or set()
    if not claimed(db, tid):
        return
    ref = adapters_specs.spec_ref(i, db)
    view = None
    with snapshot_lease(all_dbs()) as snap:
        fitted = _fit(
            db,
            tid,
            tool,
            meta_prompt_parts(
                db,
                i,
                st,
                rc,
                s,
                kind_name,
                snap=snap,
                ref=ref,
                kept=kept,
                TICKET=tid,
                DB=db,
                RESULT_PATH=str(result_path(snap)),
            ),
        )
        if _refused_over(db, tid, tool, fitted, lambda: _drop_worktree(db, tid, st, None)):
            return
        prompt = "".join(p.text for p in fitted.parts)
        w.flush()
        ok, res, meta = run_agent(
            db,
            tool,
            prompt,
            snap,
            tid,
            keep_role_labels=(kind_name == "replan"),
            role=role,
            attempt=st.get("attempts", 0) + 1,
            s=s,
            prompt_info=_prompt_info(tool, prompt, fitted),
        )
        w.reload()
        if ref and kind_name == "plan":
            view = adapters_specs.folder_view(
                ref, snap
            )  # the planner's own slot, read while leased
    w.note_run(meta)
    if kind_name in ("plan", "replan"):  # after every started attempt, whatever its outcome
        w.call(_drop_inherited_labels, db, tid, kind_name, res or {}, snap_ids, epic, held, s)
    if w.call(handle_unavailable, db, tid, rc, s, meta, has_result=res is not None):
        return

    if waiting := _questions().open_for(db, tid):
        for q in waiting:
            _questions().complete(q)
        set_status(db, tid, "open")
        log(f"{tid}: {kind_name} waiting for an answer")
        return

    if meta["kind"] in ("env", "tool"):
        cause = f"environment/tool failure in {meta['tool']}"
        st["history"].append(f"Env/tool failure ({meta['tool']}): {kind_name}")
        needs_human(db, tid, cause)
        set_status(db, tid, "open")
        return

    no_result = res is None and not meta.get("result_error")  # an invalid file is not missing
    res = res or {}
    if not ok or res.get("status") != "done":
        set_status(db, tid, "open")
        if meta.get("result_error"):
            st["history"].append(meta["result_error"])
        why = res.get("summary") or meta.get("result_error")
        if not why and no_result:
            why = one_line(meta.get("detail") or "no result file", 300)
            if not why.startswith("no result file"):
                why = f"no result file: {why}"
        if no_result:  # like a work run: retried within the attempt budget
            st["attempts"] = st.get("attempts", 0) + 1
            st["history"].append(f"Attempt with {role}: {why}")
            if st["attempts"] < C.general.get("max_attempts", 2):
                log(f"{tid}: {kind_name} run failed ({why}), retry {st['attempts'] + 1}")
                return None
        why = why or (meta.get("detail") if meta["kind"] == "unfinished" else None) or "-"
        return needs_human(db, tid, f"{kind_name} failed: {why}")
    created: list[str] = []
    acc: dict[str, dict] = {}
    if kind_name == "plan":
        listed = res.get("created")
        created = adapters_specs.clean_ids(
            [*st.get("created", []), *(listed if isinstance(listed, list) else [])]
        )
        if ref and ref.repo == db:
            acc = w.call(specs.accepted_issues, s, ref, db, created)
    gap = (
        w.call(specs.coverage, ref, db, res, s, acc, view) if ref and kind_name == "plan" else None
    )
    if gap:
        _write_test_commands(db, tid, res, set(acc))
        return w.call(_spec_gap, db, i, role, rc, s, res, gap, created)
    if kind_name == "plan":
        st.pop("created", None)
        if ref and ref.repo == db:
            lbl = adapters_specs.change_label(ref)
            if lbl:
                adapters_specs.label_change(db, lbl, {tid: issue(db, tid), **acc}, plan_tid=tid)
            else:
                log(f"{ref.key}: no change label for folder name {PurePosixPath(ref.path).name!r}")
        if ref:
            w.call(specs.record_plan, s, ref, db, tid, acc, view)
        if "test_commands" in res:  # no bd show per created ticket for a result without it
            if ref and ref.repo == db:
                ok = set(acc)
            else:
                if epic and snap_ids is None:
                    log(f"{tid}: sibling test_commands off, pre-run ticket list unavailable")
                    epic = ""
                ok = _live_created(db, tid, created, True, epic, before)
            _write_test_commands(db, tid, res, ok)
        w.call(_depend_on_in_flight, db, tid, created, s)
        bd_close(db, tid, f"Planned: {', '.join(created)}")
        if not ref:
            _open_plan_changes(db, i, s, created, w)
    else:
        remove_worktree(db, tid, st.get("branch"))
        st["replans"] = st.get("replans", 0) + 1
        st["questions_at_replan"] = _questions().total(db, tid)
        st.update(attempts=0, review_rounds=0, findings=None, branch=None)
        if role_of(issue(db, tid)) == "replan":
            set_role(db, tid, "replan", "impl-complex")
        set_status(db, tid, "open")
        _label_replan(db, tid, res)
        listed = res.get("created")
        if "test_commands" in res:
            ids = adapters_specs.clean_ids(listed if isinstance(listed, list) else [])
            _write_test_commands(db, tid, res, _live_created(db, tid, ids, True))
        _replan_depends_on(db, i, st, res)
        w.call(_gitops.open_replan_change, db, i, s)
    remove_plan_hold(s, db, tid)  # the result is applied: the tickets it created may start
    log(f"{tid}: {kind_name} done, created {res.get('created', [])}")


def _open_plan_changes(db, i, s, created, w) -> None:
    """A plan that is not an OpenSpec change and files several tickets below one epic (or below
    itself) builds them on one mini change, merged into the base once (ADR-0105)."""
    tid = i["id"]
    heads: list[dict] = [i]
    try:
        rows = {str(r.get("id")): r for r in open_issues(db)}
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as e:
        log(f"{tid}: created tickets not readable: {e}")
        return
    for cid in created:
        row = rows.get(cid)
        if cid != tid and row is not None and row.get("issue_type") == "epic":
            heads.append(row)
    row = rows.get(tid.rpartition(".")[0])  # an open epic parent, from the list read above
    if row is not None and row.get("issue_type") == "epic":
        marker = f"{ORCH_KEY_PREFIX}{THREAT_EPIC_KEY}"  # a threat-mitigation epic
        if any(x.startswith(marker) for x in (row.get("description") or "").splitlines()):
            heads.append(row)
    for head in heads:
        w.call(_gitops.open_replan_change, db, head, s)


def plan_hold_anchors(db, tid, kind_name) -> list[str]:
    """The ids whose descendants a running plan or replan of `tid` may create (psvkl); mirrors
    `_created_ticket`: the run ticket, and for a plan also its change epic."""
    # an unreadable parent still anchors: fail closed, siblings stay held
    epic = _change_epic(db, tid, tid.rpartition(".")[0]) if kind_name == "plan" else ""
    return [tid, epic] if epic else [tid]


def _change_epic(db, tid, unreadable=""):
    """The id of the change epic `tid` is a child of, else "" (a measure planning ticket).

    `unreadable` is returned when the parent cannot be read."""
    parent = tid.rpartition(".")[0]
    if not parent:
        return ""
    try:
        return parent if issue(db, parent).get("issue_type") == "epic" else ""
    except Exception as e:  # noqa: BLE001
        log(f"{tid}: parent {parent} not readable: {e}")
        return unreadable


def _created_ticket(db, tid, x, descendant, epic="", before=frozenset()):
    """Check that a created id resolves to itself and is open; return (issue, reason).

    With `epic`, children of that epic count as descendants too (a measure planning ticket
    files its tickets next to itself, under the change epic); such a sibling must not have
    existed before the run (`before`) and is never the run ticket itself.
    """
    if descendant and not x.startswith(tid + "."):
        if not (epic and x.startswith(epic + ".")):
            return None, "not a descendant"
        if x == tid or x in before:
            return None, "not created by this run"
    try:
        i = issue(db, x)
    except Exception as e:  # noqa: BLE001
        return None, f"show failed: {e}"
    if i.get("id") != x:
        return None, f"resolves to {i.get('id')}"
    return i, "closed" if i.get("status") == "closed" else ""


def _live_created(db, tid, ids, descendant, epic="", before=frozenset()):
    """The ids of `ids` that pass the created-ticket checks."""
    return {x for x in ids if not _created_ticket(db, tid, x, descendant, epic, before)[1]}


def test_command_entries(value, accepted):
    """Split a `test_commands` field into (id -> command to write, [(id, reason)] skipped)."""
    if not isinstance(value, dict):
        return {}, [("", "not an object")]
    write: dict[str, str] = {}
    skipped: list[tuple[str, str]] = []
    for x, v in value.items():
        k = str(x)
        if k not in accepted:
            skipped.append((k, "not a ticket this run created"))
        elif not isinstance(v, str):
            skipped.append((k, "not a string"))
        else:
            cmd = v.strip().strip("`").strip()
            if not 1 <= len(cmd) <= 2000:
                skipped.append((k, "empty or longer than 2000 characters"))
            elif any(ord(c) < 0x20 or ord(c) == 0x7F for c in cmd):
                skipped.append((k, "contains a line break or control character"))
            else:
                write[k] = cmd
    return write, skipped


def _write_test_commands(db, tid, res, accepted):
    """Write the checked `test_commands` of a plan/replan result (ADR-0082, REQ-418)."""
    try:
        if "test_commands" not in res:
            return
        write, skipped = test_command_entries(res["test_commands"], accepted)
        for x, reason in skipped:
            if x:
                log(f"{tid}: test_commands entry {one_line(x, 64)} ignored: {reason}")
            else:
                log(f"{tid}: test_commands ignored: {reason}")
        for x, cmd in write.items():
            reason = write_gate_command(db, x, cmd)
            if reason != "field":
                _gitops.hold_without_gate(db, x, reason)
    except Exception as e:  # noqa: BLE001 - never stops the loop or fails the plan
        log(f"{tid}: test_commands not processed: {one_line(str(e), 100)}")


def _issue_snapshot(db) -> set[str] | None:
    """The ids of all tickets, or None when the listing failed."""
    try:
        return {x["id"] for x in all_issues(db) if isinstance(x.get("id"), str)}
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
        return None


def _issue_ids(db) -> set[str]:
    return _issue_snapshot(db) or set()


def _drop_inherited_labels(
    db,
    tid,
    kind_name,
    res,
    before: set[str] | None,
    epic: str = "",
    held: dict[str, set[str]] | None = None,
    s: dict | None = None,
) -> None:
    """Remove the labels `bd create --parent` copied onto the sub-tickets of a plan or replan.

    Visits the listed `created` ids and every other ticket below `tid` (or below the change
    `epic`) that did not exist before the run (`before`; None: the pre-run listing failed). A hold
    label is removed only from a direct child of `tid` or `epic` that the pre-run listing proves
    new, that orch has no state record for, that is still open and unclaimed, and (child of the
    epic) whose parent carried that label when the run started (`held`: parent id -> labels). It
    is never `human-task` (the planner may set it). For a replan, a descendant of `tid` with
    another role loses role:replan. One log line per removal.
    """
    listed = res.get("created")
    todo = list(adapters_specs.clean_ids(listed if isinstance(listed, list) else []))
    if before is not None:
        todo += sorted(_issue_ids(db) - before)
    else:
        log(f"{tid}: inherited hold labels not checked, pre-run ticket list unavailable")
    prefixes = tuple(p + "." for p in (tid, epic) if p)
    repo = ticket_repo(s) if s is not None else None

    def is_known(x: str) -> bool:
        # a ticket entry, or a review that is linked even without an entry of its own
        return repo is not None and (repo.get(db, x) is not None or repo.review(db, x) is not None)

    for x in dict.fromkeys(todo):
        if x == tid or not x.startswith(prefixes):
            continue
        try:
            i = issue(db, x)
            if i.get("id") != x:  # bd resolved a partial id to another ticket
                log(f"{tid}: could not check labels of {x} (resolves to {i.get('id')})")
                continue
            lbls = labels(i)
            drop: list[str] = []
            parent = x.rsplit(".", 1)[0]
            if (
                before is not None
                and x not in before
                and parent in (tid, epic)
                and not is_known(x)
                and i.get("status") == "open"
                and not i.get("assignee")
            ):
                # a running ticket is never held, so its children inherit nothing to keep
                allowed = (
                    HOLD_LABELS if parent == tid else HOLD_LABELS & (held or {}).get(parent, set())
                )
                drop = sorted(lb for lb in lbls if lb in allowed)
            roles = [lb for lb in lbls if lb.startswith("role:")]
            if (
                kind_name == "replan"
                and x.startswith(tid + ".")
                and "role:replan" in roles
                and len(roles) > 1
            ):
                drop.append("role:replan")
            for lb in drop:
                label_rm(db, x, lb)
                if lb in labels(issue(db, x)):
                    log(f"{tid}: could not check labels of {x} (label {lb} stayed)")
                else:
                    log(f"{tid}: removed inherited {lb} from {x}")
        except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as e:
            log(f"{tid}: could not check labels of {x} ({type(e).__name__})")


def _label_replan(db, tid, res):
    """Give a labelled ticket's replan sub-tickets its change label (REQ-40)."""
    v = label_value(issue(db, tid), "change:")
    if v is None or not change_value_ok(v):
        return
    listed = res.get("created")
    accepted: dict[str, dict] = {}
    for x in adapters_specs.clean_ids(listed if isinstance(listed, list) else []):
        i, reason = _created_ticket(db, tid, x, True)
        if reason:
            log(f"{tid}: replan created id {x!r} not labelled: {reason}")
        else:
            accepted[x] = i
    adapters_specs.label_change(db, f"change:{v}", accepted)


def _apply_depends_on(
    db: str, tid: str, value: object, *, scope_ok, blocked_reason: str = ""
) -> list[str]:
    """Add `blocks` dependencies of `tid` on the ids in `value`; return the accepted ids.

    `value` is untrusted agent output. `scope_ok(x, other)` returns "" or the reason `other`
    (the shown ticket `x`) is out of scope; `blocked_reason` rejects every id at once. A rejected
    id is logged and skipped, never an error; an id the ticket already waits for is accepted
    without another `bd` call (idempotent, decision beads-orch-9lic).
    """
    if not isinstance(value, list):
        log(f"{tid}: depends_on ignored: not a list")
        return []
    ids = adapters_specs.clean_ids(value, field="depends_on")
    acc: list[str] = []
    for n, x in enumerate(ids):
        reason = ""
        if n >= 20:
            reason = "more than 20 ids"
        elif blocked_reason:
            reason = blocked_reason
        elif x == tid:
            reason = "the ticket itself"
        elif tid.startswith(x + "."):
            reason = "an ancestor"
        elif x.startswith(tid + "."):
            reason = "a descendant"
        else:
            try:
                other = issue(db, x)
            except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
                reason = "show failed"
            else:
                if other.get("id") != x:
                    reason = "not found"
                elif other.get("status") == "closed":
                    reason = "closed"
                else:
                    reason = scope_ok(x, other)
                if not reason:
                    try:
                        have = blocks_ids(issue(db, tid))
                    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
                        have = []
                    if x in have:
                        pass
                    else:
                        try:
                            chain = blocks_chain(db, x, tid)
                        except BlocksGraphIncomplete as e:
                            reason = f"cannot rule out a dependency cycle ({_incomplete_text(e)})"
                        else:
                            if chain:
                                reason = (
                                    f"would close a dependency cycle (chain {_chain_text(chain)})"
                                )
                            elif not dep_add(db, tid, x, "blocks"):
                                reason = "refused by bd"
        if reason:
            log(f"{tid}: depends_on {one_line(x, 64)!r} rejected: {reason}")
        else:
            acc.append(x)
    return acc


def _replan_depends_on(db: str, i: dict, st: dict, res: dict) -> list[str]:
    """Make the replanned ticket wait for existing tickets of its change, or, without a change
    label, for open children of its parent epic (ADR-0033, REQ-38)."""
    tid = i["id"]
    if "depends_on" not in res:
        return []
    v = label_value(i, "change:")
    change_ok = v is not None and change_value_ok(v)
    # Without any change label (a ticket of a delegated epic): siblings under the same
    # immediate parent, which must be an epic; unreadable or not an epic fails closed.
    epic = _change_epic(db, tid) if v is None and isinstance(res["depends_on"], list) else ""

    def in_scope(x: str, other: dict) -> str:
        if change_ok:
            return "" if f"change:{v}" in labels(other) else f"not in change {v}"
        return "" if x.rpartition(".")[0] == epic else f"not a child of epic {epic}"

    acc = _apply_depends_on(
        db,
        tid,
        res["depends_on"],
        scope_ok=in_scope,
        blocked_reason="" if change_ok or epic else "the ticket has no change label",
    )
    if acc:
        st["history"].append(f"Replan: waits for {', '.join(acc)}")
        log(f"{tid}: waits for {', '.join(acc)} (depends_on)")
    return acc


# Registry and index files nearly every change lists; merge-resolve handles their conflicts.
_REGISTRY_PATHS: tuple[str, ...] = (
    "docs/adr/index.md",
    "size-budget.toml",
    "changelog.d/",
    "tests/unit/cli_help_snapshot.json",
    "docs/reference/",
    "src/beads_orch/platform/hooks.py",
)
_REWRITE_WORDS = re.compile(
    r"\b(moved?|moving|split|splitting|deleted?|removed?|renamed?|rewrit\w*)\b", re.I
)


def _is_registry(path: str) -> bool:
    """Whether a path equals a registry entry or lies below one."""
    p = path.rstrip("/")
    return any(p == r.rstrip("/") or p.startswith(r.rstrip("/") + "/") for r in _REGISTRY_PATHS)


def _entries(line: str) -> list[str]:
    """The entries of a Files line, split at commas and semicolons outside parentheses."""
    out: list[str] = []
    depth, cur = 0, ""
    for ch in line:
        depth += (ch == "(") - (ch == ")" and depth > 0)
        if ch in ",;" and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    return [*out, cur]


def _files_paths(description: str) -> dict[str, bool]:
    """The `Files:` paths of a ticket, each with whether a rewrite marker marks it.

    Within one entry, with paths p1..pn and text s0 (before p1), s_k (between p_k and p_k+1)
    and sn (after pn): a rewrite word in s0 marks p1, in sn marks pn, and in an inner s_k
    marks both p_k and p_k+1 (ambiguous, so the safe side is more dependencies)."""
    found: dict[str, bool] = {}
    for line in _scope_sections(description)[0]:
        for entry in _entries(line.replace("`", " ")):
            toks = list(_PATH_TOKEN.finditer(entry))
            if not toks:
                continue
            marked = [False] * len(toks)
            if _REWRITE_WORDS.search(entry[: toks[0].start()]):
                marked[0] = True
            if _REWRITE_WORDS.search(entry[toks[-1].end() :]):
                marked[-1] = True
            for k in range(1, len(toks)):
                if _REWRITE_WORDS.search(entry[toks[k - 1].end() : toks[k].start()]):
                    marked[k - 1] = True
                    marked[k] = True
            for tok, rewrite in zip(toks, marked, strict=True):
                p = tok.group().rstrip(",;.")
                if p:
                    found[p] = found.get(p, False) or rewrite
    return found


def _shared_path(a: dict[str, bool], b: dict[str, bool]) -> str:
    """A path of `a` that equals a path of `b` or lies below it (or the reverse); else ''.

    An overlap on a registry path counts only if either entry marks a rewrite."""
    for x in sorted(a):
        for y in sorted(b):
            xs, ys = x.rstrip("/"), y.rstrip("/")
            if not (xs == ys or xs.startswith(ys + "/") or ys.startswith(xs + "/")):
                continue
            hit = xs if len(xs) >= len(ys) else ys
            if _is_registry(hit) and not (a[x] or b[y]):
                continue
            return hit
    return ""


def _depend_on_in_flight(db: str, tid: str, created: list[str], s: dict) -> None:
    """Make a planned ticket wait for the open tickets of an in-flight change that share a path.

    The paths are those of the `Files:` sections (`_files_paths`; a registry overlap counts only
    on a rewrite). A member that has merged into its integration branch no longer blocks. Each
    added dependency is logged with the shared path; a ticket of the change itself is skipped."""
    changes = [r for r in change_repo(s).changes(db) if r.integration and r.epic]
    changes = [r for r in changes if not r.done and not r.blocked]
    if not changes:
        return
    cache: dict[str, dict[str, bool]] = {}

    def member_paths(m: str) -> dict[str, bool]:
        if m not in cache:
            try:
                o = issue(db, m)
            except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
                o = {}
            open_member = o.get("id") == m and o.get("status") != "closed"
            cache[m] = (
                _files_paths(o.get("description") or "")
                if open_member and o.get("issue_type") != "epic"
                else {}
            )
        return cache[m]

    for x in created:
        try:
            i = issue(db, x)
        except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
            continue
        if i.get("id") != x or i.get("status") == "closed" or i.get("issue_type") == "epic":
            continue
        mine = _files_paths(i.get("description") or "")
        if not mine:
            continue
        own = _gitops.change_of(db, x, s, held=True)
        for rec in changes:
            epic = rec.epic
            if not isinstance(epic, str) or (own is not None and own.epic == epic):
                continue
            if x.startswith(epic + ".") or x in rec.tickets:
                continue
            first = _started_first(db, own.epic if own is not None else None, epic)
            for m in rec.tickets:
                shared = _shared_path(mine, member_paths(m))
                if not shared:
                    continue
                skip = f"{x}: does not wait for {m} of in-flight change {epic} (shared {shared}): "
                if first is None:
                    log(skip + "the start order of the two changes is unknown; not added")
                    continue
                if first:
                    log(
                        skip
                        + f"change {epic} started later; the change that started first goes first"
                    )
                    continue
                try:
                    chain = blocks_chain(db, m, x)
                except BlocksGraphIncomplete as e:
                    log(
                        skip
                        + f"cannot rule out a dependency cycle ({_incomplete_text(e)}); not added"
                    )
                    continue
                if chain:
                    log(
                        skip + f"would close a dependency cycle (chain {_chain_text(chain)}); "
                        "the change that started first goes first"
                    )
                elif _apply_depends_on(db, x, [m], scope_ok=lambda _x, _o: ""):
                    log(f"{x}: waits for in-flight change {epic} (ticket {m} shares {shared})")


def _chain_text(ids: list[str]) -> str:
    """A chain of ticket ids for a log line: each id printable, one line, bounded (untrusted)."""
    return " -> ".join(one_line(i, 64) or "?" for i in ids[:20]) + (
        " -> ..." if len(ids) > 20 else ""
    )


def _incomplete_text(e: BlocksGraphIncomplete) -> str:
    """BlocksGraphIncomplete for a log line, without the raw (untrusted) ids of the graph."""
    unread = ", ".join(one_line(i, 64) or "?" for i in e.unread[:5])
    return f"cannot read {unread} while looking for a chain"


def _started_first(db: str, mine: str | None, other: str) -> bool | None:
    """Whether change epic `mine` started before epic `other` (by `created_at`, then id).

    Returns None when the order cannot be established: a start time of either epic that is
    unreadable or missing is never guessed, the caller then defers the wait. A change without
    a known epic is being planned now and counts as the later one (False)."""
    if not mine or mine == other:
        return False

    def key(e: str) -> tuple[str, int, str] | None:
        try:
            created = issue(db, e).get("created_at")
        except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as err:
            log(f"{e}: start time unreadable ({err})")
            return None
        if not isinstance(created, str) or not created.strip():
            log(f"{e}: start time missing from the epic")
            return None
        return (created, len(e), e)

    a, b = key(mine), key(other)
    if a is None or b is None:
        return None
    return a < b


def _answer_depends_on(q: dict, res: dict, s) -> None:
    """Make the ticket an answer blocks wait for the tickets the answer names (ADR-0096)."""
    if "depends_on" not in res:
        return
    qdb, tid = q["db"], q["blocks"]
    try:
        blocked = issue(qdb, tid)
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
        log(f"{tid}: depends_on ignored: ticket not readable")
        return
    v = label_value(blocked, "change:")
    root = tid.split(".", 1)[0]

    def same_scope(x: str, other: dict) -> str:
        if v is not None and change_value_ok(v) and f"change:{v}" in labels(other):
            return ""
        return "" if x.split(".", 1)[0] == root else "not in the ticket's change or epic"

    acc = _apply_depends_on(qdb, tid, res["depends_on"], scope_ok=same_scope)
    if acc:
        repo = ticket_repo(s)
        repo.put(repo.ticket(qdb, tid).noted(f"Answer {q['id']}: waits for {', '.join(acc)}"))
        log(f"{tid}: waits for {', '.join(acc)} (depends_on of answer {q['id']})")


def _spec_gap(db, i, role, rc, s, res, gap, created):
    """Send a plan back that does not account for every task of its feature folder."""
    with _work(s, db, i["id"]) as w:
        _spec_gap_run(db, i, rc, w, res, gap, created)


def _spec_gap_run(db, i, rc, w, res, gap, created):
    tid, st = i["id"], w.st
    st["attempts"] += 1
    st["created"] = created
    parts = []
    if gap.missing:
        parts.append(
            f"Your plan does not account for these tasks of tasks.md: {', '.join(gap.missing)}. "
            "Create tickets for them, list them under spec_tasks_skipped with a reason, or — for "
            "tasks removed since the last plan — under spec_tasks_withdrawn."
        )
    parts += [f"Your result lists {t} as covered, but no ticket names it." for t in gap.claims]
    if gap.bad:
        lines = "; ".join(f'{b}: "{q}" ({reason})' for b, q, reason in gap.bad)
        parts.append(
            "These Spec tasks: lines are invalid (a line holds task ids of tasks.md separated by "
            f"commas, or none (reason); an epic gets no line): {lines}."
        )
    if gap.outside:
        ids = ", ".join(gap.outside[:20])
        if len(gap.outside) > 20:
            ids += f", … and {len(gap.outside) - 20} more"
        change = gap.change
        parts.append(
            f"These tickets are not below the change ticket {change}: {ids}. Create every "
            f"ticket with --parent {change}, and close the ones outside with bd close."
        )
    parts.append(
        f"Tickets you already created (do not create them again): {', '.join(created) or 'none'}. "
        "Report all task IDs again in the result, including those covered before."
    )
    st["findings"] = " ".join(parts)
    what = ", ".join(gap.missing)
    if gap.missing:
        log(f"{tid}: plan misses spec tasks {what} (attempt {st['attempts']})")
    if gap.bad:
        log(
            f"{tid}: plan has invalid Spec tasks lines on {', '.join(b[0] for b in gap.bad)} "
            f"(attempt {st['attempts']})"
        )
    if gap.outside:
        log(
            f"{tid}: plan keeps tickets outside the change ticket {gap.change}: "
            f"{', '.join(gap.outside[:20])} (attempt {st['attempts']})"
        )
    why = (
        f"plan keeps missing spec tasks {what}"
        if gap.missing
        else f"plan keeps invalid Spec tasks lines on {', '.join(b[0] for b in gap.bad)}"
        if gap.bad
        else f"plan keeps tickets outside the change ticket {gap.change}"
    )
    if st["attempts"] >= C.general.get("max_attempts", 2):
        set_status(db, tid, "open")
        return needs_human(db, tid, why)
    set_status(db, tid, "open")


@kind("plan")
def process_plan(db, i, role, rc, s):
    _process_meta(db, i, role, rc, s, "plan")


@kind("replan")
def process_replan(db, i, role, rc, s):
    _process_meta(db, i, role, rc, s, "replan")
