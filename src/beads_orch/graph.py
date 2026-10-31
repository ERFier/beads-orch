# ruff: noqa: E501 - the decision tables in the docstring are copied verbatim
"""Classify Beads rows as orch-flow instances and pick their step (ADR-0085).

Pure functions: no `bd` call, no state load, no file access; the caller passes every input.
Every field of a row, the state and a question record is untrusted data: it is read defensively
(a field of the wrong type makes its rule not apply) and only compared or cut (`flow.one_line`),
never used as code or as an argument (REQ-437).

Instance kind, first rule that applies (design Decision 3):

1. `question`: a question file has the row as `id`, or as `mirror` id.
2. `work-package`: the row is a key of `state.json` `wps` in the system repo.
3. `change`: an epic without parent and without a dot in its id, labelled `change:<name>`.
4. `review`: the role's kind is `review`, or the row is a key of `state.json` `reviews`, or
   `shared.review_of(row)` names its parent.
5. `ticket`: everything else, epics included.

Step, `<level>:<node>`, first rule that applies (design Decision 4).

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

`question`: answered (an `answer` in its file) or closed -> `ticket:closed`; open with answerer
`human` -> `ticket:needs-human`; open otherwise -> `ticket:implement` (it was asked during an agent
run and holds that run's ticket).

`change`:

| Rule | Step |
|---|---|
| closed | `change:done` |
| a repo's current pipeline run has this `change_ticket` and its current step is `propose` or `approve-proposal` | `change:<that step>` |
| an open descendant has role kind `plan`, `replan` or `openspec-archive` | `change:plan`, `change:replan` or `change:archive` (first in that order) |
| its spec record has `integration` true and no open descendant | `change:change-merge` |
| otherwise | `change:tickets` |

The close reason is untrusted text; only its prefix is compared. A wrong step costs a wrong
picture, never an action.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from . import beads, config, flow, shared

HOLD_ORDER = ("needs-human", "awaiting-review", "ready-to-merge", "awaiting-repo")
MERGED_PREFIXES = ("Merged into ", "Change merged into ")
HOLD_STEPS = {
    "needs-human": "ticket:needs-human",
    "awaiting-review": "ticket:review",
    "ready-to-merge": "ticket:approval",
    "awaiting-repo": "ticket:implement",
}
ROLE_STEPS = {
    "review": "ticket:review",
    "replan": "ticket:replan",
    "plan": "change:plan",
    "openspec-archive": "change:archive",
}
DESCENDANT_STEPS = (("plan", "change:plan"), ("replan", "change:replan"),
                    ("openspec-archive", "change:archive"))  # fmt: skip
PIPELINE_STEPS = ("propose", "approve-proposal")


def instance_id(db: str, tid: str) -> str:
    return config.key(db, tid)


def _labels(row: dict) -> list[str]:
    value = row.get("labels")
    return [x for x in value if isinstance(x, str)] if isinstance(value, list) else []


def _str(row: dict, field: str) -> str | None:
    value = row.get(field)
    return value if isinstance(value, str) else None


def _dict(value: object, field: str) -> Mapping:
    inner = value.get(field) if isinstance(value, Mapping) else None
    return inner if isinstance(inner, Mapping) else {}


def _role(row: dict) -> str | None:
    role = beads.role_of({"labels": _labels(row)})
    return role if isinstance(role, str) else None


def _role_kind(row: dict, role_kinds: Mapping[str, str]) -> str | None:
    role = _role(row)
    kind = role_kinds.get(role) if role is not None else None
    return kind if isinstance(kind, str) else None


def _closed(row: dict) -> bool:
    return row.get("status") == "closed"


def status_of(row: dict) -> str:
    labels = _labels(row)
    hold = next((h for h in HOLD_ORDER if h in labels), None)
    return flow.one_line(hold if hold is not None else row.get("status"))


def _question_of(db: str, tid: str, questions: Iterable[object]) -> dict | None:
    for q in questions:
        if not isinstance(q, dict):
            continue
        mirror = q.get("mirror")
        if (q.get("db") == db and q.get("id") == tid) or (
            isinstance(mirror, dict) and mirror.get("db") == db and mirror.get("id") == tid
        ):
            return q
    return None


def kind_of(
    db: str,
    row: dict,
    *,
    role_kinds: Mapping[str, str],
    state: Mapping,
    questions: Iterable[object],
    system: str,
) -> str:
    tid = _str(row, "id")
    if tid is None:
        return "ticket"
    if _question_of(db, tid, questions) is not None:
        return "question"
    if db == system and tid in _dict(state, "wps"):
        return "work-package"
    if (
        beads.is_epic(row)
        and row.get("parent") in (None, "")
        and "." not in tid
        and any(lb.startswith("change:") and len(lb) > len("change:") for lb in _labels(row))
    ):
        return "change"
    if (
        _role_kind(row, role_kinds) == "review"
        or config.key(db, tid) in _dict(state, "reviews")
        or shared.review_of(row) is not None
    ):
        return "review"
    return "ticket"


def _pipeline_step(db: str, tid: str, state: Mapping) -> str | None:
    run = _dict(state, "pipeline").get(db)
    if not isinstance(run, Mapping) or run.get("change_ticket") != tid:
        return None
    steps, index = run.get("steps"), run.get("index")
    if not isinstance(steps, list) or not isinstance(index, int) or isinstance(index, bool):
        return None
    step = steps[index] if 0 <= index < len(steps) else None
    return step if step in PIPELINE_STEPS else None


def _change_step(
    db: str,
    row: dict,
    role_kinds: Mapping[str, str],
    state: Mapping,
    descendants: Sequence[dict],
) -> str:
    tid = _str(row, "id") or ""
    if _closed(row):
        return "change:done"
    step = _pipeline_step(db, tid, state)
    if step is not None:
        return f"change:{step}"
    open_rows = [d for d in descendants if isinstance(d, dict) and not _closed(d)]
    kinds = {_role_kind(d, role_kinds) for d in open_rows}
    for kind, target in DESCENDANT_STEPS:
        if kind in kinds:
            return target
    if not open_rows:
        specs = _dict(state, "specs")
        for name, spec in specs.items():
            if (
                isinstance(name, str)
                and name.startswith(f"{db}:")
                and isinstance(spec, Mapping)
                and spec.get("change_ticket") == tid
                and spec.get("integration") is True
            ):
                return "change:change-merge"
    return "change:tickets"


def step_of(
    db: str,
    row: dict,
    kind: str,
    *,
    role_kinds: Mapping[str, str],
    state: Mapping,
    questions: Iterable[object],
    descendants: Sequence[dict],
) -> str:
    tid = _str(row, "id") or ""
    if kind == "question":
        q = _question_of(db, tid, questions)
        answer = q.get("answer") if q is not None else None
        if _closed(row) or (isinstance(answer, str) and answer):
            return "ticket:closed"
        if q is not None and q.get("answerer") == "human":
            return "ticket:needs-human"
        return "ticket:implement"
    if kind == "change":
        return _change_step(db, row, role_kinds, state, descendants)
    closed = _closed(row)
    reason = row.get("close_reason")
    if closed and isinstance(reason, str) and reason.startswith(MERGED_PREFIXES):
        return "ticket:merged"
    labels = _labels(row)
    for hold in HOLD_ORDER:
        if hold in labels:
            return HOLD_STEPS[hold]
    if closed:
        return "ticket:closed"
    role_step = ROLE_STEPS.get(_role_kind(row, role_kinds) or "")
    if role_step is not None:
        return role_step
    return "ticket:implement" if row.get("status") == "in_progress" else "ticket:start"


def instance(db: str, row: dict, kind: str, step: str) -> dict:
    return {
        "id": instance_id(db, _str(row, "id") or ""),
        "kind": kind,
        "repo": db,
        "title": flow.one_line(row.get("title")),
        "status": status_of(row),
        "step": step,
        "role": _role(row),
    }
