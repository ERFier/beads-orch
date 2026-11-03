"""Pure classification of Beads rows into orch-flow instances (ADR-0085)."""

from __future__ import annotations

import contextlib
import math
import subprocess
import sys
from collections.abc import Iterable, Mapping, Sequence
from typing import NamedTuple, TypeGuard

from . import beads, flowdef, journal, shared
from .config import C, all_dbs, key, root_of
from .flow import Candidate, one_line
from .gitops import _ID_OK
from .hooks import Feature, register_feature

_BD_ERRORS = (RuntimeError, OSError, ValueError, subprocess.SubprocessError)
HOLD_ORDER = ("needs-human", "awaiting-review", "ready-to-merge", "awaiting-repo")


def instance_id(db: str, tid: str) -> str:
    """Return the unique flow instance id, `<repo>:<bead id>`."""
    return key(db, tid)


def _labels(row: dict) -> list[str]:
    labels = row.get("labels")
    return [label for label in labels if isinstance(label, str)] if isinstance(labels, list) else []


def _role(row: dict) -> str | None:
    """The role name of a row, reading only string labels."""
    role = beads.role_of({"labels": _labels(row)})
    return role if isinstance(role, str) else None


def status_of(row: dict) -> str:
    """Decision 3: status is the first hold label in HOLD_ORDER, else row status, via one_line."""
    labels = _labels(row)
    held = next((name for name in HOLD_ORDER if name in labels), None)
    status = held if held is not None else row.get("status", "")
    return one_line(status if isinstance(status, str) else "")


def _is_open(row: object) -> bool:
    """An open row: a dict whose status is a string other than `closed`."""
    return (
        isinstance(row, dict) and isinstance(row.get("status"), str) and row["status"] != "closed"
    )


def _id(row: object) -> str | None:
    value = row.get("id") if isinstance(row, dict) else None
    return value if isinstance(value, str) else None


def _role_kind(row: dict, role_kinds: Mapping[str, str]) -> str | None:
    role = _role(row)
    value = role_kinds.get(role) if role is not None else None
    return value if isinstance(value, str) else None


def _questions_for(db: str, tid: str, questions: object) -> list[dict]:
    if not isinstance(questions, (list, tuple)):
        return []
    found = []
    for question in questions:
        if not isinstance(question, dict):
            continue
        qid, qdb = question.get("id"), question.get("db")
        mirror = question.get("mirror")
        matches = qdb == db and qid == tid
        if isinstance(mirror, dict):
            matches = matches or (mirror.get("db") == db and mirror.get("id") == tid)
        if matches:
            found.append(question)
    return found


def kind_of(
    db: str,
    row: dict,
    *,
    role_kinds: Mapping[str, str],
    state: dict,
    questions: object,
    system: str,
) -> str:
    """Decision 3 kind rules, first rule that applies:

    1. `question`: a question file has the row as `id`, or as `mirror` id.
    2. `work-package`: the row is a key of `state.json` `wps` in the system repo.
    3. `change`: an epic without parent and without a dot in its id, labelled `change:<name>`.
    4. `review`: the role's kind is `review`, or the row is a key of `state.json` `reviews`,
       or `shared.review_of(row)` names its parent.
    5. `ticket`: everything else, epics included.
    """
    tid = _id(row)
    if tid is None:
        return "ticket"
    if _questions_for(db, tid, questions):
        return "question"
    wps = state.get("wps")
    if db == system and isinstance(wps, dict) and tid in wps:
        return "work-package"
    parent = row.get("parent")
    if (
        row.get("issue_type", row.get("type")) == "epic"
        and (parent is None or parent == "")
        and "." not in tid
        and any(label.startswith("change:") and len(label) > 7 for label in _labels(row))
    ):
        return "change"
    reviews = state.get("reviews")
    if (
        _role_kind(row, role_kinds) == "review"
        or isinstance(reviews, dict)
        and instance_id(db, tid) in reviews
        or shared.review_of(row) is not None
    ):
        return "review"
    return "ticket"


