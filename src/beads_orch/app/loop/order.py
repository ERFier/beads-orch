"""The dispatch order of the loop: which ready ticket starts next.

Moved from `loop` in legacy-dissolution P2-12.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial

from ...adapters import specs as adapters_specs
from ...adapters.beads.bd import (
    HOLD_LABELS,
    is_epic,
    issue,
    labels,
    open_descendants,
    open_issues,
    ready,
    role_of,
)
from ...adapters.strategies import provider_of
from ...core import dispatch
from ...core.admission import StartRequest
from ...core.text import one_line
from ...core.units import UnitKind
from ...platform.config import (
    C,
    all_dbs,
    derived_tools,
    key,
    level_of,
    repo_path,
    role_tools,
)
from ...platform.util import log, parse_time
from ...services.admission import AdmissionFacts, Wip, gate_waits_text
from ...store.changes import changes as change_repo
from ...store.questions import questions as question_repo
from ...store.state import (
    load_state,
    plan_holds,
    runs,
    save_state,
)
from .. import dispatch as app_dispatch
from ..admission import count_wip, manager, waiting_gates
from ..admission import facts as admission_facts
from ..gitops import (
    change_of,
    held_change,
    paths_text,
    replan_record_of,
    target_red_held,
)
from ..kinds.common import usable_tools
from .common import (
    _CHANGE_HELD,
    _HELD,
    _NO_PROGRAM,
    _SLOT_WAIT,
    _TARGET_RED,
    _WAITING,
    AGENTLESS_KINDS,
)


def read_ready() -> dict[str, list[dict]]:
    """`bd ready` of every database, read once per loop pass."""
    return {db: ready(db) for db in all_dbs()}


def _full(db, r):
    """The ready row itself when it carries the fields the loop reads, else `bd show`."""
    if "labels" in r and "status" in r and ("issue_type" in r or "type" in r):
        return r
    return issue(db, r["id"])


def _missing_programs(rc: dict) -> list[str]:
    """The programs of the role's derived tools (none usable), for the waiting line."""
    names = derived_tools(rc, C)
    return sorted({C.tools[t]["cmd"][0] for t in names if C.tools[t].get("cmd")})


_WIP: tuple | None = None


def _dispatch_until_text(until) -> str:
    """The end as in `orch pause`: HH:MM today, else YYYY-MM-DD HH:MM (ADR-0030 Decision 4)."""
    if until is None:
        return "orch unpause"
    local = until.astimezone()
    same_day = local.date() == datetime.now(UTC).astimezone().date()
    return local.strftime("%H:%M" if same_day else "%Y-%m-%d %H:%M")


def _until_text(until) -> str:
    if until is None:
        return "orch unpause"
    return until.astimezone().strftime("%H:%M")


def _before(made: datetime, since: datetime) -> bool:
    """`made` is more than 1 s before `since`; safe at the datetime minimum."""
    try:
        return made < since - timedelta(seconds=1)
    except OverflowError:
        return False


def held_by_plan_run(
    row: dict,
    db: str,
    state: dict,
    running_tids: Collection[str] = (),
    open_ids: Callable[[], set[str]] | None = None,
) -> str | None:
    """Id of the plan or replan run still creating `row`, else None (beads-orch-psvkl).

    A `plan_holds` entry holds `row` iff: same db; `row` is not the run ticket; its id starts
    with `<anchor>.` for an anchor; and its `created_at` is not before `since` minus 1 s, or is
    missing or unreadable (fail closed). Tickets outside the anchors are never held. A hold
    lapses only when its run ticket is not in `running_tids` (a `runs` entry) and not in
    `open_ids()` (read lazily, only when a hold matches)."""
    tid = str(row.get("id", ""))
    made = parse_time(row.get("created_at"))
    for e in plan_holds(state):
        rid = e["tid"]
        if e["db"] != db or rid == tid:
            continue
        if not any(tid.startswith(a + ".") for a in e["anchors"]):
            continue
        since = parse_time(e["since"])
        if made is not None and since is not None and _before(made, since):
            continue
        if rid in running_tids or (open_ids is not None and rid in open_ids()):
            return rid
    return None


