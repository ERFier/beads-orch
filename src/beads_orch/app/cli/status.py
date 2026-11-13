"""The orch status commands (legacy-dissolution P2-13)."""

from __future__ import annotations

import json
import math
import os
import stat
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ... import __version__
from ...adapters import specs as adapters_specs
from ...adapters import strategies
from ...core import approval as core_approval
from ...core import dispatch
from ...core import text as core_text
from ...core.text import clean_reason, one_line
from ...platform import journal, progress
from ...platform.config import (
    AGENT_ANSWERERS,
    C,
    all_dbs,
    tool_model,
    tool_strategy,
)
from ...platform.util import parse_time
from ...services.admission import holds_gates
from ...services.readmodel import UNPLANNED, Need, ReadModel, RepoView
from ...store.state import (
    approval_of,
    dispatch_pause,
    load_state,
    pause_entries,
)
from .. import admission as _admission
from .. import dispatch as app_dispatch
from .. import readmodel as _read_model
from ..gitops import paths_text
from ..pipeline import run as pipeline_run
from .approve import _approved_text, _marker_text, _request_lines
from .common import _ACTIVITY_MAX_DEPTH, _LOG_TAIL, QUEUE_REASONS
from .pipeline import (
    _pl_text,
)
from .questions import _question_dicts, _triaged_answered


def _local_until(until) -> str:
    """`YYYY-MM-DD HH:MM (local)` or `orch unpause` for an open end."""
    if until is None:
        return "orch unpause"
    return f"{until.astimezone():%Y-%m-%d %H:%M} (local)"


def _drain_lines(s: dict, open_rows: Mapping[str, list[dict]]) -> list[str]:
    """The drain line of `orch status` (ADR-0138 Decision 8); nothing without a drain."""
    entry = _admission.drain_entry(s)
    if entry is None:
        return []
    since = parse_time(entry["since"])
    when = f"{since.astimezone():%Y-%m-%d %H:%M} (local)" if since else one_line(entry["since"], 32)
    done = entry.get("complete")
    if isinstance(done, str):
        t = parse_time(done)
        shown = f"{t.astimezone():%Y-%m-%d %H:%M} (local)" if t else one_line(done, 32)
        return [f"Drained since {shown}"]
    try:
        left = _admission.started_left(s, _admission.facts(s, datetime.now(UTC)), open_rows)
        count = str(left)
    except Exception:  # noqa: BLE001 - an unreadable repo shows the count as unknown
        count = "?"
    reason = clean_reason(entry["reason"])
    by = one_line(entry["by"], 64)
    return [
        f"Draining (set by {by} since {when}"
        + (f", {reason}" if reason else "")
        + f"): {count} started units left"
    ]


def _changes_lines(model: ReadModel) -> list[str]:
    """One line per change unit, sorted by state key (ADR-0019 Decision 6, REQ-619)."""
    rows = [(r, c) for r in model.repos for c in r.changes]
    lines = []
    for repo, c in sorted(rows, key=lambda rc: rc[1].key):
        branch = c.branch or "-"
        if c.state == UNPLANNED:
            lines.append(f"  {branch}  change {one_line(c.name, 80)}: not planned yet")
            continue
        parts = []
        n = len(c.open_members)
        if n:
            parts.append(f"{n} open ticket" + ("" if n == 1 else "s"))
        if c.not_started:
            # planned change: ensure_integration creates its branch with the first ticket
            parts.append("not started (branch created with the first ticket)")
        epic = next((t for t in repo.tickets if t.id == c.epic), None)
        if c.conflicts:
            text = f"held — base conflict in {paths_text(list(c.conflicts))}"
            if c.resolution:
                text += f"; resolving in {one_line(c.resolution, 80)}"
            parts.append(text)
        elif c.blocked_reason:
            parts.append(f"held — {c.blocked_reason}")
        elif c.merge_pending:
            if c.epic_approval is not None:
                parts.append(_marker_text(c.epic, c.epic_approval))
            elif epic is not None and "needs-human" in epic.labels:
                parts.append("held — needs human")
        text = "; ".join(parts)
        lines.append(
            f"  {branch}  change {c.name} (epic {one_line(c.epic, 80)})"
            + (f": {text}" if text else "")
        )
    return lines