def step_of(
    db: str,
    row: dict,
    kind: str,
    *,
    role_kinds: Mapping[str, str],
    state: dict,
    questions: object,
    descendants: list[dict],
) -> str:
    """Decision 4 step tables; the first rule that applies wins.

    `ticket`, `review` and `work-package`:

    | Rule | Step |
    |---|---|
    | closed, close reason starts with `Merged into ` or `Change merged into ` | `ticket:merged` |
    | label `needs-human` | `ticket:needs-human` |
    | label `awaiting-review` | `ticket:review` |
    | label `ready-to-merge` | `ticket:approval` |
    | label `awaiting-repo` | `ticket:implement` |
    | closed | `ticket:closed` |
    | role kind `review` | `ticket:review` |
    | role kind `replan` | `ticket:replan` |
    | role kind `plan` | `change:plan` |
    | role kind `openspec-archive` | `change:archive` |
    | status `in_progress` | `ticket:implement` |
    | otherwise (open, blocked, deferred) | `ticket:start` |

    `question`: answered (an `answer` in its file) or closed → `ticket:closed`;
    open with answerer `human` → `ticket:needs-human`;
    open otherwise → `ticket:implement` (it was asked during an agent run and holds that
    run's ticket).

    `change`:

    | Rule | Step |
    |---|---|
    | closed | `change:done` |
    | a repo's current pipeline run has this `change_ticket` and its current step is
      `propose` or `approve-proposal` | `change:<that step>` |
    | an open descendant has role kind `plan`, `replan` or `openspec-archive` |
      `change:plan`, `change:replan` or `change:archive` (first in that order) |
    | its spec record has `integration` true and no open descendant | `change:change-merge` |
    | otherwise | `change:tickets` |

    The close reason is untrusted text; only its prefix is compared.
    """
    tid = _id(row)
    status = row.get("status")
    labels = _labels(row)
    role_kind = _role_kind(row, role_kinds)
    if kind == "question":
        qs = _questions_for(db, tid or "", questions)
        answered = any(isinstance(q.get("answer"), str) and q["answer"] for q in qs)
        if answered or status == "closed":
            return "ticket:closed"
        if any(q.get("answerer") == "human" for q in qs):
            return "ticket:needs-human"
        return "ticket:implement"
    if kind == "change":
        if status == "closed":
            return "change:done"
        pipe = state.get("pipeline")
        entry = pipe.get(db) if isinstance(pipe, dict) else None
        if isinstance(entry, dict) and entry.get("change_ticket") == tid:
            steps, index = entry.get("steps"), entry.get("index")
            if isinstance(steps, list) and type(index) is int and 0 <= index < len(steps):
                current = steps[index]
                if isinstance(current, str):
                    if current in ("propose", "approve-proposal"):
                        return "change:" + current
        open_kinds = {
            _role_kind(descendant, role_kinds) for descendant in descendants if _is_open(descendant)
        }
        for role, step in (("plan", "plan"), ("replan", "replan"), ("openspec-archive", "archive")):
            if role in open_kinds:
                return "change:" + step
        specs = state.get("specs")
        integration = False
        if isinstance(specs, dict):
            for spec_key, spec in specs.items():
                if (
                    isinstance(spec_key, str)
                    and spec_key.startswith(db + ":")
                    and isinstance(spec, dict)
                ):
                    if spec.get("change_ticket") == tid and spec.get("integration") is True:
                        integration = True
                        break
        has_open = any(_is_open(d) for d in descendants)
        if integration and not has_open:
            return "change:change-merge"
        return "change:tickets"
    close_reason = row.get("close_reason")
    if (
        status == "closed"
        and isinstance(close_reason, str)
        and close_reason.startswith(("Merged into ", "Change merged into "))
    ):
        return "ticket:merged"
    for label, step in (
        ("needs-human", "needs-human"),
        ("awaiting-review", "review"),
        ("ready-to-merge", "approval"),
        ("awaiting-repo", "implement"),
    ):
        if label in labels:
            return "ticket:" + step
    if status == "closed":
        return "ticket:closed"
    if role_kind == "review":
        return "ticket:review"
    if role_kind == "replan":
        return "ticket:replan"
    if role_kind == "plan":
        return "change:plan"
    if role_kind == "openspec-archive":
        return "change:archive"
    if status == "in_progress":
        return "ticket:implement"
    return "ticket:start"