def released_plan_run(row: dict, db: str, state: dict) -> str | None:
    """Id of a just-finished plan or replan run whose tickets `row` may belong to, else None.

    A `bd ready` snapshot taken while the run was still adding dependencies may list `row`
    as ready; the caller re-reads readiness before it starts such a row (psvkl)."""
    tid = str(row.get("id", ""))
    made = parse_time(row.get("created_at"))
    for e in plan_holds(state, released=True):
        if e["db"] != db or e["tid"] == tid:
            continue
        if not any(tid.startswith(a + ".") for a in e["anchors"]):
            continue
        since = parse_time(e["since"])
        if made is not None and since is not None and _before(made, since):
            continue
        return e["tid"]
    return None


def dispatchable(
    db: str,
    rows: list[dict],
    paused: frozenset[str],
    paused_until: dict | None,
    s: dict | None,
    opened: Callable[[], list[dict]],
    *,
    quiet: bool = False,
    skipped: list[tuple[str, str, str]] | None = None,
    facts: AdmissionFacts | None = None,
) -> list[dispatch.Candidate]:
    """Return every row of *db* that passes the dispatch filters, as candidates.

    With *quiet* nothing is logged and the log-once memos stay untouched. A *skipped* list
    receives `(id, reason, detail)` for each filtered row that has a role of this level. The
    admission manager decides drain, provider pause and change slot (ADR-0138) on *facts*, which
    default to the facts of *s* with the provider pauses of *paused* and *paused_until*.
    """
    cands: list[dispatch.Candidate] = []
    fx = facts
    ids: list[set[str]] = []

    def open_ids() -> set[str]:
        if not ids:
            ids.append(
                {
                    str(x.get("id"))
                    for x in opened()
                    if x.get("status", "open") in ("open", "in_progress")
                }
            )
        return ids[0]

    # Holds and runs are read from disk after the ready rows: a plan that registered after the
    # caller's snapshot is not missed (psvkl).
    # With a state file only the disk state counts: a snapshot may hold a hold or run that was
    # already removed. Without one, the caller's snapshot is all there is.
    hold_state = load_state() if getattr(C, "state_file", None) else (s or {})
    running_tids = {
        e["tid"]
        for e in runs(hold_state).values()
        if e.get("db") == db and isinstance(e.get("tid"), str)
    }
    fresh: list[set[str]] = []
    asking: list[set[str]] = []

    def awaiting_answer() -> set[str]:
        """Tickets of *db* with an unanswered question record (read once per call)."""
        if not asking:
            # a bare Config without a data dir (unit stubs) has no question folder to read
            records = question_repo().questions(db) if getattr(C, "qdir", None) else ()
            asking.append({q.blocks for q in records if not q.answer and q.blocks})
        return asking[0]

    def fresh_ready() -> set[str]:
        if not fresh:
            fresh.append({str(x.get("id")) for x in ready(db)})
        return fresh[0]

    for index, r in enumerate(rows):
        i = _full(db, r)
        status = i.get("status", "open")
        hold = HOLD_LABELS & set(labels(i))
        role = role_of(i)
        mine = role in C.roles and C.roles[role].get("level", "repo") == level_of(db)
        # A question is answered by answer roles only; a work role never runs on it (uybjp.6).
        if mine and "question" in labels(i) and C.roles[role].get("kind") == "work":
            mine = False
        if status != "open" or hold:
            if skipped is not None and mine:
                if hold:
                    skipped.append((i["id"], "label", ", ".join(sorted(hold))))
                else:
                    skipped.append((i["id"], "not-open", str(status)))
            continue
        if mine and str(i["id"]) in awaiting_answer():
            # an unanswered question, whatever became of its ticket: no paid run to learn it
            if skipped is not None:
                skipped.append((i["id"], "question", "waiting for an answer"))
            continue
        if mine:
            rc = C.roles[role]
            tools = usable_tools(rc)
            if rc.get("kind") not in AGENTLESS_KINDS and role_tools(rc) and not tools:
                # every tool of the role is derived and its program is missing from PATH
                missing = ", ".join(_missing_programs(rc))
                if skipped is not None:
                    skipped.append((i["id"], "program-missing", missing))
                if not quiet and key(db, i["id"]) not in _NO_PROGRAM:
                    _NO_PROGRAM.add(key(db, i["id"]))
                    log(f"{i['id']}: waiting for a program of role {role}: {missing}")
                continue
            if not quiet:
                _NO_PROGRAM.discard(key(db, i["id"]))
            if fx is None:
                fx = _admission_facts(s, paused, paused_until, {db: _LazyRows(opened)})
            provs = (
                tuple(dict.fromkeys(provider_of(x) for x in tools))
                if rc.get("kind") not in AGENTLESS_KINDS and tools
                else ()
            )
            waiting_rec = change_of(db, i["id"], s) if s is not None else None
            has_slot = (
                waiting_rec is not None
                and getattr(waiting_rec, "slot_waiting_since", None) is not None
            )
            ref = adapters_specs.spec_ref(i, db)
            cand = dispatch.Candidate(
                db, i, role, rc.get("kind", ""), index, ref.key if ref else None
            )
            refusal = manager().decide(
                StartRequest(
                    UnitKind.TICKET,
                    db,
                    str(i["id"]),
                    providers=provs,
                    stage=app_dispatch.stage(cand, s or {}, opened())
                    if fx.drain is not None
                    else 0,
                    # the epic of an open mini change finishes it; it is no new work
                    holds_slot=(waiting_rec is not None and not has_slot)
                    or (s is not None and replan_record_of(db, i["id"], s) is not None),
                    waiting_record=has_slot,
                ),
                fx,
            )
            if refusal is not None:
                if skipped is not None:
                    skipped.append((i["id"], refusal.code, refusal.detail))
                if quiet:
                    pass
                elif refusal.code == "provider-paused":
                    untils = tuple((paused_until or {}).get(p, "") for p in provs)
                    if _WAITING.get(provs) != untils:
                        _WAITING[provs] = untils
                        log(f"waiting for {refusal.detail}")
                elif refusal.code == "change-slot" and waiting_rec is not None:
                    if (db, waiting_rec.key) not in _SLOT_WAIT:
                        _SLOT_WAIT.add((db, waiting_rec.key))
                        log(f"{i['id']}: {refusal.detail}")
                continue
            if not is_epic(i):
                kids = open_descendants(i["id"], opened())
                if kids:
                    if skipped is not None:
                        skipped.append((i["id"], "sub-tickets", ", ".join(kids[:20])))
                    if not quiet and _HELD.get((db, i["id"])) != tuple(kids):
                        _HELD[(db, i["id"])] = tuple(kids)
                        shown = ", ".join(kids[:20])
                        if len(kids) > 20:
                            shown += f" (+{len(kids) - 20} more)"
                        log(f"{i['id']}: held by open sub-tickets: {shown}")
                    continue
                if not quiet:
                    _HELD.pop((db, i["id"]), None)
            running = held_by_plan_run(i, db, hold_state, running_tids, open_ids)
            if running is not None:
                if skipped is not None:
                    skipped.append((i["id"], "plan-running", running))
                continue
            done = released_plan_run(i, db, hold_state)
            if done is not None and str(i["id"]) not in fresh_ready():
                # the snapshot predates the end of the run; its dependencies came after it
                if skipped is not None:
                    skipped.append((i["id"], "plan-running", done))
                continue
            held = held_change(db, i["id"], s) if s is not None else None
            if held is not None:
                if skipped is not None:
                    paths = held.resolution.paths if held.resolution is not None else ()
                    if paths:
                        why = f"base conflict in {paths_text(list(paths))}"
                    else:
                        why = one_line(str(held.blocked), 200)
                    skipped.append((i["id"], "change-held", f"{held.key}: {why}"))
                if not quiet and _CHANGE_HELD.get((db, i["id"])) != held.key:
                    _CHANGE_HELD[(db, i["id"])] = held.key
                    log(f"{i['id']}: held by change {held.key}")
                continue
            if not quiet:
                _CHANGE_HELD.pop((db, i["id"]), None)
            red = target_red_held(db, i, s) if s is not None else None
            if red is not None:
                if skipped is not None:
                    skipped.append((i["id"], "target-red", red))
                if not quiet and _TARGET_RED.get((db, i["id"])) != red:
                    _TARGET_RED[(db, i["id"])] = red
                    log(f"{i['id']}: waiting, target red: {red}")
                continue
            if not quiet:
                _TARGET_RED.pop((db, i["id"]), None)
            cands.append(cand)
    return cands


