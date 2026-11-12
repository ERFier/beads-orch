"""The shared ticket record in Beads (ADR-0081): its format and its writer.

The one Beads call of `write`, the metadata setter, is bound by `app.shared` when it is imported
(`bind_metadata_writer`); store may not import an adapter (legacy-dissolution P2-6).
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Iterable

from ..platform.util import log

SHARED_FIELDS = (
    "attempts",
    "review_rounds",
    "sendbacks",
    "conflict_sendbacks",
    "replans",
    "history",
    "findings",
    "branch",
    "sent_back",
    "questions_at_replan",
)
_ALWAYS = (
    "attempts",
    "review_rounds",
    "sendbacks",
    "conflict_sendbacks",
    "replans",
    "history",
    "findings",
    "branch",
)
HISTORY_KEEP = 20
MAX_BYTES = 16 * 1024
METADATA_KEY = "orch"
_last_written: dict[str, str] = {}
_retry: set[str] = set()
_review_of: dict[str, str] = {}  # the mapping is dropped when the review ends; the record keeps it
_unsupported: set[str] = set()


def _dump(record: dict) -> str:
    return json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def record_of(entry: dict, review_of: str | None = None) -> str:
    """The text of the `orch` metadata for one ticket record (ADR-0081 Decision 2)."""
    record: dict = {"v": 1}
    for field in SHARED_FIELDS:
        if field in entry:
            record[field] = entry[field]
    if review_of is not None:
        record["review_of"] = review_of
    history = record.get("history")
    if isinstance(history, list):
        record["history"] = history[-HISTORY_KEEP:]
    text = _dump(record)
    while len(text.encode("utf-8")) > MAX_BYTES and record.get("history"):
        record["history"] = record["history"][1:]  # the oldest entry goes first
        text = _dump(record)
    findings = record.get("findings")
    if len(text.encode("utf-8")) > MAX_BYTES and isinstance(findings, str):
        over = len(text.encode("utf-8")) - MAX_BYTES
        keep = findings.encode("utf-8")[: max(0, len(findings.encode("utf-8")) - over)]
        record["findings"] = keep.decode("utf-8", errors="ignore")
        text = _dump(record)
        while len(text.encode("utf-8")) > MAX_BYTES and record["findings"]:
            record["findings"] = record["findings"][:-1]  # escapes made it longer than counted
            text = _dump(record)
    return text


def _entry_of(rec: object, raw: object) -> dict:
    """The shared fields of a ticket record as the plain entry `record_of` reads.

    Presence follows the stored entry `raw`, so the written text matches the stored one; values
    come from the record, thawed to plain dicts and lists for JSON.
    """
    from .tickets import _thaw

    entry: dict = {}
    for f in SHARED_FIELDS:
        if isinstance(raw, dict):
            if f not in raw:
                continue
        elif getattr(rec, f) is None and f not in _ALWAYS:
            continue
        entry[f] = _thaw(getattr(rec, f))
    return entry


#: (db, ticket, key, value) -> None; `app.shared` binds `bd.set_metadata`.
_set_metadata: Callable[[str, str, str, str], None] | None = None


def bind_metadata_writer(fn: Callable[[str, str, str, str], None]) -> None:
    """Bind the Beads metadata setter that `write` uses."""
    global _set_metadata
    _set_metadata = fn


def write(changed: Iterable[str], s: dict) -> None:
    """Write the shared record of each changed ticket key to Beads; never raises (Decision 4).

    Runs after the state lock is released. Keys whose write failed are tried again at the next
    call; a record equal to the one last written by this process is not written again.
    """
    set_metadata = _set_metadata
    if set_metadata is None:  # no app module imported: keep the keys for a later call
        if not _retry:
            log("state: shared record writer not bound; shared state stays local for now")
        _retry.update(changed)
        return
    if not isinstance(s, dict) or not isinstance(s.get("tickets"), dict):
        return
    from .tickets import tickets

    repo = tickets(s)
    reviews = s.get("reviews")
    if not isinstance(reviews, dict):
        reviews = {}
    keys = sorted(set(changed) | _retry)
    for k in keys:
        db, _, tid = k.partition(":")
        rec = repo.get(db, tid) if tid else None
        entry = _entry_of(rec, s["tickets"].get(k)) if rec is not None else None
        if entry is None:
            _retry.discard(k)
            continue
        if db in _unsupported:
            continue
        try:
            mapped = reviews.get(k)
            if isinstance(mapped, str):
                _review_of[k] = mapped
            text = record_of(entry, _review_of.get(k))
            if _last_written.get(k) == text:
                _retry.discard(k)
                continue
            set_metadata(db, tid, METADATA_KEY, text)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            # a failing bd write never stops the loop
            err = (getattr(error, "stderr", "") or "") + (getattr(error, "stdout", "") or "")
            if isinstance(error, subprocess.CalledProcessError) and "unknown flag" in err:
                _unsupported.add(db)
                _retry.discard(k)
                log(f"state: bd in {db} has no --set-metadata; shared state stays local")
                continue
            reason = " ".join((err or str(error) or type(error).__name__).split())[:200]
            log(f"state: {tid} not written to Beads: {reason}")
            _retry.add(k)
            continue
        _last_written[k] = text
        _retry.discard(k)


_COUNTERS = (
    "attempts",
    "review_rounds",
    "sendbacks",
    "conflict_sendbacks",
    "replans",
    "questions_at_replan",
)
_logged: set[tuple[str, str]] = set()


def _is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _field_ok(field: str, v: object) -> bool:
    if field in _COUNTERS:
        return _is_int(v)
    if field == "history":
        return isinstance(v, list) and all(isinstance(h, str) for h in v)
    if field in ("findings", "branch"):
        return v is None or isinstance(v, str)
    if field == "sent_back":
        return (
            isinstance(v, dict)
            and isinstance(v.get("tree"), str)
            and isinstance(v.get("base"), str)
        )
    return field == "review_of" and isinstance(v, str)


def parse(row: dict) -> dict | None:
    """The valid fields of the `orch` metadata of a row (Decision 2), or None; never raises."""
    if not isinstance(row, dict):
        return None
    meta = row.get("metadata")
    raw = meta.get("orch") if isinstance(meta, dict) else None
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (ValueError, RecursionError):
            log(f"{row.get('id')}: orch metadata is not JSON; ignored")
            return None
    if raw is None:
        return None
    if not isinstance(raw, dict) or type(raw.get("v")) is not int or raw["v"] != 1:
        log(f"{row.get('id')}: orch metadata is not a version 1 record; ignored")
        return None
    return {f: raw[f] for f in (*SHARED_FIELDS, "review_of") if f in raw and _field_ok(f, raw[f])}


def _branch_ok(db: str, tid: str, name: str) -> bool:
    last = name.rpartition("/")[2]
    if name.startswith("-") or not (last == tid or last.startswith(tid + "-")):
        return False
    from ..platform.config import repo_path
    from ..platform.util import git

    try:
        done = git("check-ref-format", "--branch", name, cwd=repo_path(db), check=False)
    except (OSError, KeyError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def review_of(row: dict) -> str | None:
    """`review_of` of the row's record, only when the row id is `<review_of>.<n>`."""
    record = parse(row)
    value = record.get("review_of") if record else None
    if value is None:
        return None
    rid = row.get("id")
    head, dot, tail = rid.rpartition(".") if isinstance(rid, str) else ("", "", "")
    if dot and tail.isdigit() and head == value:
        return value
    from ..core.text import one_line

    log(f"{rid}: review_of {one_line(value, 80)} is not its parent; ignored")
    return None