def instance(db: str, row: dict, kind: str, step: str) -> dict:
    """Build the required orch-flow instance fields and optional role field."""
    tid = _id(row) or ""
    title = row.get("title")
    role = _role(row)
    return {
        "id": instance_id(db, tid),
        "kind": kind,
        "repo": db,
        "title": one_line(title if isinstance(title, str) else ""),
        "status": status_of(row),
        "step": step,
        "role": role,
    }


def loops_of(row: dict, local: dict | None) -> dict[str, int] | None:
    """Decision 6: checked shared/local counter maxima, keyed by ticket bound id."""
    record = shared.parse(row)
    if record is None and local is None:
        return None
    counts: dict[str, int] = {}
    for field in ("attempts", "review_rounds", "sendbacks", "replans"):
        values = [source.get(field) for source in (record, local) if isinstance(source, dict)]
        counts[field.replace("_", "-")] = max(
            (value for value in values if type(value) is int and value >= 0), default=0
        )
    return counts


def path_of(
    db: str,
    row: dict,
    kind: str,
    lines: Iterable[dict],
    *,
    steps: set[str],
    spec_key: str | None,
    pipeline_nodes: Sequence[str],
) -> list[dict] | None:
    """Decision 6: matching, checked journal records in their original order; no reads."""
    pipeline_steps: dict[str, str] = {}
    for node in pipeline_nodes:
        number, separator, name = node.partition("-")
        if separator and number.isdigit():
            pipeline_steps.setdefault(name, "pipeline:" + node)
    path: list[dict] = []
    tid = _id(row)
    for line in lines:
        if not isinstance(line, dict) or line.get("repo") != db:
            continue
        step = None
        line_type = line.get("type")
        if line_type == "pipeline":
            step_name = line.get("step")
            if (
                kind == "change"
                and spec_key is not None
                and line.get("change") == spec_key
                and isinstance(step_name, str)
            ):
                step = pipeline_steps.get(step_name)
        elif tid is not None and line.get("ticket") == tid:
            if line_type == "agent" and isinstance(line.get("kind"), str):
                step = {
                    "review": "ticket:review",
                    "replan": "ticket:replan",
                    "plan": "change:plan",
                }.get(line["kind"], "ticket:implement")
            elif line_type == "gate":
                scope = journal.gate_scope(line)
                if scope == "attempt":
                    step = "ticket:attempt-gate"
                elif scope in ("integration", "full"):
                    step = "ticket:merge"
        if step not in steps:
            continue
        start, end, duration = line.get("start"), line.get("end"), line.get("duration_s")
        status = line.get("status")
        outcome = status if isinstance(status, str) else line.get("outcome")
        if (
            not isinstance(start, str)
            or not isinstance(end, str)
            or not isinstance(outcome, str)
            or not isinstance(duration, (int, float))
            or isinstance(duration, bool)
            or duration < 0
            or (isinstance(duration, float) and not math.isfinite(duration))
        ):
            continue
        path.append(dict(step=step, start=start, end=end, duration_s=duration, outcome=outcome))
    return path or None


def queue_positions(order: Iterable[tuple[str, Candidate]]) -> dict[str, int]:
    """Decision 6: positions in the supplied dispatch order, across all repositories."""
    return {
        instance_id(db, candidate.issue["id"]): position
        for position, (db, candidate) in enumerate(order, 1)
    }


class Mode(NamedTuple):
    """Selection mode: neither set is live work; `ticket` or `change` narrows it."""

    ticket: str | None = None
    change: str | None = None