def _prune_expedited(s: dict, open_by_db: dict[str, list[dict]]) -> None:
    """Remove finished or invalid expedite marks; save state only when one was removed."""
    marks = s.get("expedited")
    if not marks:
        return
    if isinstance(marks, list):
        for m in marks:
            if dispatch._valid_mark(m) and m["kind"] == "ticket" and m["db"] not in open_by_db:
                open_by_db[m["db"]] = open_issues(m["db"]) if m["db"] in C.repos else []

    def folder_exists(db: str, name: str) -> bool:
        try:
            dispatch.check_change_name(name)
        except ValueError:
            return False
        return db in C.repos and (repo_path(db) / "openspec" / "changes" / name).is_dir()

    kept, removed = app_dispatch.prune(marks, open_by_db, change_repo(s), folder_exists)
    if not removed:
        return
    for m in removed:
        if dispatch._valid_mark(m):
            log(f"expedite: {m['id']} finished, mark removed")
        else:
            log("expedite: dropped invalid mark")
    if kept:
        s["expedited"] = kept
    else:
        s.pop("expedited", None)
    save_state(s)


class _LazyRows(list):
    """The open rows of one repo, read from Beads only when first looked at."""

    def __init__(self, load: Callable[[], list[dict]]) -> None:
        super().__init__()
        self._load: Callable[[], list[dict]] | None = load

    def _fill(self) -> None:
        if self._load is not None:
            load, self._load = self._load, None
            self.extend(load())

    def __iter__(self):
        self._fill()
        return super().__iter__()

    def __len__(self) -> int:
        self._fill()
        return super().__len__()

    def __getitem__(self, i):
        self._fill()
        return super().__getitem__(i)


