"""The rank kind: the candidate ranking steps (ADR-0025).

Moved from `kinds` in legacy-dissolution P2-10; shared helpers are in `common`.
"""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime
from pathlib import Path

from ...adapters.beads.bd import (
    bd_close,
    claimed,
    set_status,
)
from ...adapters.notify import event as notify_event
from ...adapters.notify import safe, ticket_text
from ...core import candidates as core_candidates
from ...core.units import (
    RankOpen,
    RunState,
)
from ...platform.config import (
    C,
    all_dbs,
    key,
)
from ...platform.hooks import kind
from ...platform.util import log
from ...store.changes import changes as change_repo
from ...store.ranking import ranking as ranking_repo
from ...store.runs import runs as run_repo
from ...store.state import save_state
from .. import candidates
from ..agents import (
    render,
    result_path,
    run_agent,
)
from ..gitops import (
    change_candidate_ids,
    needs_human,
    snapshot_lease,
)

# ------------------------------------------------------------------ rank
from .common import (
    _select_tool,
    _work,
    handle_unavailable,
)


def _rank_fail(db, tid, why):
    set_status(db, tid, "open")
    needs_human(db, tid, why)


def _close_pending(s, db: str, k: str) -> bool:
    """True while close-candidates has not yet run for change `k` of `db`.

    Only the queued change and the current pipeline run can be before that step; every earlier
    change has passed it. An unreadable run counts as past it, so a kept-open candidate is ranked.
    """
    run = run_repo(s).run("pipeline", db)
    if run.run_state == RunState.DONE:
        return False
    if k in run.queue:
        return True
    name = k.split(":", 1)[-1].split("@")[0].rsplit("/", 1)[-1]
    if run.change != k and run.name != name:
        return False
    steps, index = run.steps, run.index
    return "close-candidates" in steps and steps.index("close-candidates") >= index


def _merged_candidates(s) -> set[tuple[str, str]]:
    """(db, id) of the candidates of merged changes whose close-candidates step is still to run.

    A ranking triggered by a change merge can run before that step, so its input leaves them out.
    Afterwards a candidate still open (kept open: partly covered) is real work and is ranked.
    """
    out: set[tuple[str, str]] = set()
    for rec in change_repo(s).changes():
        if not rec.done:
            continue
        db = rec.ref.db
        k = key(db, rec.ref.key)
        if not _close_pending(s, db, k):
            continue
        try:
            out.update((db, x) for x in change_candidate_ids(s, db, k))
        except Exception as e:  # noqa: BLE001 - a lookup failure only keeps the row in the input
            log(f"candidates: candidate ids of {k} unreadable: {type(e).__name__}")
    return out


class _RankEnd(Exception):
    """A rank step ended the ticket (failure, pause); process_rank returns."""


def _rank_prompt(db, tid, rc, snap, step, inp, trim, fields) -> str:
    """The rendered prompt of one rank step, its input trimmed to what the template leaves."""
    name = {"bugs": "ranker-bugs.md", "shortlist": "ranker-shortlist.md"}.get(step, "ranker.md")
    limit = core_candidates.RANK_STEP_MAX
    template = len(render(rc, db, snap=snap, RANK_INPUT="", **fields).encode("utf-8"))
    if limit - template < core_candidates.RANK_INPUT_MIN:  # a huge custom template: no agent starts
        _rank_fail(
            db,
            tid,
            f"rank {step} prompt is {template} bytes before any input, over the limit "
            f"{limit}: shorten prompts/{name}",
        )
        raise _RankEnd
    trim(inp, limit, template)
    prompt = render(rc, db, snap=snap, RANK_INPUT=core_candidates.input_text(inp), **fields)
    size = len(prompt.encode("utf-8"))
    if size > limit:
        _rank_fail(
            db,
            tid,
            f"rank {step} prompt is {size} bytes after trimming, over the limit "
            f"{limit}: shorten prompts/{name}",
        )
        raise _RankEnd
    return prompt