def _inflight_lines(repo: RepoView, s: dict, questions: list[dict]) -> list[str]:
    """Sections for tickets in review and waiting in one repo (ADR-0021 Decision 5)."""
    db = repo.db

    def has(lb):
        return [t for t in repo.tickets if lb in t.labels]

    lines: list[str] = []
    in_review = [
        f"     {t.id} → review {', '.join(t.review) if t.review else '?'}"
        for t in has("awaiting-review")
    ]
    if in_review:
        lines += ["   In review:", *in_review]
    ready = has("ready-to-merge")
    if ready:
        lines.append("   Ready to merge: " + ", ".join(one_line(t.id, 80) for t in ready))
        for t in ready:
            if t.approval is not None:
                lines.append(f"     {one_line(t.id, 80)}: {_marker_text(t.id, t.approval)}")
        for t in ready:
            entry = t.approval.decision if t.approval is not None else None
            if entry and entry["human"] is True:
                lines.append(f"     {one_line(t.id, 80)}: {core_approval.decision_text(entry)}")
        for t in ready:
            ap = approval_of(s, db, t.id)
            if ap:
                lines.append(f"     {one_line(t.id, 80)}: {_approved_text(ap)}")
        for t in ready:
            for line in _request_lines(s, db, t.id):
                lines.append(f"     {one_line(t.id, 80)}:{line[2:]}")
    asks = [
        f"     {one_line(q['blocks'], 80)}: {q['id']} ({q.get('answerer', '?')}"
        f"{', answer agent' if q.get('answerer') in AGENT_ANSWERERS else ''}"
        f"{', asked for human' if q.get('triage_role') and q.get('answerer') != 'human' else ''}) "
        f"{one_line(q.get('question'), 80)}"
        for q in questions
        if q.get("db") == db and q.get("blocks") and not q.get("answer")
    ]
    if asks:
        lines += ["   Waiting for an answer:", *asks]
    waits = [f"     {t.id} → {t.wp_repo}" for t in has("awaiting-repo") if t.wp_repo]
    if waits:
        lines += ["   Waiting for a repo:", *waits]
    return lines


def _pipeline_lines(model: ReadModel) -> list[str]:
    """Pipeline, WIP and Expedited lines of `orch status`, from the read model."""
    wip = model.wip
    lines: list[str] = []
    if any(n for _, n, _ in model.stages) or wip.review or wip.queued:
        parts = [
            f"{name} {n}" + (f" (oldest {oldest})" if n else "") for name, n, oldest in model.stages
        ]
        lines.append("Pipeline: " + ", ".join(parts))
    for db in model.pipeline_repos:
        repo = model.repo(db)
        if repo is None or not (repo.holding or repo.waiting):
            continue
        name_of = {c.ref: c.slot_name for c in repo.changes}
        text = f"Changes in flight: {_pl_text(db, 80)} {len(repo.holding)}/{repo.slot_limit}"
        if repo.holding:
            text += " (" + ", ".join(_pl_text(name_of[r], 100) for r in repo.holding) + ")"
        if repo.waiting:
            text += "; waiting: " + ", ".join(_pl_text(name_of[r], 100) for r in repo.waiting)
        lines.append(text)
    if wip.review or wip.queued or wip.merging or wip.running_new:
        text = f"in review {wip.review}, queued for merge {wip.queued}"
        if wip.merging:
            text += f" (+{wip.merging} merging, not counted)"
        text += f", new running {wip.running_new}"
        if wip.limit == 0:
            text += " (no limit)"
        else:
            text += f", limit {wip.limit}"
            if wip.held:
                text += ": new work held"
        lines.append(text)
    shown = [f"{mid} ({n} open)" for mid, n in model.marks]
    if shown:
        lines.append("Expedited: " + ", ".join(shown))
        lines.append("expedite reorders only; other work still starts")
    return lines


def _stamp(ts) -> datetime:
    """The updated_at of a row as an aware datetime; unknown stamps sort as newest."""
    try:
        then = datetime.fromisoformat(str(ts).strip())
    except ValueError:
        return datetime.max.replace(tzinfo=UTC)
    return then if then.tzinfo else then.replace(tzinfo=UTC)