class _OpenRows(Mapping):
    """The open rows of every repo, each read through *load* only when first looked at."""

    def __init__(self, load: Callable[[str], list[dict]]) -> None:
        self._load = load

    def __getitem__(self, db: str) -> list[dict]:
        if db not in all_dbs():
            raise KeyError(db)
        return _LazyRows(partial(self._load, db))

    def __iter__(self) -> Iterator[str]:
        return iter(all_dbs())

    def __len__(self) -> int:
        return len(all_dbs())


def _admission_facts(
    s: dict | None,
    paused: frozenset[str],
    paused_until: dict | None,
    open_by_db: Mapping[str, list[dict]] | None = None,
) -> AdmissionFacts:
    """The facts of one dispatch pass; the provider pauses are *paused* with their texts."""
    fx = admission_facts(s or {}, datetime.now(UTC), open_by_db=open_by_db)
    return replace(fx, paused_providers={p: (paused_until or {}).get(p, "") for p in paused or ()})


def _note_room(facts: AdmissionFacts, started: frozenset[str], room: int) -> None:
    """Log `new work waits: …` when the room is used up and its state changed (log once)."""
    global _WIP
    if facts.wip_limit == 0:
        return
    if room > 0:
        _WIP = None
        return
    wip = facts.wip()
    gated = {k for k, _t in wip.gated}
    counted_keys = set(wip.review) | set(wip.queued) | set(wip.running_new) | gated
    extra = started - counted_keys - set(wip.merging)
    memo = (
        tuple(wip.review),
        tuple(wip.queued),
        tuple(wip.merging),
        tuple(wip.running_new),
        tuple(wip.gated),
        started,
    )
    if memo != _WIP:
        _WIP = memo
        aside = f" (+{len(wip.merging)} merging, not counted)" if wip.merging else ""
        log(
            f"new work waits: {len(wip.review)} in review, "
            f"{len(wip.queued)} queued for merge{aside}, "
            f"{len(wip.running_new) + len(extra)} new running"
            f"{gate_waits_text(wip.gated)}, wip_limit {facts.wip_limit}"
        )


def _held_stage(
    c: dispatch.Candidate, s: dict | None, open_rows: list[dict], facts: AdmissionFacts
) -> bool:
    """Whether the WIP room applies to the candidate: stage 4, or stage 3 while gate waits count."""
    n = app_dispatch.stage(c, s or {}, open_rows)
    return n == 4 or (n == 3 and len(facts.wip().gated) > 0)


