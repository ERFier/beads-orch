"""The work kind: implement a ticket and run its attempt gate.

Moved from `kinds` in legacy-dissolution P2-10; shared helpers are in `common`.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from ...adapters.beads.bd import (
    bd_close,
    bd_create,
    claimed,
    create_child,
    dep_add,
    ensure_ticket,
    label_add,
    label_value,
    labels,
    set_role,
    set_status,
)
from ...adapters.git.ops import (
    _head,
    commit_all,
    commit_subject,
    ensure_base,
    remove_worktree,
    sync_with_base,
    unmerged_paths,
    unresolved_merge,
)
from ...core.text import change_value_ok, clean_reason
from ...core.units import (
    PendingReview,
)
from ...platform import util as _util
from ...platform.config import (
    C,
    base_of,
    is_system_level,
    root_of,
)
from ...platform.hooks import emit, kind
from ...platform.util import git, log
from ...store.state import save_state
from .. import decisions as app_decisions
from .. import gate as gates
from .. import ticketflow
from ..agents import (
    result_path,
    run_agent,
)
from ..gitops import (
    commit_body,
    merge_or_hold,
    needs_human,
    paths_text,
    reference_lease,
    resolution_of,
    run_fix,
    send_back,
    target_red,
    ticket_base,
    ticket_worktree,
)

# ------------------------------------------------------------------ work
from .common import (
    _FX,
    ARCH_REVIEW_LABEL,
    NO_CHANGE_REASON,
    _arch_target,
    _choose_for,
    _drop_worktree,
    _fire,
    _fit,
    _over_why,
    _prompt_info,
    _questions,
    _restore_review_worktree,
    _review_changed,
    _review_role_for,
    _run_time,
    _stop_human,
    _store_structural_debt,
    _Work,
    _work,
    fail,
    handle_unavailable,
    route_questions,
    work_prompt_parts,
)


def _merge_head_is_one_base_commit(path, merge_base: str) -> bool:
    """True when the pending merge names exactly one commit, on refs/heads/<merge_base>.

    `rev-parse` resolves only the first line of MERGE_HEAD, but `git commit` takes every line as
    a parent, so the file itself must hold that one commit. Its text is only compared, never
    passed to a command: the only argument naming the merge is the literal ref MERGE_HEAD."""
    named = git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=path, check=False)
    if named.returncode != 0:
        return False
    try:
        rel = git("rev-parse", "--git-path", "MERGE_HEAD", cwd=path, check=False).stdout.strip()
        with open(Path(path) / rel, encoding="utf-8") as f:
            lines = [ln.strip() for ln in f if ln.strip()]
    except (OSError, ValueError):
        return False
    if lines != [named.stdout.strip()]:
        return False
    on_base = git(
        "merge-base",
        "--is-ancestor",
        "MERGE_HEAD",
        f"refs/heads/{merge_base}",
        cwd=path,
        check=False,
    )
    return on_base.returncode == 0


@kind("work")
def process_work(db, i, role, rc, s):
    with _work(s, db, i["id"]) as w:
        return _process_work(db, i, role, rc, s, w)


def _rejoin(w: _Work) -> bool:
    """Bridge until the review ticket: put a unit the send-back, review and approval paths, or
    a run interrupted mid-attempt, left at another node back to the work nodes. Those paths do
    not report an outcome yet, so they leave the node where the unit was; only these nodes are
    written here. A unit at `start` or `needs-human` (a caller other than the loop) is selected
    through the engine. False when the engine refused or the node does not fit.

    The node write for review/approval/replan/attempt-gate/post-run-checks here, and the node
    write in `loop._recover_review`, are a documented bridge that beads-orch-jzngp.9 removes."""
    node = w.rec.node or "start"
    if node == "closed":  # reopened after a no-change close: dispatched as before
        w.rec = w.repo.put(w.rec.evolve(node="start"))
        w._fill()
        node = "start"
    if node in ("dispatch", "implement"):
        return True
    if node in ("start", "needs-human"):
        return _fire(w.db, w.tid, w, "selected") is not None
    if node in (
        "review", "approval", "human-approval", "merge", "replan", "attempt-gate",
        "post-run-checks",
    ):  # fmt: skip
        w.rec = w.repo.put(w.rec.evolve(node="implement"))
        w._fill()
        return True
    log(f"{w.tid}: work picked at unexpected node {node}")
    needs_human(w.db, w.tid, f"work cannot continue from flow node {node}")
    return False


def _save_progress(path, tid: str, why: str, review: bool) -> None:
    """Commit the edits of a run that ended without a result, so the next dispatch can update
    the worktree (update_checkout refuses a dirty one). Not for a review (read-only, REQ-701)
    and not in the middle of a base merge."""
    if review:
        return
    merging = git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=path, check=False)
    if merging.returncode == 0 or unmerged_paths(path):
        return
    commit_all(
        path,
        f"Work in progress on {tid} (run ended without a result: {why})",
        "Committed by orch: the run ended without a result file; the next run continues from here.",
        allow_empty=True,
    )


def _process_work(db, i, role, rc, s, w):
    tid, st = i["id"], w.st
    if not _rejoin(w):
        return
    tool = _choose_for(
        s,
        db,
        tid,
        role,
        rc,
        lambda: work_prompt_parts(
            db,
            i,
            st,
            rc,
            refs=(),
            snap=C.snap,
            run_time=_run_time(),
            TICKET=tid,
            BASE=ticket_base(db, i, s),
        ),
        refuse=lambda why: _fire(db, tid, w, "cannot-run", reason=why),
    )
    if tool is None:
        return
    got = w.call(ticket_worktree, db, i, s)
    if got is None:
        log(f"{tid}: no agent started: no worktree (change blocked, in conflict or not ready)")
        return
    # the claim follows the worktree on purpose: a ticket without one is not set in_progress
    if not claimed(db, tid):
        return
    # the worktree is ready and the ticket claimed: dispatch is done; a retry is at `implement`
    if w.rec.node == "dispatch" and _fire(db, tid, w, "dispatched") is None:
        return
    worktree_path, branch = got
    path = str(worktree_path)
    base = ticket_base(db, i, s)
    # A resolution ticket merges the base branch, not its integration branch (ADR-0038).
    merge_base = base_of(db) if resolution_of(db, tid, s) is not None else base
    merged = sync_with_base(db, path, base=merge_base, leave_conflict=True)
    if merged == "conflict":
        note = (
            f"A merge of `{merge_base}` into your branch is in progress with conflicts in: "
            f"{paths_text(unmerged_paths(path))}. Resolve them first: edit the files, remove "
            "the conflict markers, `git add` them. Do not commit and do not abort the merge; "
            "orch concludes it."
        )
    elif not merged:
        note = f"Merging `{merge_base}` into your branch did not complete."
    else:
        note = ""
    if note:
        old = st.get("findings")
        st["findings"] = note + (f"\n\n{old}" if old else "")
    review = ARCH_REVIEW_LABEL in labels(i)
    start_tip = _head(path) if review else ""  # a failed review goes back to it
    # B of the path check (REQ-701)
    merge_tip = _head(path, f"refs/heads/{merge_base}") if review else ""
    with reference_lease(rc, db) as (snap, refs):
        fitted = _fit(
            db,
            tid,
            tool,
            work_prompt_parts(
                db,
                i,
                st,
                rc,
                refs=refs,
                snap=snap,
                TICKET=tid,
                BRANCH=branch,
                BASE=base,
                RESULT_PATH=str(result_path(path)),
            ),
        )
        if fitted.over:
            _drop_worktree(db, tid, st, branch)
            _fire(db, tid, w, "cannot-run", reason=_over_why(fitted.core_tokens, tool))
            return
        prompt = "".join(p.text for p in fitted.parts)
        w.flush()
        ok, res, meta = run_agent(
            db, tool, prompt, path, tid, refs, role=role, attempt=st.get("attempts", 0) + 1, s=s,
            prompt_info=_prompt_info(tool, prompt, fitted),
        )  # fmt: skip
        w.reload()
    w.note_run(meta)
    routed = w.call(route_questions, db, i, role, rc, s)
    if routed:
        _fire(db, tid, w, "questions-routed")
    if w.call(handle_unavailable, db, tid, rc, s, meta, has_result=res is not None):
        _save_progress(path, tid, "run unavailable", review)
        return
    if routed:
        _save_progress(path, tid, "question asked", review)
        set_status(db, tid, "open")
        return

    if waiting := _questions().open_for(db, tid):
        _save_progress(path, tid, "waiting for an answer", review)
        for q in waiting:
            _questions().complete(q)
        set_status(db, tid, "open")
        log(f"{tid}: waiting for an answer")
        return

    if meta["kind"] in ("env", "tool"):
        cause = f"environment/tool failure in {meta['tool']}"
        st["history"].append(f"Env/tool failure ({meta['tool']}): agent run")
        _save_progress(path, tid, "environment/tool failure", review)
        _fire(db, tid, w, "cannot-run", reason=cause)
        return

    res = res or {}
    if review and (not ok or res.get("status") != "done"):  # never the defect branch (REQ-701)
        _restore_review_worktree(path, branch, start_tip)
        if res.get("status") == "defect":
            why = "architecture review returned status defect"
        else:
            why = (
                res.get("summary")
                or meta.get("result_error")
                or (meta.get("detail") if meta["kind"] == "unfinished" else None)
                or "agent run failed"
            )
        return w.call(fail, db, i, role, rc, s, why)
    if res.get("status") == "defect":  # the tester found a bug in production code
        _run_fix(db, tid, path, st)
        commit_all(path, commit_subject(db, path, i, st), commit_body(tid, res, meta["tool"]))
        fix, below = create_child(
            db,
            f"Fix defect found by {tid}"[:72],
            "The tester found defects. Make the new tests pass without weakening them."
            "\n\n"
            + "\n".join(f"- {d}" for d in res.get("defects", []))
            + f"\n\nTests are on branch {branch}.",
            ["role:impl-complex", *_change_labels(i)],
            i.get("priority", 2),
            tid,
            "bug",
            root_of(tid),
            key=f"defect-fix:{tid}",
        )
        if not below:
            dep_add(db, tid, fix)
        st["had_defect"] = True
        set_status(db, tid, "open")
        log(f"{tid}: defects reported → {fix}")
        return
    if not ok or res.get("status") != "done":
        _save_progress(path, tid, "run failed", review)
        return w.call(
            fail,
            db,
            i,
            role,
            rc,
            s,
            res.get("summary")
            or meta.get("result_error")
            or (meta.get("detail") if meta["kind"] == "unfinished" else None)
            or "agent run failed",
        )
    st.pop("decision", None)
    try:
        decision = w.call(app_decisions.check, res, db, s)
    except ValueError as e:
        _agent_done(db, tid, w)
        return w.call(fail, db, i, role, rc, s, str(e))

    # Marker lines only count while a base merge is involved: a lone `=======` underline in a
    # reST heading is legitimate content. Unmerged index entries always count.
    merging = merged == "conflict" or (
        git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=path, check=False).returncode == 0
    )
    if bad := (unresolved_merge(path) if merging else unmerged_paths(path)):
        _agent_done(db, tid, w)
        return w.call(fail, db, i, role, rc, s, f"base merge not resolved: {paths_text(bad)}")
    if review:  # read-only by a path check (REQ-701): only the target may change
        extra = _review_changed(
            path, merge_tip, start_tip, _arch_target(db), merging=merged == "conflict"
        )
        if extra:
            _restore_review_worktree(path, branch, start_tip)
            _agent_done(db, tid, w)
            return w.call(
                fail, db, i, role, rc, s, f"architecture review changed {paths_text(extra)}"
            )
        _store_structural_debt(db, tid, st, res)

    # A pending merge must name one commit on the base branch (REQ-106 (k), R-213): the commit
    # below would otherwise record a parent the agent chose.
    if git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=path, check=False).returncode == 0:
        if not _merge_head_is_one_base_commit(path, merge_base):
            _agent_done(db, tid, w)
            msg = f"base merge not resolved: MERGE_HEAD is not on {merge_base}"
            return w.call(fail, db, i, role, rc, s, msg)

    reason = "Complete tests after defect fix" if role == "test" and st.get("had_defect") else None
    if (
        merge_base != base
        and git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=path, check=False).returncode == 0
    ):
        # the concluded base merge, even when it is the branch's first commit
        subject = f"Merge branch '{merge_base}' into {base}"
    else:
        subject = commit_subject(db, path, i, st, reason, base=base)
    if decision:
        st["decision"] = decision
    body = commit_body(tid, res, meta["tool"], decision)
    if not review:  # a fix command could change more than the target (REQ-701)
        _run_fix(db, tid, path, st)
    if decision or review:
        commit_all(path, subject, body, allow_empty=True)
    else:
        commit_all(path, subject, body)

    sb = st.get("sent_back")
    if (
        isinstance(sb, dict)
        and isinstance(sb.get("tree"), str)
        and isinstance(sb.get("base"), str)
        and sb["tree"] == _head(path, "HEAD^{tree}")
        and sb["base"] == _head(path, f"refs/heads/{base}")
    ):
        if w.call(target_red, db, i, s, path):
            set_status(db, tid, "open")
            return
        _agent_done(db, tid, w)
        return w.call(fail, db, i, role, rc, s, "no change after send-back")
    st.pop("sent_back", None)
    st.pop("target_red", None)

    state, conflicts = ensure_base(db, path, base=merge_base)
    if state == "conflict":
        _agent_done(db, tid, w)  # the engine sends back from `post-run-checks`
        sent = w.call(
            send_back,
            db,
            i,
            s,
            f"Merging {merge_base} into your branch conflicts after your run in: "
            f"{paths_text(conflicts)}.",
            path,
        )
        log(
            f"{tid}: merging {merge_base} conflicts after the run, "
            + ("sent back" if sent else "send-back limit reached")
        )
        set_status(db, tid, "open")
        return

    # the agent's result is accepted and committed, the post-run checks passed: the gate follows
    _agent_done(db, tid, w)
    if _fire(db, tid, w, "checks-passed") is None:
        return
    if rc.get("run_tests", True):
        # a bd list/ready row has no metadata; the gate reads the field from a bd show row
        ok, why, gate_kind = gates.run_gate(
            db, gates.gate_row(db, i), path, st=st, changed_base=f"refs/heads/{merge_base}"
        )
        if not ok:
            if gate_kind == "env":
                cause = why
                st["history"].append(f"Environment failure in gate: {cause[-1500:]}")
                # an environment fault holds the ticket whatever the counts
                _fire(db, tid, w, "gate-red", ("env-failure",), reason=cause, env=True)
                return
            return w.call(fail, db, i, role, rc, s, why)
    else:
        st["last_gate"] = {"command": "", "commit": "", "passed": True, "rerun": False}

    gates.note_gate_commit(st, path)
    st["findings"] = None
    emit("ticket_done", db=db, ticket=i, role=role, result=res)

    _plan_mitigations(db, i, res)

    # a decision or an architecture review is reviewed even without a file change (REQ-701)
    if rc.get("run_tests", True) and not st.get("decision") and not review:
        tree = _head(path, "HEAD^{tree}")
        if tree and tree == _head(path, f"refs/heads/{base}^{{tree}}"):
            reason = f"{NO_CHANGE_REASON}{base}"
            if summary := clean_reason(res.get("summary")):
                reason += f" — {summary}"
            if _fire(db, tid, w, "no-change", i=i, base=base, branch=branch, reason=reason):
                save_state(s)  # the stored version exists before its event is published
                _publish_unchanged(db, tid, w, i, base, reason)
            return

    review_role = _review_role_for(db, tid, i, rc, s)
    if review_role:
        _fire(
            db, tid, w, "gate-green", ("review-role",),
            i=i, s=s, role=role, res=res, branch=branch, review_role=review_role,
        )  # fmt: skip
    else:
        if _fire(db, tid, w, "gate-green", i=i, s=s):
            _decide_approval(db, tid, w, i, s)


def _run_fix(db: str, tid: str, path: str | Path, st: dict[str, Any]) -> None:
    """Run the repo's fix command before a commit; a failing fixer never fails the run."""
    if cause := run_fix(db, path, tid):
        log(f"{tid}: fix command failed ({cause})")
        st["history"].append(f"Fix command failed ({cause})")