def _rank_run(db, tid, tool, role, rc, s, w, snap, root, step, prompt, details, attempt):
    """Run one rank step with its detail files; the result file and files go afterwards."""
    unavailable = False
    try:
        try:
            candidates.write_details(root, details)
        except OSError:
            unavailable = True
        else:
            w.flush()
            ok, res, meta = run_agent(
                db, tool, prompt, snap, tid, role=role, attempt=attempt, s=s, step=step
            )
            w.reload()
    finally:
        try:
            result_path(snap).unlink(missing_ok=True)
            candidates.clear_details(root)
        except OSError:
            unavailable = True
    if unavailable:  # REQ-137 (g): no agent without clean detail files, none after a bad step
        _rank_fail(db, tid, "rank input unavailable: detail files")
        raise _RankEnd
    w.note_run(meta)
    if w.call(handle_unavailable, db, tid, rc, s, meta, has_result=res is not None):
        raise _RankEnd
    if meta["kind"] in ("env", "tool"):
        w.st["history"].append(f"Env/tool failure ({meta['tool']}): rank")
        _rank_fail(db, tid, f"environment/tool failure in {meta['tool']}")
        raise _RankEnd
    ok = bool(ok) and isinstance(res, dict) and res.get("status") == "done"
    return ok, res, meta


@kind("rank")
def process_rank(db, i, role, rc, s):
    """Run the candidate ranker and store its ranking (ADR-0025 Decision 4, steps 1-10 and 12)."""
    with _work(s, db, i["id"]) as w:
        return _process_rank(db, i, role, rc, s, w)


