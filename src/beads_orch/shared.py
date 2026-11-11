"""Shared state in Beads (ADR-0081): orch's instance id and the shared ticket record."""

from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
from collections.abc import Iterable
from pathlib import Path

from .platform import util
from .platform.config import C
from .platform.util import log, utc_z

INSTANCE_RE = re.compile(r"^orch-[0-9a-f]{12}$")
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
_cache: dict[str, str] = {}
_last_written: dict[str, str] = {}
_retry: set[str] = set()
_review_of: dict[str, str] = {}  # the mapping is dropped when the review ends; the record keeps it
_unsupported: set[str] = set()


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def known_instance_id() -> str | None:
    """The id `<data>/instance` already holds, or None; creates nothing (read-only commands)."""
    data = getattr(C, "data", None)
    if data is None:  # no workspace loaded
        return None
    key = str(data / "instance")
    if key not in _cache:
        found = _read(data / "instance")
        if found is None or not INSTANCE_RE.match(found):
            return None
        _cache[key] = found
    return _cache[key]


def instance_id() -> str:
    """The id `orch-<12 hex>` in `<data>/instance`, created once and cached per process."""
    data = getattr(C, "data", None)
    if data is None:  # no workspace loaded: an id for this process only
        return _cache.setdefault("", "orch-" + secrets.token_hex(6))
    path = data / "instance"
    key = str(path)
    if key in _cache:
        return _cache[key]
    data.mkdir(parents=True, exist_ok=True)
    found = _read(path)
    tmp = path.with_name(f"instance.{os.getpid()}.tmp")
    if found is None:
        # Fill a private file, then link it into place: a reader never sees an empty `instance`.
        new = "orch-" + secrets.token_hex(6)
        tmp.write_text(new + "\n", encoding="utf-8")
        try:
            os.link(tmp, path)
        except FileExistsError:  # another orch process created it first
            found = _read(path)
        else:
            _cache[key] = new
            return new
        finally:
            tmp.unlink(missing_ok=True)
    if found is not None and INSTANCE_RE.match(found):
        _cache[key] = found
        return found
    new = "orch-" + secrets.token_hex(6)
    util.atomic_write(path, new + "\n")
    log(f"{path}: not an instance id, replaced by {new}")
    _cache[key] = new
    return new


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
    from .store.tickets import _thaw

    entry: dict = {}
    for f in SHARED_FIELDS:
        if isinstance(raw, dict):
            if f not in raw:
                continue
        elif getattr(rec, f) is None and f not in _ALWAYS:
            continue
        entry[f] = _thaw(getattr(rec, f))
    return entry


def write(changed: Iterable[str], s: dict) -> None:
    """Write the shared record of each changed ticket key to Beads; never raises (Decision 4).

    Runs after the state lock is released. Keys whose write failed are tried again at the next
    call; a record equal to the one last written by this process is not written again.
    """
    from . import beads  # beads imports this module for the instance id

    if not isinstance(s, dict) or not isinstance(s.get("tickets"), dict):
        return
    from .store.tickets import tickets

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
            beads.set_metadata(db, tid, METADATA_KEY, text)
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


def migrate(s: dict) -> None:
    """Write the record of each open or hold-labelled closed ticket without one (Decision 7).

    Per database without `beads_migrated[<db>]`; the marker is set only when every write
    succeeded, so a failed write is retried at the next start. `state.json` keeps its records.
    """
    from . import beads
    from .platform.config import all_dbs

    if not isinstance(s.get("tickets"), dict):
        return
    from .store.tickets import tickets

    repo = tickets(s)
    held = {f"{r.ref.db}:{r.ref.key}" for r in repo.tickets()}
    done = s.get("beads_migrated")
    if not isinstance(done, dict):
        done = s["beads_migrated"] = {}
    try:
        dbs = all_dbs()
    except Exception as error:  # noqa: BLE001 - a missing workspace never stops the loop
        log(f"state: migration skipped: {error}")
        return
    for db in dbs:
        if db in done:
            continue
        rows: list = []
        if any(k.startswith(f"{db}:") for k in held):
            try:
                rows = beads.open_issues(db) + beads.closed_with_labels(
                    db, sorted(beads.HOLD_LABELS)
                )
            except Exception as error:  # noqa: BLE001 - a failing bd read never stops the loop
                log(f"state: migration of {db} skipped: {error}")
                continue
        todo = []
        for row in rows:
            tid = row.get("id") if isinstance(row, dict) else None
            k = f"{db}:{tid}"
            if isinstance(tid, str) and k in held and parse(row) is None:
                todo.append(k)
        write(todo, s)
        if any(k in _retry or k not in _last_written for k in todo) or db in _unsupported:
            continue
        done[db] = utc_z()
        log(f"state: {len(todo)} ticket records of {db} written to Beads")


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
    from .platform.config import repo_path
    from .platform.util import git

    try:
        done = git("check-ref-format", "--branch", name, cwd=repo_path(db), check=False)
    except (OSError, KeyError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def adopt(s: dict, db: str, row: dict) -> None:
    """Merge the row's valid `orch` record into the local ticket record (Decision 3)."""
    record = parse(row)
    tid = row.get("id") if isinstance(row, dict) else None
    if not record or not isinstance(tid, str) or not tid:
        return
    from .store.tickets import tickets

    repo = tickets(s)
    before = repo.get(db, tid)
    fresh = before is None or not before.history
    rec = repo.ticket(db, tid)
    k = f"{db}:{tid}"
    changes: dict = {}
    for f in _COUNTERS:
        if f not in record:
            continue
        local = getattr(rec, f)
        local = local if _is_int(local) else 0
        if record[f] > local:
            changes[f] = record[f]
        elif record[f] < local and (k, f) not in _logged:
            _logged.add((k, f))
            log(f"state: {tid} {f} in Beads ({record[f]}) below local ({local}); kept {local}")
    name = record.get("branch")
    if isinstance(name, str) and name != rec.branch:
        if rec.branch is None and _branch_ok(db, tid, name):
            changes["branch"] = name
        else:
            from .core.text import one_line

            log(f"state: {tid} branch {one_line(name, 80)!r} in Beads ignored")
    if fresh:
        for f in ("history", "findings", "sent_back"):
            if f in record:
                changes[f] = (
                    {"tree": record[f]["tree"], "base": record[f]["base"]}
                    if f == "sent_back"
                    else record[f]
                )
    from .store.tickets import _thaw

    changes = {f: v for f, v in changes.items() if _thaw(getattr(rec, f)) != v}
    if changes:
        repo.put(rec.evolve(**changes))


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
    from .core.text import one_line

    log(f"{rid}: review_of {one_line(value, 80)} is not its parent; ignored")
    return None