def _agent_done(db: str, tid: str, w: _Work) -> None:
    """The agent's result is accepted: `implement` to `post-run-checks` (once per attempt)."""
    if w.rec.node == "implement":
        _fire(db, tid, w, "agent-done")


# The effects of the work path's edges. `fire` runs one before it saves the node and the counters;
# the code that chose the outcome passes what the effect needs through `_fire`'s keywords.


@ticketflow.effect("attempt-gate>implement:red")
def _fx_retry(db, tid, transition, w) -> None:
    set_status(db, tid, "open")


@ticketflow.effect("attempt-gate>implement:escalated")
@ticketflow.effect("attempt-gate>replan:attempts used up")
def _fx_escalate(db, tid, transition, w) -> None:
    if (x := _FX.get(None)) is None:
        return  # fired outside `_fire`, as the engine's own tests do: nothing to act on
    nxt = x.rc.get("escalate_to", "")
    set_role(db, tid, x.role, nxt)
    log(f"{tid}: escalated {x.role} → {nxt} ({x.why})")
    set_status(db, tid, "open")


@ticketflow.effect("attempt-gate>needs-human:replans used up or env failure")
def _fx_stop(db, tid, transition, w) -> None:
    if (x := _FX.get(None)) is None:
        return  # fired outside `_fire`, as the engine's own tests do: nothing to act on
    if x.env:
        needs_human(db, tid, x.reason)
    else:
        _stop_human(db, tid, x.role, x.rc, w.st, "attempts", x.why, x.reason)
    set_status(db, tid, "open")


