"""Question records over the question folder `C.qdir`, one JSON file per question (ADR-0136).

`FileQuestions` is the only code that reads or writes the files. It keeps no cache and reads
`C.qdir` at call time. Writes go through `util.atomic_write` under the state lock; the store
never calls `save_state`. Module-level imports stay at `core`, `ports`, `config` and `util`;
`statelock.state_lock` is imported inside the writing function.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from ..core.units import QuestionMirror, QuestionRecord, StaleRecord
from ..platform.config import C
from ..platform.util import atomic_write, log
from ._fields import malformed, read_fields

#: Question field -> kind of its stored value (see `_fields.valid`).
_KINDS: dict[str, str] = {
    "db": "str",
    "id": "str",
    "blocks": "str?",
    "question": "str?",
    "context": "str?",
    "options": "map?",
    "suggest": "str?",
    "answerer": "str?",
    "asked_for": "str?",
    "asked_at": "str?",
    "answer": "str?",
    "answered_by": "str?",
    "answered_at": "str?",
    "general": "bool?",
    "mirror": "map?",
    "triage_role": "str?",
    "notify_deferred": "bool?",
    "stop": "str?",
    "reused_from": "str?",
    "opus_note": "str?",
}

#: File names already logged as unreadable in this process.
_SKIPPED: set[str] = set()


def _file(db: str, qid: str) -> Path:
    return C.qdir / f"{db}__{qid}.json"


def question_from(raw: object) -> QuestionRecord | None:
    """The record of a stored dict; None when it has no string `db` and `id`."""
    if not isinstance(raw, dict):
        return None
    db, qid = raw.get("db"), raw.get("id")
    if not isinstance(db, str) or not isinstance(qid, str):
        return None
    entry_key = f"question:{db}:{qid}"
    f = read_fields(entry_key, raw, _KINDS)
    options = f["options"] or {}
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in options.items()):
        malformed(entry_key, "options", options)
        options = {}
    mirror = None
    if f["mirror"] is not None:
        m = f["mirror"]
        if isinstance(m.get("db"), str) and isinstance(m.get("id"), str):
            mirror = QuestionMirror(m["db"], m["id"])
        else:
            malformed(entry_key, "mirror", m)
    values: dict[str, Any] = {n: f[n] for n in _KINDS if n not in ("db", "id", "options", "mirror")}
    values["blocks"] = values["blocks"] or ""
    values["question"] = values["question"] or ""
    return QuestionRecord(
        db=db,
        id=qid,
        options=options,
        mirror=mirror,
        version=f["version"],
        schema=f["schema"],
        extra=f["extra"],
        _present=frozenset(n for n in QuestionRecord._STORED if n in raw),
        **values,
    )


def _load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _disk_version(path: Path) -> int:
    """0 for no file (or one that is not an object); a file without a version reads as 1."""
    raw = _load(path)
    if not isinstance(raw, dict):
        return 0
    v = raw.get("version")
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 1 else 1


def _write(record: QuestionRecord) -> QuestionRecord:
    C.qdir.mkdir(parents=True, exist_ok=True)
    text = json.dumps(record.stored(), indent=2, ensure_ascii=False)
    atomic_write(_file(record.db, record.id), text)
    return record


class FileQuestions:
    """`QuestionRepository` over `C.qdir`."""

    def get(self, db: str, qid: str) -> QuestionRecord | None:
        return question_from(_load(_file(db, qid)))

    def questions(
        self, db: str | None = None, blocks: str | None = None
    ) -> Iterator[QuestionRecord]:
        if not C.qdir.exists():
            return
        for p in sorted(C.qdir.glob("*.json")):
            raw = _load(p)
            if not isinstance(raw, dict):
                if p.name not in _SKIPPED:
                    _SKIPPED.add(p.name)
                    log(f"questions: {p.name} unreadable; skipped")
                continue
            rec = question_from(raw)
            if rec is None or (db is not None and rec.db != db):
                continue
            if blocks is not None and rec.blocks != blocks:
                continue
            yield rec

    def find(self, any_id: str) -> QuestionRecord | None:
        for q in self.questions():
            if any_id == q.id or (q.mirror is not None and any_id == q.mirror.id):
                return q
        return None

    def of_ticket(self, db: str, tid: str) -> QuestionRecord | None:
        for q in self.questions():
            m = q.mirror
            if (q.db == db and q.id == tid) or (m is not None and m.db == db and m.id == tid):
                return q
        return None

    def put(self, record: QuestionRecord) -> QuestionRecord:
        from ..platform.statelock import state_lock

        with state_lock():
            held = _disk_version(_file(record.db, record.id))
            if record.version != held + 1:
                raise StaleRecord(
                    f"question:{record.db}:{record.id}: held version {held}, "
                    f"write has version {record.version}"
                )
            return _write(record)

    def update(
        self,
        db: str,
        qid: str,
        change: Callable[[QuestionRecord | None], QuestionRecord | None],
    ) -> QuestionRecord | None:
        from ..platform.statelock import state_lock

        path = _file(db, qid)
        with state_lock():
            new = change(question_from(_load(path)))
            if new is None:
                return None
            return _write(dataclasses.replace(new, version=_disk_version(path) + 1))

    def claim(self, db: str, qid: str) -> QuestionRecord | None:
        def release(q: QuestionRecord | None) -> QuestionRecord | None:
            if q is None or q.notify_deferred is not True or q.answer:
                return None
            return q.released()

        return self.update(db, qid, release)


def questions() -> FileQuestions:
    """Build the repository."""
    return FileQuestions()