def _id_ok(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and bool(_ID_OK.fullmatch(value)) and not value.startswith("-")


def _rows(rows: object) -> list[dict]:
    return [r for r in rows if _id(r) is not None] if isinstance(rows, list) else []


def select(
    rows_by_db: Mapping[str, list[dict]], mode: Mode, *, root_db: str | None = None
) -> dict[str, list[dict]]:
    """Decision 2: the rows of live work, of a ticket's tree or of a change, per repo.

    Raises `LookupError(name)` when a ticket or change selects nothing.
    """
    picked: dict[str, list[dict]] = {}
    if mode.ticket is not None:
        root = root_of(mode.ticket) or mode.ticket
        dbs = [root_db] if root_db is not None else list(rows_by_db)
        for db in dbs:
            for r in _rows(rows_by_db.get(db)):
                tid = _id(r) or ""
                if tid == root or tid.startswith(root + "."):
                    picked.setdefault(db, []).append(r)
        if not picked:
            raise LookupError(mode.ticket)
        return picked
    if mode.change is not None:
        if not beads.change_value_ok(mode.change):
            raise LookupError(mode.change)
        label = "change:" + mode.change
        for db, rows in rows_by_db.items():
            rows = _rows(rows)
            roots = [_id(r) or "" for r in rows if label in _labels(r)]
            for r in rows:
                tid = _id(r) or ""
                if any(tid == x or tid.startswith(x + ".") for x in roots):
                    picked.setdefault(db, []).append(r)
        if not picked:
            raise LookupError(mode.change)
        return picked
    for db, rows in rows_by_db.items():
        for r in _rows(rows):
            labels = _labels(r)
            if _is_open(r) or (
                r.get("status") == "closed"
                and ("awaiting-review" in labels or "ready-to-merge" in labels)
            ):
                picked.setdefault(db, []).append(r)
    return picked


def _all_relations(
    rows_by_db: Mapping[str, list[dict]], state: dict, questions: object, system: str
) -> set[tuple[str, str, str]]:
    """Every relation (from, rel, to) of Decision 5 whose both ends are rows of `rows_by_db`."""
    known = {
        instance_id(db, tid)
        for db, rows in rows_by_db.items()
        for r in _rows(rows)
        if (tid := _id(r)) is not None
    }
    found: set[tuple[str, str, str]] = set()

    def add(frm: str, rel: str, to: str) -> None:
        if frm in known and to in known:
            found.add((frm, rel, to))

    reviews = state.get("reviews")
    reviews = reviews if isinstance(reviews, dict) else {}
    for db, rows in rows_by_db.items():
        for r in _rows(rows):
            tid = _id(r) or ""
            if not _id_ok(tid):
                continue
            me = instance_id(db, tid)
            parent = r.get("parent")
            if not _id_ok(parent):
                head, dot, tail = tid.rpartition(".")
                parent = head if dot and tail.isdigit() and _id_ok(head) else None
            if parent:
                add(me, "parent", instance_id(db, parent))
            deps = r.get("dependencies")
            for dep in deps if isinstance(deps, list) else []:
                target = dep.get("id") if isinstance(dep, dict) else None
                dtype = dep.get("dependency_type") if isinstance(dep, dict) else None
                if not _id_ok(target) or not isinstance(dtype, str) or dtype == "parent-child":
                    continue
                rel = one_line(dtype, 40)
                if rel:
                    add(me, rel, instance_id(db, target))
            if me not in reviews:
                reviewed = shared.review_of(r)
                if _id_ok(reviewed):
                    add(me, "reviews", instance_id(db, reviewed))
    for rkey, reviewed in reviews.items():
        if isinstance(rkey, str) and _id_ok(reviewed):
            rdb = next((d for d in rows_by_db if rkey.startswith(d + ":")), None)
            if rdb is not None:
                add(rkey, "reviews", instance_id(rdb, reviewed))
    specs = state.get("specs")
    for skey, spec in (specs if isinstance(specs, dict) else {}).items():
        if not (isinstance(skey, str) and isinstance(spec, dict)):
            continue
        sdb = next((d for d in rows_by_db if skey.startswith(d + ":")), None)
        change = spec.get("change_ticket")
        tickets = spec.get("tickets")
        if sdb is None or not _id_ok(change) or not isinstance(tickets, (dict, list)):
            continue
        for t in tickets:
            if _id_ok(t):
                add(instance_id(sdb, change), "plans", instance_id(sdb, t))
    wps = state.get("wps")
    for wtid, wp in (wps if isinstance(wps, dict) else {}).items():
        if isinstance(wp, dict) and _id_ok(wtid) and _id_ok(wp.get("epic")):
            target = wp.get("db")
            if isinstance(target, str):
                add(instance_id(system, wtid), "delegates", instance_id(target, wp["epic"]))
    for q in questions if isinstance(questions, (list, tuple)) else []:
        if not isinstance(q, dict):
            continue
        qdb, qid = q.get("db"), q.get("id")
        if not (isinstance(qdb, str) and _id_ok(qid)):
            continue
        me = instance_id(qdb, qid)
        if _id_ok(q.get("blocks")):
            add(me, "asks", instance_id(qdb, q["blocks"]))
        mirror = q.get("mirror")
        if isinstance(mirror, dict) and isinstance(mirror.get("db"), str):
            if _id_ok(mirror.get("id")):
                add(instance_id(mirror["db"], mirror["id"]), "mirrors", me)
    return found


def closure(
    selected: Mapping[str, list[dict]],
    rows_by_db: Mapping[str, list[dict]],
    *,
    state: dict,
    questions: object,
    system: str,
) -> tuple[dict[str, list[dict]], list[dict]]:
    """Decision 2, one hop: the selection plus every row a relation links to a selected row.

    Relations are kept only when at least one end is selected, so far ends carry only relations
    to selected rows. Both ends of every relation are rows of the returned selection.
    """
    chosen = {
        instance_id(db, tid)
        for db, rows in selected.items()
        for r in _rows(rows)
        if (tid := _id(r)) is not None
    }
    kept = sorted(
        rel
        for rel in _all_relations(rows_by_db, state, questions, system)
        if rel[0] in chosen or rel[2] in chosen
    )
    wanted = chosen | {end for frm, _, to in kept for end in (frm, to)}
    out: dict[str, list[dict]] = {}
    for db, rows in rows_by_db.items():
        for r in _rows(rows):
            tid = _id(r)
            if tid is not None and instance_id(db, tid) in wanted:
                out.setdefault(db, []).append(r)
    return out, [{"from": frm, "to": to, "rel": rel} for frm, rel, to in kept]


def relations(
    selected: Mapping[str, list[dict]],
    rows_by_db: Mapping[str, list[dict]],
    *,
    state: dict,
    questions: object,
    system: str,
) -> list[dict]:
    """The sorted, deduplicated relations of `closure`."""
    return closure(selected, rows_by_db, state=state, questions=questions, system=system)[1]


def _reason(exc: Exception) -> str:
    return one_line(str(exc) or type(exc).__name__, 200)


_SHOW_BATCH = 100  # ids per `bd show` call


def _with_dependencies(
    rows_by_db: dict[str, list[dict]], selected: Mapping[str, list[dict]], problems: list[str]
) -> dict[str, list[dict]]:
    """Rows of `rows_by_db` where each selected row without `dependencies` got them from bd show.

    One batched `bd show <id>...` per repo (not one call per ticket); only ids that pass
    `_id_ok` reach it; a failing call is one problem line per repo.
    """
    extra: dict[tuple[str, str], list] = {}
    for db, rows in selected.items():
        ids: list[str] = []
        for r in rows:
            tid = _id(r)
            if "dependencies" not in r and _id_ok(tid):
                ids.append(tid)
        try:
            for n in range(0, len(ids), _SHOW_BATCH):
                batch = ids[n : n + _SHOW_BATCH]
                shown = beads.bd(db, "show", *batch, js=True)
                shown_rows = shown if isinstance(shown, list) else [shown]
                found = {_id(x): x.get("dependencies") for x in shown_rows if isinstance(x, dict)}
                for tid in batch:
                    deps = found.get(tid)
                    extra[(db, tid)] = deps if isinstance(deps, list) else []
        except _BD_ERRORS as exc:
            problems.append(f"graph: {db}: {_reason(exc)}")
    return {
        db: [
            {**r, "dependencies": extra[(db, tid)]}
            if (tid := _id(r)) is not None and (db, tid) in extra
            else r
            for r in rows
        ]
        for db, rows in rows_by_db.items()
    }


def _queue(state: dict, failed: set[str], problems: list[str]) -> dict[str, int]:
    """Positions of `loop.dispatch_order(..., quiet=True)` over the repos that answered."""
    from datetime import UTC, datetime

    from . import cli, loop

    ready_by_db: dict[str, list[dict]] = {}
    for db in all_dbs():
        if db in failed:
            continue
        try:
            ready_by_db[db] = beads.ready(db)
        except _BD_ERRORS as exc:
            failed.add(db)
            problems.append(f"graph: {db}: {_reason(exc)}")
    active, paused_until = cli.pause_inputs(state, datetime.now(UTC))
    try:
        order = list(
            loop.dispatch_order(
                active, paused_until, state, ready_by_db, open_by_db={}, quiet=True, skipped=[]
            )
        )
    except _BD_ERRORS as exc:
        if not problems:  # a failed repo is already reported; its error is the likely cause
            problems.append(f"graph: queue: {_reason(exc)}")
        return {}
    return queue_positions(order)


def collect(mode: Mode) -> tuple[dict, list[str]]:
    """The orch-flow document of `flowdef.build(C, C.system)` with instances and relations.

    Read-only (Decision 9): `bd list`, `show` and `ready` only, no lock, no write. The second
    value holds one `graph: <repo>: <reason>` line per repo whose bd call failed. Raises
    `LookupError(name)` when a ticket or change selects nothing and no repo failed.
    """
    from .state import load_state, q_all

    problems: list[str] = []
    with contextlib.redirect_stdout(sys.stderr):  # util.log and the parsers print to stdout
        state = load_state()
        questions = q_all()
        rows_by_db: dict[str, list[dict]] = {}
        failed: set[str] = set()
        for db in all_dbs():
            try:
                rows_by_db[db] = beads.all_issues(db)
            except _BD_ERRORS as exc:
                failed.add(db)
                problems.append(f"graph: {db}: {_reason(exc)}")
        root_db = None
        if mode.ticket is not None:
            root = root_of(mode.ticket) or mode.ticket
            if not _id_ok(root):
                raise LookupError(mode.ticket)
            try:
                root_db = beads.find_db(root, state)
            except _BD_ERRORS as exc:
                problems.append(f"graph: {_reason(exc)}")
            if root_db is not None and root_db not in rows_by_db:
                root_db = None
        try:
            selected = select(rows_by_db, mode, root_db=root_db)
        except LookupError:
            if not problems:
                raise
            selected = {}
        rows_by_db = _with_dependencies(rows_by_db, selected, problems)
        chosen, rels = closure(
            selected, rows_by_db, state=state, questions=questions, system=C.system
        )
        doc = flowdef.build(C, C.system)
        steps = {
            f"{level['level']}:{node['id']}" for level in doc["levels"] for node in level["nodes"]
        }
        pipeline_nodes = [
            node["id"]
            for level in doc["levels"]
            if level["level"] == "pipeline"
            for node in level["nodes"]
        ]
        role_kinds = {
            role: cfg["kind"]
            for role, cfg in C.roles.items()
            if isinstance(cfg, dict) and isinstance(cfg.get("kind"), str)
        }
        specs = state.get("specs")
        specs = specs if isinstance(specs, dict) else {}
        lines = journal.read()
        positions = _queue(state, failed, problems)
        local_tickets = state.get("tickets")
        local_tickets = local_tickets if isinstance(local_tickets, dict) else {}
        instances = []
        for db, rows in chosen.items():
            for r in rows:
                tid = _id(r)
                if tid is None:
                    continue
                descendants = [d for d in rows if (_id(d) or "").startswith(tid + ".")]
                kind = kind_of(
                    db, r, role_kinds=role_kinds, state=state, questions=questions, system=C.system
                )
                step = step_of(
                    db,
                    r,
                    kind,
                    role_kinds=role_kinds,
                    state=state,
                    questions=questions,
                    descendants=descendants,
                )
                inst = instance(db, r, kind, step)
                local = local_tickets.get(key(db, tid))
                loops = loops_of(r, local if isinstance(local, dict) else None)
                if loops is not None:
                    inst["loops"] = loops
                spec_key = next(
                    (
                        k
                        for k, spec in specs.items()
                        if isinstance(k, str)
                        and k.startswith(db + ":")
                        and isinstance(spec, dict)
                        and spec.get("change_ticket") == tid
                    ),
                    None,
                )
                path = path_of(
                    db,
                    r,
                    kind,
                    lines,
                    steps=steps,
                    spec_key=spec_key,
                    pipeline_nodes=pipeline_nodes,
                )
                if path is not None:
                    inst["path"] = path
                position = positions.get(inst["id"])
                if position is not None:
                    inst["queue"] = position
                instances.append(inst)
        instances.sort(key=lambda i: i["id"])
        doc["instances"] = instances
        doc["relations"] = rels
    return doc, problems


register_feature(
    Feature(
        "flow-graph",
        since="0.49.0",
        keys=(),
        docs="docs/guide/how/flow-graph.md, docs/reference/flow-graph.md",
        summary="orch prints its built-in flow and the live work as a graph",
        default_on=True,
        commands=("flow", "graph"),
    ),
    module=__name__,
)