def _job_entries(s) -> list[tuple[str, dict]]:
    """The running jobs of `orch status`: the runs entries and the running marker."""
    from ...store import state

    entries = list(state.runs(s).items())
    marker = s.get("running")
    tids = {str(e["tid"]) for _, e in entries if e.get("tid")}
    if isinstance(marker, dict) and marker.get("tid"):
        if str(marker["tid"]) not in tids:
            entries.append(
                ("running", {**marker, "kind": marker.get("step") or "ticket", "step": None})
            )
    return entries


def _parked_rows(waiting: list[dict]) -> dict[str, dict]:
    """The pool.json rows of parked starts, by pool job id (a start of a merge has no ticket)."""
    out: dict[str, dict] = {}
    for r in waiting:
        job = r.get("job")
        if r.get("parked") is True and isinstance(job, str) and job:
            out[job] = r
    return out


def _parked_info(jid: str, parked: dict[str, dict]) -> dict | None:
    """What a parked job waits for and since when; None for a job that is not parked.

    A gate-capacity refusal reads `waiting for <kind> gate capacity`; any other admission
    reason (memory, a tool limit, a waiting slot) is shown as the reason itself.
    """
    row = parked.get(jid)
    if row is None:
        return None
    reason = one_line(row.get("reason"), 120)
    if holds_gates(reason):
        kind = one_line(row.get("work"), 40).removesuffix(" gate") or "gate"
        wait = f"waiting for {kind} gate capacity"
    else:
        wait = reason or "waiting"
    since = parse_time(row.get("parked_since"))
    if since is not None:
        try:
            since.astimezone()
        except (OverflowError, OSError, ValueError):
            since = None  # a boundary timestamp the local zone cannot show
    return {"wait": wait, "since": since}


def _job_snapshot(s) -> dict:
    """The job state of one `orch status` run: pool.json is read once, and the job rows and the
    queue are both derived from that read, so the counts and the marks cannot disagree."""
    from .. import pool

    waiting = pool.read_waiting(C.data / "pool.json")
    parked = _parked_rows(waiting)
    rows = [(jid, e, _parked_info(jid, parked)) for jid, e in _job_entries(s)]
    return {"rows": rows, "waiting": waiting}


def _job_counts(snap: dict) -> tuple[int, int]:
    """The jobs that take a slot and the parked ones, for the Jobs heading (from the snapshot)."""
    from .. import pool

    rows = snap["rows"]
    n_parked = sum(1 for _, _, info in rows if info is not None)
    counted = sum(
        1 for _, e, info in rows if info is None and e.get("kind") not in pool.SLOT_FREE_KINDS
    )
    return counted, n_parked


def _jobs_heading(act, counted: int, parked: int) -> str:
    """The Jobs heading: the jobs that count against max_parallel, and the parked ones."""
    return (
        f"Jobs ({counted} of max_parallel {act.max_parallel} counted, {parked} parked; "
        f"max_gates {act.max_gates}):"
    )


def _jobs_json(act, snap: dict) -> dict:
    """The Jobs block as one document: the limits, the counts and every job with `parked`."""
    counted, n_parked = _job_counts(snap)
    jobs = []
    for jid, e, info in snap["rows"]:
        since = info["since"] if info else None
        jobs.append(
            {
                "id": jid,
                "kind": e.get("kind"),
                "db": e.get("db"),
                "tid": e.get("tid"),
                "merging": e.get("merging"),
                "started": e.get("started"),
                "parked": info is not None,
                "parked_wait": info["wait"] if info else None,
                "parked_since": since.isoformat() if since else None,
            }
        )
    return {
        "max_parallel": act.max_parallel,
        "max_gates": act.max_gates,
        "counted": counted,
        "parked": n_parked,
        "jobs": jobs,
    }