def order_ready(
    db: str,
    cands: list[dispatch.Candidate],
    s: dict | None,
    open_rows: list[dict],
    marks: list[dict],
    facts: AdmissionFacts,
    started: frozenset[str] = frozenset(),
    *,
    quiet: bool = True,
) -> list[dispatch.Candidate]:
    """Order the dispatchable candidates of one repo; the WIP room comes from the manager.

    Unless *quiet*, the first look at the room logs the `new work waits` line.
    """
    looked: list[int] = []

    def free() -> int:
        room = manager().room(facts, started)
        if not quiet and not looked:
            looked.append(room)
            _note_room(facts, started, room)
        return room

    # nothing to order: the lone row only asks for a free place when it is unexpedited stage 4
    if len(cands) == 1 and (
        not dispatch.held_kind(cands[0])
        or is_epic(cands[0].issue)
        or facts.wip_limit == 0
        or app_dispatch.expedite_rank(cands[0], marks, s or {}) < len(marks)
        or not _held_stage(cands[0], s, open_rows, facts)
        or free() > 0
    ):
        return [cands[0]]
    if cands:
        return list(
            app_dispatch.order(
                cands, s or {}, open_rows, marks, free, lambda: len(facts.wip().gated)
            )
        )
    return []


def dispatch_order(
    paused: frozenset[str],
    paused_until: dict | None,
    s: dict | None,
    ready_by_db: dict[str, list[dict]],
    *,
    open_by_db: dict[str, list[dict]],
    quiet: bool = False,
    skipped: list[tuple[str, str, str]] | None = None,
    started: frozenset[str] = frozenset(),
) -> Iterator[tuple[str, dispatch.Candidate]]:
    """Yield `(db, candidate)` in dispatch order, reading one repo's tickets at a time.

    With *quiet* nothing is logged and `_WIP` and the other log-once memos stay untouched.
    """

    def _open(db: str) -> list[dict]:
        if db not in open_by_db:
            open_by_db[db] = open_issues(db)
        return open_by_db[db]

    open_rows = _OpenRows(_open)
    facts = _admission_facts(s, paused, paused_until, open_rows)
    if s is None:  # no state given: the running jobs are the ones of the state file
        counted: list[Wip] = []

        def wip() -> Wip:
            if not counted:
                counted.append(
                    count_wip(dict(open_rows), runs(load_state()), waiting_gates(load_state()))
                )
            return counted[0]

        facts = replace(facts, wip=wip)
    marks = (s or {}).get("expedited")
    marks = marks if isinstance(marks, list) else []
    for db, rows in ready_by_db.items():
        cands = dispatchable(
            db,
            rows,
            paused,
            paused_until,
            s,
            partial(_open, db),
            quiet=quiet,
            skipped=skipped,
            facts=facts,
        )
        if cands:
            yield from (
                (db, c)
                for c in order_ready(
                    db,
                    cands,
                    s,
                    _LazyRows(partial(_open, db)),
                    marks,
                    facts,
                    started,
                    quiet=quiet,
                )
            )


def pick_ticket(
    paused: frozenset[str] = frozenset(),
    paused_until: dict | None = None,
    s: dict | None = None,
    ready_by_db: dict[str, list[dict]] | None = None,
    *,
    open_by_db: dict[str, list[dict]] | None = None,
    held: bool = False,
    started: frozenset[str] = frozenset(),
):
    """Return `(db, issue, role, new)` of the next ticket to start, or four Nones.

    *new* is True when the ticket's dispatch stage is 4 (REQ-548).
    """
    if held:
        return None, None, None, None
    if ready_by_db is None:
        ready_by_db = read_ready()
    if open_by_db is None:
        open_by_db = {}
    for db, c in dispatch_order(
        paused, paused_until, s, ready_by_db, open_by_db=open_by_db, started=started
    ):
        new = (
            dispatch.held_kind(c) and app_dispatch.stage(c, s or {}, open_by_db.get(db) or []) == 4
        )
        return db, c.issue, c.role, new
    return None, None, None, None


def next_ticket(
    paused: frozenset[str] = frozenset(),
    paused_until: dict | None = None,
    s: dict | None = None,
    ready_by_db: dict[str, list[dict]] | None = None,
    *,
    open_by_db: dict[str, list[dict]] | None = None,
    held: bool = False,
):
    """Return `(db, issue, role)` of the next ticket to start, or three Nones."""
    db, i, role, _new = pick_ticket(
        paused, paused_until, s, ready_by_db, open_by_db=open_by_db, held=held
    )
    return db, i, role
