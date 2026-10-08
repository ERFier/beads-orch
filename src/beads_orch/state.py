"""Dispatcher state, questions, pending decisions and Beads memories."""

from __future__ import annotations

import json
import subprocess
import time

from .beads import bd, bd_close, bd_create, issue
from .config import C, key, repo_path
from .hooks import emit
from .util import log

# ------------------------------------------------------------------ state


def load_state():
    try:
        s = json.loads(C.state_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        s = {}
    for k in ("tickets", "reviews", "wps", "index"):
        s.setdefault(k, {})
    s.setdefault("notified", [])
    return s


def save_state(s):
    C.data.mkdir(parents=True, exist_ok=True)
    C.state_file.write_text(json.dumps(s, indent=2, ensure_ascii=False), encoding="utf-8")


def tstate(s, db, tid):
    s["index"][tid] = db
    return s["tickets"].setdefault(
        key(db, tid),
        {
            "attempts": 0,
            "review_rounds": 0,
            "replans": 0,
            "history": [],
            "findings": None,
            "branch": None,
        },
    )


# ------------------------------------------------------------------ questions


def q_file(db, qid):
    return C.qdir / f"{db}__{qid}.json"


def q_save(q):
    C.qdir.mkdir(parents=True, exist_ok=True)
    q_file(q["db"], q["id"]).write_text(
        json.dumps(q, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def q_all():
    if not C.qdir.exists():
        return []
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(C.qdir.glob("*.json"))]


def q_open_for(db, tid):
    return [q for q in q_all() if q["db"] == db and q["blocks"] == tid and not q.get("answer")]


def q_by_ticket(db, tid):
    for q in q_all():
        m = q.get("mirror") or {}
        if (q["db"] == db and q["id"] == tid) or (m.get("db") == db and m.get("id") == tid):
            return q
    return None


def q_by_any_id(tid):
    return next((q for q in q_all() if tid in (q["id"], (q.get("mirror") or {}).get("id"))), None)


def q_format(q):
    lines = [f"[{q['id']}] ({q['db']}, blocks {q['blocks']}) {q['question']}"]
    if q.get("mirror"):
        lines[0] += f"  [system: {q['mirror']['id']}]"
    if q.get("context"):
        lines.append(f"  Context: {q['context']}")
    for k, v in q.get("options", {}).items():
        lines.append(f"  {k}) {v}")
    if q.get("suggest"):
        lines.append(f"  Suggested: {q['suggest']}")
    if q.get("opus_note"):
        lines.append(f"  Note from the answering agent: {q['opus_note']}")
    return "\n".join(lines)


def record_answer(q, answer, by, note=None, general=False):
    k = (answer or "").strip().upper()
    text = f"{k}) {q['options'][k]}" if k in q.get("options", {}) else (answer or "").strip()
    if note:
        text += f" — {note}"
    q.update(
        answer=text, answered_by=by, answered_at=time.strftime("%Y-%m-%d %H:%M"), general=general
    )
    q_save(q)
    bd_close(q["db"], q["id"], f"Answered ({by}): {text[:200]}")
    if q.get("mirror"):
        bd_close(q["mirror"]["db"], q["mirror"]["id"], f"Answered ({by}): {text[:200]}")
    if general:
        add_pending_decision(q, text)
    log(f"{q['id']} answered ({by}): {text}")
    emit("answered", question=q, by=by)


# ------------------------------------------------------------------ decisions
# General answers take effect at once and get a documentation ticket, so they reach
# the repo through a reviewed branch, never by a direct commit to the base branch.


def add_pending_decision(q, text):
    target = C.system if q.get("mirror") or q["db"] == C.system else q["db"]
    role = "system-arch" if target == C.system else "arch"
    entry = f"{q['question']} → {text}"
    doc = bd_create(
        target,
        f"Document decision from {q['id']}",
        f"A question was answered with project-wide effect:\n\n- {entry}\n\n"
        "Record it: one line in the decisions file, or an ADR if it is an "
        "architecture decision (a new ADR if it changes an accepted one).",
        [f"role:{role}", "branch:docs"],
        3,
        itype="chore",
    )
    C.pending.mkdir(parents=True, exist_ok=True)
    with (C.pending / f"{target}.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"doc_ticket": doc, "text": entry}, ensure_ascii=False) + "\n")


def pending_decisions(db):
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


def _dbs_for(db):
    return [db] if db == C.system else [C.system, db]


def decisions_text(db):
    parts = []
    for d in _dbs_for(db):
        f = C.repos[d].get("decisions_file")
        path = repo_path(d) / f if f else None
        label = "System decisions" if d == C.system else f"Decisions in {d}"
        if path and path.exists():
            parts.append(f"### {label}\n{path.read_text(encoding='utf-8')[-5000:]}")
        pend = pending_decisions(d)
        if pend:
            parts.append(
                f"### {label} (answered, not yet documented)\n" + "\n".join(f"- {t}" for t in pend)
            )
    return "\n\n".join(parts)


def memories_text(db):
    """`bd remember` entries; unreviewed, so shown as notes and never as rules."""
    parts = []
    for d in _dbs_for(db):
        try:
            m = bd(d, "memories", js=True, check=False)
        except (json.JSONDecodeError, subprocess.CalledProcessError):
            continue
        if isinstance(m, list):
            m = {
                e.get("key", "?"): e.get("value") or e.get("body", "")
                for e in m
                if isinstance(e, dict)
            }
        if isinstance(m, dict) and m:
            parts.append(f"### {d}\n" + "\n".join(f"- `{k}`: {str(v)[:400]}" for k, v in m.items()))
    return "\n\n".join(parts)