def _job_lines(s, snap: dict) -> tuple[list[str], set[str]]:
    """The Jobs block body for `orch status` and the tickets those jobs own (read-only)."""
    entries = _job_entries(s)
    marker = s.get("running")
    tids = {str(e["tid"]) for _, e in entries if e.get("tid")}
    if isinstance(marker, dict) and marker.get("tid"):
        tids.add(str(marker["tid"]))
        if marker.get("merging"):
            tids.add(str(marker["merging"]))
    tids |= {str(e["merging"]) for _, e in entries if e.get("merging")}
    out = []
    for jid, e, info in snap["rows"]:
        branch = f"{e.get('db', '?')}/{e['branch']}" if e.get("branch") else None
        target = e.get("tid") or branch or e.get("db") or "?"
        who = ", ".join(one_line(e[k], 40) for k in ("role", "tool") if e.get(k))
        started = str(e.get("started") or "?")
        try:
            started = f"{datetime.fromisoformat(started):%H:%M}"
        except ValueError:
            pass
        line = f"  {one_line(jid, 40)} {one_line(e.get('kind') or '?', 20)} {one_line(target, 80)}"
        if who:
            line += f" ({who})"
        line += f" since {one_line(started, 32)}"
        where = [one_line(e[k], 80) for k in ("step", "what") if e.get(k)]
        if e.get("merging"):
            where.append(f"merging {one_line(e['merging'], 80)}")
        if info:
            since = f"{info['since'].astimezone():%H:%M}" if info["since"] else "?"
            where.append(f"parked: {info['wait']} since {since}")
        if where:
            line += ", " + ", ".join(where)
        out.append(line)
    waiting = snap["waiting"]
    if waiting:
        out.append("Waiting:")
    for w in waiting:
        line = (
            f"  {one_line(w.get('label'), 80)} {one_line(w.get('work'), 40)}: "
            f"{one_line(w.get('reason'), 120)}"
        )
        est = []
        for field, unit in (("mem_mb", "MB"), ("cores", "cores")):
            val = w.get(field)
            if isinstance(val, int | float) and not isinstance(val, bool):
                est.append(f"{one_line(format(val, 'g'), 20)} {unit}")
        if est:
            line += f" (est. {', '.join(est)})"
        out.append(line)
    return out, tids


def _refusal_line() -> str | None:
    """The loop's reason for not starting a dispatchable ticket (dispatch-refusal.json)."""
    from .. import pool

    row = pool.read_refusal(C.data / "dispatch-refusal.json")
    if row is None:
        return None
    who = one_line(row.get("ticket") or "a ticket", 80)
    return f"Not starting: {who} is dispatchable but refused: {one_line(row.get('reason'), 160)}"


def _merge_refusal_line() -> str | None:
    """The loop's reason for not starting a queued merge job (merge-refusal.json)."""
    from .. import pool

    row = pool.read_refusal(C.data / "merge-refusal.json")
    if row is None:
        return None
    where = f"{one_line(row.get('db') or '?', 160)} -> {one_line(row.get('target') or '?', 160)}"
    return f"Merge waiting: {where}: {one_line(row.get('reason'), 160)}"


def _activity_lines(now: datetime) -> list[str]:
    """Format the live activity file as printable status lines."""
    rows = progress.read_activity(C.data / "activity.json")
    if not rows:
        return []
    out = ["Activity:"]
    for row in rows:
        try:
            since_value = row.get("since")
            if not isinstance(since_value, str):
                continue
            since = datetime.fromisoformat(since_value)
            if since.tzinfo is None or since.utcoffset() is None:
                continue
            depth = row.get("depth")
            if (
                isinstance(depth, bool)
                or not isinstance(depth, int)
                or not 0 <= depth <= _ACTIVITY_MAX_DEPTH
            ):
                continue
            subject, what = one_line(row.get("subject")), one_line(row.get("what"))
            local_since = since.astimezone()
            elapsed = core_text.duration_text((now.astimezone() - local_since).total_seconds())
            line = (
                f"{' ' * (2 + 2 * depth)}{subject}: {what} since "
                f"{one_line(local_since.strftime('%H:%M'))} ({one_line(elapsed)})"
            )
            expect = row.get("expect_s")
            if (
                isinstance(expect, int | float)
                and not isinstance(expect, bool)
                and math.isfinite(expect)
            ):
                try:
                    expected_end = (
                        (since + timedelta(seconds=expect)).astimezone().strftime("%H:%M")
                    )
                    line += (
                        f", usually {one_line(core_text.duration_text(expect))}, "
                        f"expected end {one_line(expected_end)}"
                    )
                except (OverflowError, TypeError, ValueError):
                    line += ", no estimate"
            else:
                line += ", no estimate"
            out.append(line)
        except (OverflowError, TypeError, ValueError):
            continue
    return out if len(out) > 1 else []


