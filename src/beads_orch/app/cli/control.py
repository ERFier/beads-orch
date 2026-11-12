"""The orch control commands (legacy-dissolution P2-13)."""

from __future__ import annotations

import getpass
import sys
from datetime import UTC, datetime

from ...adapters import strategies
from ...adapters.beads import tracker
from ...core.dispatch import check_change_name
from ...core.text import clean_reason, one_line
from ...platform import journal
from ...platform.config import (
    C,
    all_dbs,
    repo_path,
)
from ...platform.util import utc_z
from ...store.state import (
    dispatch_pause,
    load_state,
    pause_end,
    save_state,
)
from .. import admission as _admission
from ..gitops import _ID_OK
from ..readmodel import find_db
from .candidates import (
    _note_unranked,
)


def cmd_unpause(a) -> int:
    s = load_state()
    sec = s.get("paused")
    if not isinstance(sec, dict):
        sec = s["paused"] = {}
    names = sorted(sec) if a.provider is None else [a.provider] if a.provider in sec else []
    for p in names:
        entry = sec.pop(p)
        provider = one_line(str(p), 64)
        cls = entry.get("cls") if isinstance(entry, dict) else None
        if cls == "manual":
            by = one_line(str(entry.get("by", "")), 64)
            print(f"unpaused {provider} (manual, set by {by})")
        elif isinstance(cls, str) and cls:
            print(f"unpaused {provider} ({one_line(cls, 64)})")
        else:
            print(f"unpaused {provider}")
    ended = bool(names)
    if a.provider is None and "dispatch_pause" in s:
        pause = dispatch_pause(s, datetime.now(UTC))
        s.pop("dispatch_pause")
        if pause is not None:
            print(f"dispatch resumed (set by {one_line(pause['by'], 64)})")
        else:
            print("dispatch resumed")
        ended = True
    if not ended:
        print("nothing paused")
    save_state(s)
    return 0


def _caller() -> str:
    try:
        return one_line(getpass.getuser(), 64) or "unknown"
    except Exception:  # noqa: BLE001 - any failure of the user lookup means unknown
        return "unknown"


def cmd_drain(a) -> int:
    s = load_state()
    entry = _admission.set_drain(s, _caller(), a.reason)
    save_state(s)
    why = f": {entry['reason']}" if entry["reason"] else ""
    print(f"draining: no new work starts; started work finishes{why}")
    return 0


def cmd_undrain(a) -> int:
    s = load_state()
    if not _admission.clear_drain(s):
        print("not draining")
        return 0
    save_state(s)
    print("drain ended")
    return 0


def cmd_pause(a) -> int:
    if a.provider and a.all_:
        print("orch pause: give a provider or --all, not both", file=sys.stderr)
        return 2
    if not a.provider and not a.all_:
        print(a.pause_usage, end="", file=sys.stderr)
        return 2
    providers = sorted({strategies.provider_of(t) for t in C.tools})
    if not a.all_ and a.provider not in providers:
        print(
            f"orch pause: unknown provider {one_line(a.provider, 80)!r}; "
            f"configured providers: {', '.join(providers) or 'none'}"
        )
        return 1
    now = datetime.now(UTC)
    try:
        end = pause_end(a.for_, a.until, now)
    except ValueError as e:
        print(f"orch pause: {e}", file=sys.stderr)
        return 1
    try:
        by = one_line(getpass.getuser(), 64) or "unknown"
    except Exception:  # noqa: BLE001 - any failure of the user lookup means unknown
        by = "unknown"
    s = load_state()
    since = utc_z(now)
    if a.all_:
        s["dispatch_pause"] = {
            "by": by,
            "since": since,
            "until": end.isoformat() if end else None,
            "reason": clean_reason(a.reason),
        }
    else:
        if not isinstance(s.get("paused"), dict):
            s["paused"] = {}
        s["paused"][a.provider] = {
            "cls": "manual",
            "until": end.isoformat() if end else None,
            "detail": clean_reason(a.reason),
            "by": by,
            "since": since,
            "step": 0,
            "notified": True,
            "expired": False,
        }
    save_state(s)
    if end is None:
        when = "orch unpause"
    else:
        local = end.astimezone()
        same_day = local.date() == now.astimezone().date()
        when = local.strftime("%H:%M" if same_day else "%Y-%m-%d %H:%M")
    print(f"dispatch paused until {when}" if a.all_ else f"paused {a.provider} until {when}")
    return 0