@ticketflow.effect("dispatch>needs-human:cannot run")
@ticketflow.effect("implement>needs-human:cannot run")
def _fx_cannot_run(db, tid, transition, w) -> None:
    if (x := _FX.get(None)) is None:
        return
    needs_human(db, tid, x.reason)
    set_status(db, tid, "open")


@ticketflow.effect("attempt-gate>closed:no change")
def _fx_close_unchanged(db, tid, transition, w) -> None:
    if (x := _FX.get(None)) is None:
        return  # fired outside `_fire`, as the engine's own tests do: nothing to act on
    st = w.st
    bd_close(db, tid, x.reason)
    remove_worktree(db, tid, st.get("branch") or x.branch)
    st.update(branch=None, findings=None)
    w.flush()
    w.repo.put(w.rec.noted(f"No change over {x.base}: closed without review"))
    w.reload()
    log(f"{tid}: no change over {x.base}, closed without review")


def _publish_unchanged(db: str, tid: str, w: _Work, i: dict, base: str, reason: str) -> None:
    """The close event of a ticket closed unchanged, with the version the engine saved."""
    from ...core.events import UnitClosed
    from ...core.units import UnitKind, UnitRef
    from .. import events as app_events

    try:
        app_events.publish(
            UnitClosed(
                UnitRef(UnitKind.TICKET, db, tid), w.rec.version, _util.utc_z(),
                reason=reason, outcome="unchanged", target=base, row=i,
            )
        )  # fmt: skip
    except Exception as e:  # noqa: BLE001 - closed already; never stop the loop
        log(f"{tid}: could not publish the close event: {e}")


