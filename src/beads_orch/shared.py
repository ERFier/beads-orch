"""Shared state in Beads (ADR-0081): orch's instance id and the shared ticket record."""

from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
from collections.abc import Iterable
from pathlib import Path

from .config import C
from .util import log

INSTANCE_RE = re.compile(r"^orch-[0-9a-f]{12}$")
SHARED_FIELDS = (
    "attempts",
    "review_rounds",
    "sendbacks",
    "replans",
    "history",
    "findings",
    "branch",
    "sent_back",
    "questions_at_replan",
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
    tmp.write_text(new + "\n", encoding="utf-8")
    os.replace(tmp, path)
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


def write(changed: Iterable[str], s: dict) -> None:
    """Write the shared record of each changed ticket key to Beads; never raises (Decision 4).

    Runs after the state lock is released. Keys whose write failed are tried again at the next
    call; a record equal to the one last written by this process is not written again.
    """
    from . import beads  # beads imports this module for the instance id

    tickets = s.get("tickets") if isinstance(s, dict) else None
    if not isinstance(tickets, dict):
        return
    reviews = s.get("reviews")
    if not isinstance(reviews, dict):
        reviews = {}
    keys = sorted(set(changed) | _retry)
    for k in keys:
        entry = tickets.get(k)
        db, _, tid = k.partition(":")
        if not isinstance(entry, dict) or not tid:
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