def _check_ticket_id(tid: str) -> None:
    if not _ID_OK.fullmatch(tid) or tid.startswith(("-", ".", "/")) or ".." in tid:
        print(f"invalid ticket id: {tid!r}")
        raise SystemExit(1)


def _expedite_target(a) -> tuple[str, str]:
    """Validate the argument and --repo; return (kind, id). Nothing else runs before this."""
    if a.change is not None:
        try:
            kind, ident = "change", check_change_name(a.change)
        except ValueError:
            print(f"invalid change name: {a.change!r}")
            raise SystemExit(1) from None
    else:
        _check_ticket_id(a.ticket)
        kind, ident = "ticket", a.ticket
    if a.repo is not None and a.repo not in C.repos:
        print(f"Unknown repo {a.repo!r}.")
        raise SystemExit(1)
    return kind, ident


def _change_dir_ok(db: str, name: str) -> bool:
    changes = repo_path(db) / "openspec" / "changes"
    folder = changes / name
    return folder.is_dir() and folder.resolve().parent == changes.resolve()


def _expedite_db(a, kind: str, ident: str, s: dict) -> str:
    if kind == "ticket":
        db = a.repo if a.repo is not None else find_db(ident, s)
        row = (tracker(db).get(ident, check=False) or {}) if db else {}
        if not db or row.get("id") != ident:
            print(f"Unknown ticket {ident}.")
            raise SystemExit(1)
        if row.get("status") == "closed":
            print(f"{ident} is closed; nothing to expedite.")
            raise SystemExit(1)
        return db
    dbs = [a.repo] if a.repo is not None else all_dbs()
    found = [d for d in dbs if _change_dir_ok(d, ident)]
    if not found:
        print(f"Unknown change {ident}.")
        raise SystemExit(1)
    if len(found) > 1:
        print(f"Change {ident} exists in {', '.join(found)}; give --repo.")
        raise SystemExit(1)
    return found[0]


def _marks(s: dict) -> list:
    marks = s.get("expedited")
    return marks if isinstance(marks, list) else []


def _is_mark(m, db: str | None, kind: str, ident: str) -> bool:
    return (
        isinstance(m, dict)
        and m.get("kind") == kind
        and m.get("id") == ident
        and (db is None or m.get("db") == db)
    )


def cmd_expedite(a) -> int:
    kind, ident = _expedite_target(a)
    s = load_state()
    db = _expedite_db(a, kind, ident, s)
    marks = _marks(s)
    if any(_is_mark(m, db, kind, ident) for m in marks):
        print(f"{ident} is already expedited.")
        return 0
    since = journal.iso(datetime.now(UTC))
    s["expedited"] = [*marks, {"db": db, "kind": kind, "id": ident, "since": since}]
    save_state(s)
    print(f"Expedited {ident} ({db}).")
    if kind == "ticket":
        _note_unranked(s, [ident])
    return 0


def cmd_unexpedite(a) -> int:
    kind, ident = _expedite_target(a)
    s = load_state()
    marks = _marks(s)
    hit = next((m for m in marks if _is_mark(m, a.repo, kind, ident)), None)
    if hit is None:
        print(f"{ident} is not expedited.")
        return 0
    s["expedited"] = [m for m in marks if m is not hit]
    save_state(s)
    print(f"Unexpedited {ident} ({hit.get('db')}).")
    return 0