def _schedule_limits():
    """The limits of the schedule that is active now (the defaults when it is unset or broken)."""
    from ...platform import schedule  # lazy, as in cmd_status

    try:
        st = schedule.load(schedule.settings_path())
    except schedule.ScheduleError:
        return schedule.Active()
    return schedule.active(st, schedule.now()) if st is not None else schedule.Active()


def cmd_status(a):
    from ..loop.recovery import _claimed_in_progress, _orphaned_in_progress

    s = load_state()
    if getattr(a, "json", False):
        print(json.dumps(_jobs_json(_schedule_limits(), _job_snapshot(s)), indent=2))
        return
    questions = _question_dicts()
    now = datetime.now(UTC)
    model = _read_model.build(s, Need.CLOSED | Need.FLOW)
    for repo in model.repos:
        db = repo.db

        def has(lb, repo=repo):
            return [t for t in repo.tickets if lb in t.labels]

        ready_items = has("ready-to-merge")
        need_approval = sum(1 for t in ready_items if t.approval and t.approval.needs_human)
        print(
            f"== {db}: {len(repo.tickets)} open, {len(ready_items)} ready to merge "
            f"({need_approval} need your approval), "
            f"{len(has('needs-human'))} need you, {len(has('human-task'))} human tasks, "
            f"{len(has('backlog'))} backlog"
        )
        # A ticket with both labels (a pipeline hold) is listed once; counts stay per label.
        listed: set[str] = set()
        for t in has("needs-human") + has("human-task"):
            if t.id in listed:
                continue
            listed.add(t.id)
            print(f"   {t.id}: {one_line(t.title, 80)}")
        if repo.closed:
            print("   Closed with unmerged work:")
            for c in repo.closed:
                print(f"     {c.id}: {one_line(c.title, 80)}")
        for line in _inflight_lines(repo, s, questions):
            print(line)
        open_ids = {t.id for t in repo.tickets}
        done = [
            f"     {one_line(q['blocks'], 80)}: {one_line(q.get('id'), 80)} "
            f"({one_line(q.get('answered_by'), 64)}"
            + (f", repeats {one_line(q['reused_from'], 80)}" if q.get("reused_from") else "")
            + f") {one_line(q.get('question'), 80)} → {one_line(q.get('answer'), 120)}"
            for q in _triaged_answered(questions)
            if q.get("db") == db and isinstance(q.get("blocks"), str) and q["blocks"] in open_ids
        ]
        if done:
            print("   Answered without you:")
            for line in done:
                print(line)
    for line in _pipeline_lines(model):
        print(line)
    for kind, db, mark in pipeline_run.restart_pending(s):
        print(f"{kind.prefix} " + pipeline_run.restart_pending_text(db, mark, __version__))
    open_h = [q for q in questions if not q.get("answer") and q.get("answerer") == "human"]
    print(f"Open questions for you: {len(open_h)}")
    snap = _job_snapshot(s)
    job_lines, job_tids = _job_lines(s, snap)
    orphans = _orphaned_in_progress(skip_tid=job_tids, open_by_db=model.open_rows)
    if orphans:
        print("Possibly orphaned in_progress:")
        for odb, otid in orphans:
            print(f"   {otid} ({odb})")
    from ...platform.instance import known_instance_id

    foreign = [
        (db, i, who)
        for db, i, who in _claimed_in_progress(model.open_rows)
        if who != known_instance_id()
    ]
    for db, i, who in foreign:
        print(f"Claimed by another orch instance {who}: {i['id']} ({db})")
    active = [(p, e) for p, e in sorted(pause_entries(s, datetime.now(UTC)).items()) if e["active"]]
    for line in _drain_lines(s, model.open_rows):
        print(line)
    dp = dispatch_pause(s, datetime.now(UTC))
    if dp is not None and dp["active"]:
        reason = clean_reason(dp["reason"])
        print(
            f"Dispatch paused by {one_line(dp['by'], 64)} since {one_line(dp['since'], 32)} "
            f"until {_local_until(dp['until'])}" + (f": {reason}" if reason else "")
        )
    if C.tools:
        paused = {p for p, _ in active}
        print("Tools:")
        for name in C.tools:
            provider = strategies.provider_of(name)
            cols = [
                name,
                tool_strategy(name),
                provider,
                strategies.family_of(name) or "-",
                tool_model(name) or "-",
            ]
            if provider in paused:
                cols.append("paused")
            print("  " + "  ".join(cols))
    if active:
        print("Paused providers:")
        for provider, e in active:
            if e["cls"] == "manual":
                print(
                    f"  {one_line(provider, 64)}  manual  until {_local_until(e['until'])}  "
                    f"set by {one_line(e['by'], 64)} since {one_line(e['since'], 32)}"
                )
                reason = clean_reason(e["detail"])
                if reason:
                    print(f"  {reason}")
                continue
            print(
                f"  {one_line(provider, 64)}  {one_line(e['cls'], 64)}  until "
                f"{e['until'].astimezone():%Y-%m-%d %H:%M} (local)  {clean_reason(e['detail'])}"
            )
    from ...platform import (
        schedule,  # lazy: agentcli imports cli and must not load schedule (REQ-255)
    )

    path = schedule.settings_path()
    act = schedule.Active()
    try:
        st = schedule.load(path)
    except schedule.ScheduleError as e:
        print("\n".join(schedule.describe(None, act, path=path, error=str(e))))
    else:
        act = schedule.active(st, schedule.now()) if st is not None else schedule.Active()
        print("\n".join(schedule.describe(st, act, path=path)))
        if "merges" in act.hold:
            print("  merges held by schedule")
    has_jobs = bool(job_lines) and (job_lines[0] != "Waiting:")
    if has_jobs:
        counted, n_parked = _job_counts(snap)
        print(_jobs_heading(act, counted, n_parked))
    else:
        print("Jobs: none")
    if job_lines:
        print("\n".join(job_lines))
    for refusal in (_refusal_line(), _merge_refusal_line()):
        if refusal:
            print(refusal)
    activity_lines = _activity_lines(now)
    if activity_lines:
        print("\n".join(activity_lines))
    changes = _changes_lines(model)
    if changes:
        print("Changes:")
        print("\n".join(changes))