@ticketflow.effect("attempt-gate>review:green")
def _fx_request_review(db, tid, transition, w) -> None:
    if (x := _FX.get(None)) is None:
        return  # fired outside `_fire`, as the engine's own tests do: nothing to act on
    i, s, st, res, role = x.i, x.s, w.st, x.res, x.role
    review_role = x.review_role
    title = f"Review {i.get('title', '')}"[:72]
    head = f"Review of {tid} on branch {x.branch}."
    body = f"{head}\n\nImplementer ({role}): {res.get('summary', '-')}" + (
        f"\n\nDecision to record: {st['decision']['text']}" if st.get("decision") else ""
    )
    w.flush()
    # the request is recorded before bd create: a run killed before its state save leaves
    # a review that startup recovery matches by these fields (beads-orch-m6ll)
    w.repo.set_pending_review(
        db, tid, PendingReview(title, review_role, head, time.strftime("%Y-%m-%dT%H:%M:%S"))
    )
    save_state(s)
    # a raising create_child keeps the saved entry: bd create may have stored the review
    # before its output failed to parse; startup recovery adopts it or clears the entry
    rid, _ = create_child(
        db,
        title,
        body,
        [f"role:{review_role}", "review", *_change_labels(i)],
        i.get("priority", 2),
        tid,
        "task",
        root_of(tid),
        key=f"review:{tid}:{st.get('review_rounds', 0)}",
    )
    # the review's own record carries review_of (ADR-0081 Decision 4)
    w.repo.link_review(db, rid, tid)
    st.pop("review_tool", None)
    w.flush()
    save_state(s)
    label_add(db, tid, "awaiting-review")
    w.repo.clear_pending_review(db, tid)
    save_state(s)
    log(f"{tid}: done, review {rid} ({review_role})")