def _process_rank(db, i, role, rc, s, w):
    tid, st = i["id"], w.st
    tool = _select_tool(s, db, tid, role, rc)
    if tool is None:
        return
    now = datetime.now(UTC)
    other = candidates.open_ticket(s)
    if other is not None and other != (db, tid):
        bd_close(db, tid, f"Superseded: ranking ticket {other[1]} is open")
        log(f"{tid}: ranking ticket {other[1]} is open, superseded")
        return
    if not claimed(db, tid):  # before the candidates record: a held ticket changes nothing
        return
    if other is None:
        rec = ranking_repo(s).ranking()
        candidates.put_ranking(
            s, rec.evolve(open=RankOpen(db, tid, candidates.iso(now), "adopted"))
        )
    covered = _merged_candidates(s)
    try:
        rows = candidates.gather_rows()
        pre = candidates.build_final_input(s, now, covered, {}, rows=rows, wide=True)
        bug_inp = candidates.build_bug_input(
            s, [(str(d["db"]), str(d["id"])) for d in pre.details], rows=rows, covered=covered
        )
    except core_candidates.CandidatesError as e:
        return _rank_fail(db, tid, f"rank input unavailable: {e}")
    spent_lines = candidates.drop_pins(s, pre.spent)
    for line in spent_lines:
        log(line)
    if spent_lines:
        save_state(s)
    attempt = st.get("attempts", 0) + 1
    bug_part = final_part = short_part = None
    final_error = None
    try:
        with snapshot_lease(all_dbs()) as snap:
            root = Path(snap).resolve()
            fields = {
                "TICKET": tid,
                "DB": db,
                "RESULT_PATH": str(result_path(snap)),
                "RANK_DETAILS": str(root / core_candidates.RANK_DIR),
            }

            def step_run(step, prompt, details):
                return _rank_run(
                    db, tid, tool, role, rc, s, w, snap, root, step, prompt, details, attempt
                )

            if bug_inp.doc.get("bugs"):
                rc_bugs = {**rc, "prompt": "ranker-bugs.md"}
                prompt = _rank_prompt(
                    db, tid, rc_bugs, snap, "bugs", bug_inp, candidates.trim_bugs, fields
                )
                digest = core_candidates.bug_step_digest(core_candidates.input_text(bug_inp))
                bug_part, msgs = candidates.stored_bug_step(s, digest, bug_inp)
                if bug_part is not None:
                    log("candidates: bug step unchanged, reused")
                    for m in msgs:
                        log(f"{tid}: ranking {m}")
                else:
                    ok, res, meta = step_run("bugs", prompt, pre.details)
                    if ok:
                        bug_part, msgs = candidates.validate_bugs(res, bug_inp)
                    else:
                        bug_part, msgs = None, [f"bug step failed: {meta['kind']}"]
                    for m in msgs:
                        log(f"{tid}: ranking {m}")
                    if bug_part is not None:
                        candidates.keep_bug_step(s, digest, tid, now, bug_part)
                        save_state(s)
            if pre.doc.get("candidates") and core_candidates.needs_shortlist(pre):
                short_inp = candidates.build_shortlist_input(pre)
                rc_short = {**rc, "prompt": "ranker-shortlist.md"}
                prompt = _rank_prompt(
                    db,
                    tid,
                    rc_short,
                    snap,
                    "shortlist",
                    short_inp,
                    core_candidates.trim_shortlist,
                    fields,
                )
                ok, res, meta = step_run("shortlist", prompt, [])
                if ok:
                    short_part, msgs = candidates.validate_shortlist(res, short_inp)
                else:
                    short_part, msgs = None, [f"shortlist step failed: {meta['kind']}"]
                for m in msgs:
                    log(f"{tid}: ranking {m}")
                if short_part is None:
                    short_part, msgs = core_candidates.fallback_shortlist(short_inp)
                    for m in msgs:
                        log(f"{tid}: ranking {m}")
            if pre.doc.get("candidates"):
                folds: dict[str, list[str]] = {}
                for f in bug_part.fold if bug_part is not None else []:
                    folds.setdefault(f["candidate"], []).append(f["bug"])
                final_inp = candidates.build_final_input(
                    s,
                    now,
                    covered,
                    folds,
                    rows=rows,
                    shortlist=short_part,
                    base=pre if short_part is not None else None,
                )
                prompt = _rank_prompt(
                    db, tid, rc, snap, "final", final_inp, candidates.trim_final, fields
                )
                ok, res, meta = step_run("final", prompt, final_inp.details)
                if ok:
                    final_part, msgs = candidates.validate_final(
                        res,
                        final_inp,
                        reserved=(
                            frozenset({core_candidates.SHORTLIST_REST})
                            if short_part is not None
                            else frozenset()
                        ),
                    )
                    for m in msgs:
                        log(f"{tid}: ranking {m}")
                else:
                    final_error = f"rank failed: {meta.get('result_error') or meta['kind']}"
    except _RankEnd:
        return
    ranking, msgs = candidates.combine(bug_part, final_part, short_part)
    for m in msgs:
        log(f"{tid}: ranking {m}")
    if ranking is None:
        st["history"].append("Rank failed: no valid batch")
        return _rank_fail(db, tid, final_error or "rank failed: no valid batch")
    for line in candidates.store(s, db, tid, ranking, now, core_candidates.bug_origins(bug_inp)):
        log(line)
    save_state(s)
    if C.candidates["autonomy"] >= 2:
        try:
            candidates.apply(
                s, candidates.auto_keys(ranking_repo(s).ranking()), stale=True, path="level 2"
            )
        except Exception as e:  # noqa: BLE001 - never fails the run
            log(f"candidates: level-2 apply failed: {type(e).__name__}")
        save_state(s)
    batches, proposals = len(ranking.batches), len(ranking.housekeeping)
    try:
        bd_close(db, tid, f"Ranked: {batches} batches, {proposals} housekeeping proposals")
    except (OSError, subprocess.SubprocessError, RuntimeError):
        return needs_human(db, tid, "rank stored, but closing the ranking ticket failed")
    candidates.put_ranking(s, ranking_repo(s).ranking().rank_closed())
    save_state(s)
    log(f"{tid}: rank done, {batches} batches, {proposals} proposals")
    first = safe(ranking.batches[0]["name"], 100) if ranking.batches else "none"
    notify_event(
        "ranking",
        f"{ticket_text(db, tid)} ranked: {batches} batches, first {first}",
        db=db,
        subject=f"{db}:{tid}",
    )