def _print_log(path_str: object) -> None:
    """Print a run's log under C.logs only: regular file, tail of 5 MiB, no terminal escapes."""
    if not isinstance(path_str, str) or not path_str:
        print("Log not available (no log recorded).")
        return
    try:
        p = Path(path_str).resolve()
        inside = p.is_relative_to(C.logs.resolve())
    except (OSError, ValueError, RuntimeError):
        print("Log not available (unreadable path).")
        return
    if not inside:
        print("Log not available (outside the logs directory).")
        return
    try:
        fd = os.open(p, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        print("Log not available (cannot be opened).")
        return
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            print("Log not available (not a regular file).")
            return
        truncated = st.st_size > _LOG_TAIL
        if truncated:
            os.lseek(fd, st.st_size - _LOG_TAIL, os.SEEK_SET)
        chunks, left = [], _LOG_TAIL
        while left > 0:
            b = os.read(fd, min(left, 1 << 20))
            if not b:
                break
            chunks.append(b)
            left -= len(b)
    except OSError:
        print("Log not available (cannot be read).")
        return
    finally:
        os.close(fd)
    text = b"".join(chunks).decode("utf-8", errors="replace")
    text = "".join(c if c.isprintable() or c in "\n\t" else "?" for c in text)
    if truncated:
        print("(log truncated to the last 5 MiB)")
    print(text, end="" if text.endswith("\n") or not text else "\n")


def _journal_row(e: dict, n: int | None) -> tuple[str, str, str, str, str]:
    def s(key: str) -> str | None:
        v = e.get(key)
        return v if isinstance(v, str) and v else None

    t = parse_time(e.get("start") or e.get("at"))
    start = f"{t.astimezone():%Y-%m-%d %H:%M:%S}" if t else "-"
    d = e.get("duration_s")
    dur = (
        d
        if type(d) in (int, float) and d == d and abs(d) != float("inf")  # type: ignore[arg-type]
        else None
    )
    if e.get("type") == "gate_discarded":
        what = f"gate discarded ({s('target') or '?'} moved)"
        outcome = "moved"
    elif e.get("type") == "gate":
        stage = s("stage")
        what = "rerun gate" if stage == "rerun" else f"{stage or '?'} gate"
        outcome = (s("outcome") or "-") + (" flaky" if e.get("flaky") is True else "")
    else:
        what = f"{s('kind') or '?'} {s('tool') or '?'}" + (
            " (rerun)" if e.get("rerun") is True else ""
        )
        outcome = s("status") or s("class") or "-"
    cells = (str(n) if n else "-", start, what, core_text.duration_text(dur), outcome)
    return tuple(one_line(c, 200) for c in cells)  # type: ignore[return-value]


def _journal_table(rows: Sequence[tuple[str, ...]]) -> list[str]:
    head = ("#", "start", "what", "duration", "outcome")
    allrows = [head, *rows]
    w = [max(len(r[i]) for r in allrows) for i in range(5)]
    return [
        "  ".join(c.ljust(w[i]) if i < 4 else c for i, c in enumerate(r)).rstrip() for r in allrows
    ]


def _queue_detail(reason: str, detail: str) -> str:
    """One detail text; lists are cleaned id by id so a long list is not cut (RV8)."""
    if reason in ("sub-tickets", "label", "blocked", "ancestor-running"):
        return ", ".join(one_line(x, 200) for x in detail.split(", "))
    return one_line(detail, 400)


def _queue_reason_text(reason: str, detail: str) -> str:
    text = _queue_detail(reason, detail)
    if reason in ("wip", "drain"):
        return text if reason == "wip" else "drain"
    if reason == "change-slot" and text.startswith(QUEUE_REASONS[reason]):
        return text
    if reason == "in-progress":
        return "in progress" + (f" (job {text})" if text else "")
    if reason == "question":
        return f"waiting for an answer {text}"
    if reason == "blocked":
        return f"blocked by {text}"
    if reason == "not-ready":
        return "not ready in Beads"
    return f"{QUEUE_REASONS[reason]}: {text}" if text else QUEUE_REASONS[reason]


def cmd_queue(a):
    """Print the dispatch order and, with --all, why other tickets wait; writes nothing."""
    from ...platform import (
        schedule,  # lazy: agentcli imports cli and must not load schedule (REQ-255)
    )
    from ..loop.order import _until_text

    if a.repo is not None and a.repo not in C.repos:
        print(
            f"queue: unknown repo {one_line(a.repo, 64)!r}; repos: "
            + ", ".join(one_line(d, 64) for d in all_dbs()),
            file=sys.stderr,
        )
        return 2
    s = load_state()
    now = datetime.now(UTC)
    need = Need.TOOLS | (Need.WAITING if a.all else Need.NONE)
    model = _read_model.build(s, need, repo=a.repo)
    dp = dispatch_pause(s, now)
    dp = dp if dp is not None and dp["active"] else None
    held_by_schedule = False
    try:
        st = schedule.load(schedule.settings_path())
        held_by_schedule = st is not None and "tickets" in schedule.active(st, schedule.now()).hold
    except schedule.ScheduleError:
        pass
    marks: list[dict] = s["expedited"] if isinstance(s.get("expedited"), list) else []
    out_repos = []
    for repo in model.repos:
        db = repo.db
        by_id = {t.id: t for t in repo.tickets}
        rows = {str(x.get("id")): x for x in model.open_rows.get(db, [])}
        nexts = []
        for tid in repo.order:
            t = by_id[tid]
            ref = adapters_specs.spec_ref(rows[tid], db) if tid in rows else None
            cand = dispatch.Candidate(db, {"id": tid}, t.role, "", 0, ref.key if ref else None)
            rank = app_dispatch.expedite_rank(cand, marks, s)
            nexts.append(
                {
                    "id": tid,
                    "role": t.role,
                    "tool": t.tool,
                    "stage": t.stage,
                    "expedited": marks[rank]["id"] if rank < len(marks) else None,
                    "position": t.position,
                }
            )
        waiting = []
        if a.all:
            waiting = [
                (t.id, t.role, t.waiting.code, t.waiting.detail)
                for t in repo.tickets
                if t.waiting is not None
            ]
        out_repos.append((db, nexts, waiting))
    if a.json:
        doc = {
            "v": 1,
            "held": (
                {
                    "by": dp["by"],
                    "until": dp["until"].isoformat() if dp["until"] else None,
                    "reason": dp["reason"],
                }
                if dp
                else {"schedule": "tickets"}
                if held_by_schedule
                else None
            ),
            "repos": [
                {
                    "repo": db,
                    "next": [{**n, "expedited": n["expedited"] is not None} for n in nexts],
                    "waiting": [
                        {"id": t, "role": r, "reason": why, "detail": d} for t, r, why, d in waiting
                    ],
                }
                for db, nexts, waiting in out_repos
            ],
        }
        print(json.dumps(doc))
        return 0
    if dp:
        print(
            f"dispatch paused by {one_line(dp['by'], 64)} until {_until_text(dp['until'])}: "
            "nothing starts"
        )
    if held_by_schedule:
        print("tickets held by schedule: nothing starts")
    for db, nexts, waiting in out_repos:
        print(f"== {one_line(db, 64)}")
        for n, x in enumerate(nexts, 1):
            reasons = []
            if x["expedited"] is not None:
                reasons.append(f"expedited {one_line(x['expedited'], 80)}")
            reasons += [f"stage {x['stage']}", f"bd ready #{x['position']}"]
            print(
                f"{n}. {one_line(x['id'], 80)} {one_line(x['role'], 64)} "
                f"{one_line(x['tool'], 64)}: {', '.join(reasons)}"
            )
        if not nexts:
            print("nothing to start")
        if a.all:
            for refusal in (_refusal_line(), _merge_refusal_line()):
                if refusal:
                    print(refusal)
            print("Waiting:")
            for wid, wrole, why, d in waiting:
                print(f"  {one_line(wid, 80)} {one_line(wrole, 64)}: {_queue_reason_text(why, d)}")
    return 0


def cmd_logs(a):
    if not journal.enabled():
        print("The run journal is off ([general] journal = false).")
        return
    jp = journal.path()
    if not jp.exists():
        print(f"No run journal yet ({one_line(str(jp), 4096)}).")
        return
    if a.repo is not None and a.repo not in C.repos:
        print(f"Unknown repo {one_line(a.repo, 200)!r}.")
        raise SystemExit(1)
    tname = one_line(a.ticket, 200)
    hits = [
        e
        for e in journal.read(jp)
        if e.get("ticket") == a.ticket and (a.repo is None or e.get("repo") == a.repo)
    ]
    if not hits:
        print(f"No journaled runs for {tname}.")
        raise SystemExit(1)
    far = datetime.max.replace(tzinfo=UTC)
    hits.sort(key=lambda e: parse_time(e.get("start")) or far)
    entries: list[tuple[int | None, dict]] = []
    n = 0
    for e in hits:
        if e.get("type") == "agent":
            n += 1
            entries.append((n, e))
        else:
            entries.append((None, e))
    rows = [_journal_row(e, i) for i, e in entries]
    if a.last or a.run is not None:
        if n == 0:
            print(f"{tname} has no agent runs.")
            raise SystemExit(1)
        want = n if a.last else a.run
        if not 1 <= want <= n:
            print(f"Run {want} not found; {tname} has runs 1–{n}.")
            raise SystemExit(1)
        idx = next(k for k, (i, _) in enumerate(entries) if i == want)
        e = entries[idx][1]
        print("\n".join(_journal_table([rows[idx]])))
        print()
        _print_log(e.get("log"))
        tr = e.get("transcript")
        if isinstance(tr, str) and tr:
            print(f"Transcript: {one_line(tr, 4096)}")
        else:
            print("Transcript: none recorded")
        return
    print("\n".join(_journal_table(rows)))