def _decide_approval(db: str, tid: str, w: _Work, i: dict, s: dict, call: Any = None) -> None:
    """A ticket saved at `approval` meets the approval gate, which fires `approval-decided`."""
    if w.rec.node == "approval":
        (call or w.call)(merge_or_hold, db, i, s)


def _change_labels(i) -> list[str]:
    v = label_value(i, "change:")
    return [f"change:{v}"] if v is not None and change_value_ok(v) else []


def _plan_mitigations(db, i, res):
    mitigations = res.get("new_mitigations") or []
    if not mitigations:
        return
    tid = i["id"]
    plan_role = "system-plan" if is_system_level(db) else "plan"
    lines = "\n".join(
        f"- {m.get('id', '?')} ({m.get('repo', db)}): {m.get('measure', '')}"
        if isinstance(m, dict)
        else f"- {m}"
        for m in mitigations
    )
    pid = ensure_ticket(
        db,
        f"mitigations:{tid}",
        f"Plan security measures from {tid}",
        "Turn these security requirements/measures into tickets "
        f"(security-sensitive, with their IDs):\n\n{lines}",
        [f"role:{plan_role}"],
        i.get("priority", 2),
        root_of(tid),
        create=bd_create,
        closed_ok=False,
    )
    dep_add(db, pid, tid)
    log(f"{tid}: {len(mitigations)} measure(s) → planning ticket {pid}")
