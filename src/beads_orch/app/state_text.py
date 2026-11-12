"""Text built from the state and Beads: pending decisions and memories for prompts.

Moved from `state` in legacy-dissolution P2-6; the state document is `store.state`.
"""

from __future__ import annotations

import json
import subprocess

from ..adapters.beads.bd import bd_create, ensure_ticket, issue, label_value
from ..platform.config import C, is_system_level, repo_path, root_of
from ..platform.util import log
from ..store.state import load_state

# ------------------------------------------------------------------ decisions
# General answers take effect at once and get a documentation ticket, so they reach
# the repo through a reviewed branch, never by a direct commit to the base branch.


def _decision_tree(q: dict, target: str) -> tuple[str | None, str | None]:
    """(epic, change label) of the ticket the question blocks, else (None, None).

    Only for a decision that stays in the question's repo and a blocked ticket inside a tree,
    so the decision ticket merges with the epic's change instead of into the base branch.
    """
    tid = q.get("blocks")
    if not tid or target != q["db"] or q["db"] == C.system:
        return None, None
    epic = root_of(tid)
    if epic is None:
        return None, None
    try:
        change = label_value(issue(q["db"], tid), "change:")
    except Exception as e:  # noqa: BLE001 - a decision ticket is still created without the label
        log(f"{q['id']}: could not read labels of {tid}: {e}")
        change = None
    return epic, (f"change:{change}" if change else None)


def add_pending_decision(q: dict, text: str | None) -> None:
    target = C.system if q.get("mirror") or q["db"] == C.system else q["db"]
    epic, change = _decision_tree(q, target)
    role = "system-arch" if is_system_level(target) else "arch"
    entry = f"{q['question']} → {text}"
    doc = ensure_ticket(
        target,
        f"decision-doc:{q['db']}:{q['id']}",
        f"Document decision from {q['id']}",
        f"A question was answered with project-wide effect:\n\n- {entry}\n\n"
        "Record it in the result field `decision` of this ticket, with an ADR if it is an "
        "architecture decision (a new ADR if it changes an accepted one).",
        [f"role:{role}", "branch:docs", *([change] if change else [])],
        3,
        epic,
        "chore",
        create=bd_create,
    )
    C.pending.mkdir(parents=True, exist_ok=True)
    with (C.pending / f"{target}.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"doc_ticket": doc, "text": entry}, ensure_ascii=False) + "\n")


def pending_decisions(db: str) -> list[str]:
    p = C.pending / f"{db}.jsonl"
    if not p.exists():
        return []
    keep = [
        e
        for e in map(json.loads, p.read_text(encoding="utf-8").splitlines())
        if issue(db, e["doc_ticket"]).get("status") != "closed"
    ]
    p.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in keep), encoding="utf-8")
    return [e["text"] for e in keep]


def _dbs_for(db: str) -> list[str]:
    return [db] if db == C.system else [C.system, db]


def decisions_text(db: str, ticket: dict | None = None) -> str:
    from . import decisions

    t = ticket or {}
    areas = {x[5:] for x in t.get("labels") or [] if isinstance(x, str) and x.startswith("area:")}
    change = label_value(t, "change:") if t else None
    reg = load_state().get("decisions", {})
    parts = []
    for d in _dbs_for(db):
        label = "System decisions" if d == C.system else f"Decisions in {d}"
        try:
            entries = reg.get(d, {})
            # nothing registered: no record can be selected, so no `bd list` is needed
            lines = (
                decisions.select(entries, decisions.records(d), areas=areas, change=change, db=d)
                if entries
                else []
            )
        except Exception as e:  # noqa: BLE001
            log(f"decisions {d}: records not readable: {type(e).__name__}")
            lines = [f"- (decision records of {d} not readable)"]
        if lines:
            parts.append(f"### {label}\n" + "\n".join(lines))
        f = C.repos[d].get("decisions_file")
        path = repo_path(d) / f if f else None
        if path and path.exists():
            parts.append(
                f"### {label} (decisions_file, deprecated)\n"
                f"{path.read_text(encoding='utf-8')[-5000:]}"
            )
        pend = pending_decisions(d)
        if pend:
            parts.append(
                f"### {label} (answered, not yet documented)\n" + "\n".join(f"- {t}" for t in pend)
            )
    return "\n\n".join(parts)


def memories_text(db: str) -> str:
    """`bd remember` entries; unreviewed, so shown as notes and never as rules."""
    parts = []
    for d in _dbs_for(db):
        try:
            from ..adapters.beads import tracker  # lazy: beads imports state

            m = tracker(d).memories(check=False)
        except (json.JSONDecodeError, subprocess.CalledProcessError):
            continue
        if m:
            parts.append(f"### {d}\n" + "\n".join(f"- `{k}`: {str(v)[:400]}" for k, v in m.items()))
    return "\n\n".join(parts)
