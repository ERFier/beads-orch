"""The orch pipeline commands (legacy-dissolution P2-13)."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime

from ...adapters.beads.bd import (
    RELEASE_AFTER_KEY,
    issue,
    metadata_support,
    read_back_metadata,
    set_metadata,
    unset_metadata,
)
from ...core import approval as core_approval
from ...core import candidates as core_candidates
from ...core.text import one_line
from ...core.units import RunRequest
from ...platform.config import (
    C,
    all_dbs,
)
from ...services.admission import rank_key
from ...store.ranking import ranking as ranking_repo
from ...store.ranking import thaw
from ...store.runs import runs as run_repo
from ...store.runs import stored as run_stored
from ...store.state import (
    load_state,
    run_dbs,
    save_state,
)
from .. import admission as _admission
from .. import candidates
from ..pipeline import run as pipeline
from ..readmodel import find_db
from .common import _PL_REQ_KEYS, _RL_REQ_KEYS
from .control import _check_ticket_id


def _pl_text(x: object, n: int = 300) -> str:
    """Untrusted state text for the terminal (REQ-159 (d))."""
    return one_line(core_approval.clean(str(x)), n)


def _pl_when(raw: object) -> str:
    try:
        return datetime.fromisoformat(str(raw)).astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return _pl_text(raw, 40)


def _pl_status(e: dict, i: int) -> str | None:
    if e["run"] is None or e["state"] == "done":
        return None
    if i < e["index"]:
        return "done"
    return e["state"] if i == e["index"] else None


def _run_view(s, db: str, kind: str = "pipeline") -> dict:
    """The run record of `db` in its stored form, for the tables and the JSON."""
    return run_stored(run_repo(s).run("release" if kind == "release" else "pipeline", db))


def _requests_of(s, kind: str, db: str, keys: tuple[str, ...]) -> list[dict]:
    """The requests of `db` as shown: each key as a string, else None (key order)."""
    out = []
    for r in run_repo(s).requests("release" if kind == "release" else "pipeline", db):
        if r.db == db:
            out.append({x: getattr(r, x) or None for x in keys})
    return out


def _pl_requests(s, db: str) -> list[dict]:
    return _requests_of(s, "pipeline", db, _PL_REQ_KEYS)


def _pl_info(e: dict, step: str, status: str | None) -> str:
    if status == "held":
        h = e["hold"]
        if h and e["close_check"] and e["close_check"]["state"] == "unconfirmed":
            return _pl_text(e["message"])
        if h:
            return (
                f"{_pl_text(h['reason'])} → ticket {h['ticket']}"
                if h["ticket"]
                else (_pl_text(h["reason"]))
            )
        return _pl_text(e["message"])
    p = e["proposal"]
    if step == "propose" and p and status in ("done", "running", "waiting"):
        return f"{p['ticket']} (batch {_pl_text(e['batch'] or '?', 40)})"
    if step == "release" and status == "done" and (e["tag"] or e["version"]):
        return _pl_text(e["tag"] or e["version"], 40)
    if step == "plan" and status == "done" and e["plan"]:
        return _pl_text(e["plan"], 80)
    if status in ("running", "waiting") and (e["ticket"] or e["message"]):
        return ": ".join(x for x in (e["ticket"], _pl_text(e["message"])) if x)
    return ""


def _pl_next(s, db: str, e: dict) -> tuple[str | None, str]:
    autonomy = C.candidates["autonomy"]
    name, _ = pipeline.next_batch(s, db, run_repo(s).run("pipeline", db), live=False)
    if name:
        why = (
            "chosen with orch pipeline start"
            if e["batch"]
            else ("autonomy 3: the top batch of the ranking")
        )
        return name, f"{_pl_text(name, 40)} ({why})"
    if autonomy != 3:
        return None, f"chosen with orch pipeline start <batch> (autonomy {autonomy})"
    return None, "none in the ranking"


def _pl_table(s, db: str, configured: bool) -> list[str]:
    e = _run_view(s, db)
    d = _pl_text(db, 80)
    if not configured:
        return [f"Pipeline of {d}: not configured"]
    steps = e["steps"] if e["run"] and e["state"] != "done" else C.pipelines[db]["steps"]
    if not e["run"]:
        head = f"Pipeline of {d}: no run yet"
    elif e["state"] == "done":
        head = f"Pipeline of {d}: last run {_pl_text(e['run'], 20)} finished"
    elif e["early"]:
        head = (
            f"Pipeline of {d}: run {_pl_text(e['run'], 20)} for a free slot, "
            f"started {_pl_when(e['started'])}"
        )
    else:
        what = (
            f"change {_pl_text(e['name'] or e['change'], 80)}"
            if e["change"]
            else ("orch pipeline start")
        )
        head = (
            f"Pipeline of {d}: run {_pl_text(e['run'], 20)} for {what}, "
            f"started {_pl_when(e['started'])}"
        )
    if e["paused"]:
        head += " (paused)"
    lines = [head]
    for i, step in enumerate(steps):
        status = _pl_status(e, i)
        row = f"  {i + 1:<3}{_pl_text(step, 60):<19}{status or '':<10}{_pl_info(e, step, status)}"
        lines.append(row.rstrip())
        if status == "held":
            h = e["hold"]
            tid = h["ticket"] if h and h["ticket"] else "its hold ticket"
            lines.append(
                f"  Retry: close {tid} or orch pipeline resume --repo {d}; "
                f"continue: orch pipeline skip {_pl_text(step, 60)} --repo {d}"
            )
    slot_repo = _admission.slot_repo(s, db)
    flying = slot_repo.units
    if flying:
        maximum = slot_repo.limit
        shown_changes = ", ".join(
            f"{_pl_text(u.name, 100)} ("
            + {
                "change": f"plan {_pl_text(u.plan or '', 80)}",
                "bugs": "bug batch",
                "replan": "mini change",
            }[_admission.kind_word(u.kind)]
            + ")"
            for u in flying
        )
        lines.append(f"In flight ({len(flying)} of {maximum}): {shown_changes}")
    queue = sorted(slot_repo.waiting, key=_slot_rank)
    if queue:
        lines.append("Waiting for a slot: " + ", ".join(_pl_text(u.name, 100) for u in queue))
    for x in e["parked"]:
        shown_ticket = _pl_text(x["proposal"]["ticket"], 80)
        lines.append(f"parked: {_pl_text(x['batch'], 100)} ({shown_ticket})")
    if "propose" in steps:
        lines.append("Next batch: " + _pl_next(s, db, e)[1])
    lines.append("Last tick: " + (_pl_when(e["ticked"]) if e["ticked"] else "never"))
    if e["queue"]:
        queued = ", ".join(_pl_text(q, 120) for q in e["queue"])
        lines.append(f"Queued changes: {queued}")
    reqs = _pl_requests(s, db)
    if reqs:
        shown = []
        for r in reqs:
            word = " ".join(_pl_text(x, 40) for x in (r["action"], r["batch"], r["step"]) if x)
            shown.append(f"{word} ({_pl_when(r['at'])})")
        lines.append("Requests: " + ", ".join(shown))
    return lines


def _slot_rank(u):
    return rank_key(u.priority, u.since, u.key)


def _pl_json(s, db: str, configured: bool) -> dict:
    e = _run_view(s, db)
    slot_repo = _admission.slot_repo(s, db)
    steps = (
        e["steps"]
        if e["run"] and e["state"] != "done"
        else (C.pipelines[db]["steps"] if configured else [])
    )
    nxt = (
        pipeline.next_batch(s, db, run_repo(s).run("pipeline", db), live=False)[0]
        if configured
        else None
    )
    keys = ("run", "change", "name", "started", "state", "paused", "index")
    return {
        "db": db,
        "configured": configured,
        **{k: e[k] for k in keys},
        "early": e["early"],
        "max_changes": slot_repo.limit,
        "in_flight": [
            {
                **next((x for x in e["in_flight"] if x["key"] == u.key), {}),
                "name": u.name,
                "key": u.key,
                "kind": _admission.kind_word(u.kind),
            }
            for u in slot_repo.units
        ],
        "slot_waiting": [
            {
                "key": u.key,
                "name": u.name,
                "kind": _admission.kind_word(u.kind),
                "priority": u.priority,
                "since": u.since,
            }
            for u in sorted(slot_repo.waiting, key=_slot_rank)
        ],
        "parked": [
            {
                "batch": x["batch"],
                "proposal": x["proposal"]["ticket"],
                "change_ticket": x["change_ticket"],
                "run": x["run"],
                "at": x["at"],
            }
            for x in e["parked"]
        ],
        "steps": [{"name": n, "status": _pl_status(e, i)} for i, n in enumerate(steps)],
        **{k: e[k] for k in ("ticket", "hold", "batch", "proposal", "plan", "version", "tag")},
        "next_batch": nxt,
        "last_tick": e["ticked"],
        "queue": e["queue"],
        "requests": _pl_requests(s, db),
    }


def _pipeline_show(a) -> int:
    s = load_state()
    extra = run_dbs(s)
    rows = [(db, db in C.pipelines) for db in all_dbs() if db in C.pipelines]
    rows += [(db, False) for db in extra if db not in C.pipelines]
    if a.json:
        doc = {
            "v": 1,
            "autonomy": C.candidates["autonomy"],
            "repos": [_pl_json(s, db, ok) for db, ok in rows],
        }
        print(json.dumps(doc))
    elif rows:
        print("\n".join("\n".join(_pl_table(s, db, ok)) for db, ok in rows))
    else:
        print("No repo has a pipeline ([repos.<db>.pipeline]).")
    return 0


def _pipeline_repo(a, s) -> tuple[str | None, int]:
    """The repo a writing action is for, or (None, exit code) after printing why."""
    action = a.action
    pipes = [db for db in all_dbs() if db in C.pipelines]
    if a.repo:
        if a.repo not in C.pipelines:
            print(
                f"orch pipeline: {_pl_text(a.repo, 80)} has no pipeline "
                f"([repos.{_pl_text(a.repo, 80)}.pipeline])",
                file=sys.stderr,
            )
            return None, 1
        return a.repo, 0
    if action == "start":
        rec = ranking_repo(s).ranking()
        batch = next(b for b in thaw(rec.batches) if b["name"] == a.batch)
        where = rec.where
        dbs = {where.get(tid) for tid in batch["candidates"]}
        db = next(iter(dbs)) if len(dbs) == 1 else None
        if db in C.pipelines and "propose" in C.pipelines[db]["steps"]:
            return db, 0
        print(
            f"orch pipeline start: batch {a.batch} has candidates in several repos or in none "
            "with a pipeline; pass --repo",
            file=sys.stderr,
        )
        return None, 1
    if len(pipes) == 1:
        return pipes[0], 0
    if pipes:
        print(
            f"orch pipeline {action}: several repos have a pipeline; pass --repo", file=sys.stderr
        )
        return None, 2
    print(f"orch pipeline {action}: no repo has a pipeline", file=sys.stderr)
    return None, 1


def _pipeline_refusal(a, s, db: str) -> str | None:
    """Why the request cannot work (the table's checks `tick` repeats), or None."""
    e = _run_view(s, db)
    if a.action == "start" and "propose" not in C.pipelines[db]["steps"]:
        return f"orch pipeline start: the pipeline of {_pl_text(db, 80)} has no propose step"
    confirming = (e["close_check"] or {}).get("state") == "unconfirmed"
    if a.action == "resume" and not (e["paused"] or e["state"] == "held" or confirming):
        return (
            f"orch pipeline resume: the pipeline of {_pl_text(db, 80)} is neither paused nor held"
        )
    if a.action == "skip":
        active = e["state"] != "done"
        cur = e["steps"][e["index"]] if active and e["index"] < len(e["steps"]) else None
        if a.step != cur:
            return (
                f"orch pipeline skip: the pipeline of {_pl_text(db, 80)} is at "
                f"{_pl_text(cur or 'no step', 60)}, not {_pl_text(a.step, 60)}"
            )
        p = e["proposal"]
        if a.step in ("propose", "approve-proposal") and p:
            # A closed, unmerged proposal of `propose` may be skipped (beads-orch-bi35j).
            if a.step == "approve-proposal" or not pipeline.proposal_closed(db, p):
                return f"orch pipeline skip: close proposal {p['ticket']} first"
    return None


def _pipeline_write(a) -> int:
    s = load_state()
    if a.action == "start":
        names = {b["name"] for b in thaw(ranking_repo(s).ranking().batches)}
        if not (core_candidates.NAME_RE.fullmatch(a.batch) and a.batch in names):
            print(
                f"orch pipeline start: no batch {_pl_text(a.batch, 80)} in the current ranking",
                file=sys.stderr,
            )
            return 1
    db, code = _pipeline_repo(a, s)
    if db is None:
        return code
    why = _pipeline_refusal(a, s, db)
    if why:
        print(why, file=sys.stderr)
        return 1
    now = datetime.now(UTC)
    run_repo(s).add_request(
        "pipeline",
        RunRequest(
            "",
            db,
            a.action,
            candidates.iso(now),
            batch=a.batch if a.action == "start" else None,
            step=a.step if a.action == "skip" else None,
        ),
    )
    save_state(s)
    print(
        f"Requested {a.action} for the pipeline of {_pl_text(db, 80)}; "
        "orch run applies it at its next pass."
    )
    return 0


def cmd_pipeline(a) -> None:
    """Show the pipelines, or write one request; a failure raises SystemExit."""
    code = _pipeline_show(a) if a.action is None else _pipeline_write(a)
    if code:
        raise SystemExit(code)


def _rl_json(s, db: str) -> dict:
    e = _run_view(s, db, "release")
    active = bool(e["run"]) and e["state"] != "done"
    step = e["steps"][e["index"]] if active and e["index"] < len(e["steps"]) else None
    return {
        "db": db,
        "run": e["run"] if active else None,
        "by": e["by"] if active else [],
        "step": step,
        "state": e["state"] if active else None,
        "since": e["since"] if active else None,
        "paused": e["paused"],
        "hold": e["hold"],
        "pending": e["pending"],
        "last": e["last"],
        "requests": _rl_requests(s, db),
    }


def _rl_requests(s, db: str) -> list[dict]:
    return _requests_of(s, "release", db, _RL_REQ_KEYS)


def _rl_table(s, db: str) -> list[str]:
    d = _pl_text(db, 80)
    j = _rl_json(s, db)
    if j["run"]:
        by = ", ".join(_pl_text(x, 100) for x in j["by"]) or pipeline.RELEASE_START_SOURCE
        head = f"Release pipeline of {d}: run {_pl_text(j['run'], 20)} by {by}"
        if j["paused"]:
            head += " (paused)"
        lines = [
            head,
            f"  step {_pl_text(j['step'] or 'none', 60)}, {j['state']}"
            f" since {_pl_when(j['since'])}",
        ]
    else:
        lines = [f"Release pipeline of {d}: no run" + (" (paused)" if j["paused"] else "")]
    h = j["hold"]
    if h:
        lines.append(
            f"  Hold: {_pl_text(h['reason'])}" + (f" → ticket {h['ticket']}" if h["ticket"] else "")
        )
    p = j["pending"]
    if p:
        by = ", ".join(_pl_text(x, 100) for x in p["by"])
        lines.append(f"  Pending: by {by}, since {_pl_when(p['at'])}")
    else:
        lines.append("  Pending: none")
    last = j["last"]
    if last and last.get("tag"):
        lines.append(
            f"  Last: {_pl_text(last.get('version'), 40)} (tag {_pl_text(last['tag'], 40)})"
        )
    else:
        lines.append("  Last: none")
    reqs = j["requests"]
    if reqs:
        shown = [
            f"{' '.join(_pl_text(x, 40) for x in (r['action'], r['step']) if x)}"
            f" ({_pl_when(r['at'])})"
            for r in reqs
        ]
        lines.append("  Requests: " + ", ".join(shown))
    return lines


def _release_dbs() -> list[str]:
    return [db for db in all_dbs() if db in getattr(C, "releases", {})]


def _release_show(a) -> int:
    s = load_state()
    dbs = _release_dbs()
    if a.repo is not None:
        dbs = [db for db in dbs if db == a.repo]
    if a.json:
        print(json.dumps({"v": 1, "repos": [_rl_json(s, db) for db in dbs]}))
    elif dbs:
        print("\n".join("\n".join(_rl_table(s, db)) for db in dbs))
    else:
        print("No repo has a release pipeline ([repos.<db>.release]).")
    return 0


def _release_repo(a) -> tuple[str | None, int]:
    action = a.action
    dbs = _release_dbs()
    if a.repo:
        if a.repo not in dbs:
            print(
                f"orch release {action}: {_pl_text(a.repo, 80)} has no release pipeline "
                f"([repos.{_pl_text(a.repo, 80)}.release])",
                file=sys.stderr,
            )
            return None, 1
        return a.repo, 0
    if len(dbs) == 1:
        return dbs[0], 0
    if dbs:
        print(
            f"orch release {action}: several repos have a release pipeline; pass --repo",
            file=sys.stderr,
        )
        return None, 2
    print(f"orch release {action}: no repo has a release pipeline", file=sys.stderr)
    return None, 1


def _release_refusal(a, s, db: str) -> str | None:
    e = _run_view(s, db, "release")
    name = _pl_text(db, 80)
    if a.action == "resume" and not (e["paused"] or e["state"] == "held"):
        return f"orch release resume: the release pipeline of {name} is neither paused nor held"
    if a.action == "skip":
        active = e["state"] != "done"
        cur = e["steps"][e["index"]] if active and e["index"] < len(e["steps"]) else None
        if a.step != cur:
            return (
                f"orch release skip: the release pipeline of {name} is at "
                f"{_pl_text(cur or 'no step', 60)}, not {_pl_text(a.step, 60)}"
            )
    return None


def _release_write(a) -> int:
    s = load_state()
    db, code = _release_repo(a)
    if db is None:
        return code
    why = _release_refusal(a, s, db)
    if why:
        print(why, file=sys.stderr)
        return 1
    now = datetime.now(UTC)
    run_repo(s).add_request(
        "release",
        RunRequest(
            "", db, a.action, candidates.iso(now), step=a.step if a.action == "skip" else None
        ),
    )
    save_state(s)
    print(
        f"Requested {a.action} for the release pipeline of {_pl_text(db, 80)}; "
        "orch run applies it at its next pass."
    )
    return 0


def _release_after(a) -> int:
    """Set or remove `release_after_merge` on a ticket (ADR-0103 Decision 6)."""
    tid = a.id
    _check_ticket_id(tid)
    db = a.repo or find_db(tid, load_state())
    if db is None:
        print(f"orch release after: ticket {tid} is in no repo of this workspace", file=sys.stderr)
        return 1
    if db not in getattr(C, "releases", {}):
        print(
            f"orch release after: {_pl_text(db, 80)} has no release pipeline "
            f"([repos.{_pl_text(db, 80)}.release])",
            file=sys.stderr,
        )
        return 1
    try:
        i = issue(db, tid)
    except (OSError, subprocess.SubprocessError, RuntimeError) as ex:
        print(f"orch release after: cannot read {tid}: {type(ex).__name__}", file=sys.stderr)
        return 1
    if not i:
        print(f"orch release after: ticket {tid} is not in {_pl_text(db, 80)}", file=sys.stderr)
        return 1
    if i.get("status") == "closed":
        print(f"orch release after: {tid} is closed; use orch release start", file=sys.stderr)
        return 1
    if not metadata_support(db):
        print(
            f"orch release after: bd of {_pl_text(db, 80)} has no issue metadata; "
            "use orch release start",
            file=sys.stderr,
        )
        return 1
    try:
        if a.off:
            unset_metadata(db, tid, RELEASE_AFTER_KEY)
        else:
            set_metadata(db, tid, RELEASE_AFTER_KEY, "true")
    except (OSError, subprocess.SubprocessError, RuntimeError, ValueError) as ex:
        print(f"orch release after: bd failed: {type(ex).__name__}", file=sys.stderr)
        return 1
    stored = read_back_metadata(db, tid, RELEASE_AFTER_KEY, "true")
    if stored == a.off:
        print(f"orch release after: {tid} did not read back as expected", file=sys.stderr)
        return 1
    if a.off:
        print(f"{tid}: release after merge removed")
    elif "openspec-candidate" in (i.get("labels") or []):
        print(f"{tid}: a release starts after the change that takes it merges")
    else:
        print(f"{tid}: a release starts after it merges")
    return 0


def cmd_release(a) -> None:
    """Show the release pipelines, or write one request or one flag; failure raises SystemExit."""
    if a.action is None:
        code = _release_show(a)
    elif a.action == "after":
        code = _release_after(a)
    else:
        code = _release_write(a)
    if code:
        raise SystemExit(code)
