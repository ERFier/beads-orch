"""Dispatcher state, questions, pending decisions and Beads memories."""

from __future__ import annotations

import contextlib
import contextvars
import copy
import json
import os
import re
import subprocess
import time
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from datetime import time as datetime_time

from . import util
from .beads import bd_close, bd_create, ensure_ticket, issue, label_add, label_rm, label_value
from .config import C, is_system_level, key, repo_path, root_of
from .flow import one_line
from .hooks import Feature, emit, register_feature
from .util import log

# ------------------------------------------------------------------ state

_DICT_SECTIONS = (
    "tickets",
    "reviews",
    "pending_reviews",
    "wps",
    "index",
    "specs",
    "paused",
    "candidates",
    "pipeline",
    "pipeline_requests",
    "release_pipeline",
    "release_requests",
    "release_triggers",
    "release_requested",
    "follow_ups",
    "approvals",
    "runs",
    "ids",
    "decisions",
    "beads_migrated",
    "outbox",
)

OID_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
ID_PREFIX_RE = re.compile(r"[A-Z]{1,8}-?")


@dataclass(frozen=True)
class IdNumber:
    value: int
    width: int


ID_GAP = 100


def counted_top(numbers: Iterable[IdNumber]) -> IdNumber | None:
    """The highest number reached counting up from 0 without a gap above ID_GAP (ADR-0055)."""
    first: dict[int, IdNumber] = {}
    for number in numbers:
        first.setdefault(number.value, number)
    top: IdNumber | None = None
    previous = 0
    for value in sorted(first):
        if value - previous > ID_GAP:
            break
        top = first[value]
        previous = value
    return top


PAUSE_STEPS_MAX = 3
PAUSE_HORIZON = timedelta(days=8, hours=1)
_MALFORMED: set[str] = set()


def pause_end(for_: str | None, until: str | None, now: datetime) -> datetime | None:
    """The aware UTC pause end, or None; invalid input raises a user-facing ValueError."""
    if for_ is not None:
        match = re.fullmatch(r"([1-9][0-9]{0,4})([mhd])", for_)
        if match is None:
            raise ValueError(f"--for must be <n>m, <n>h or <n>d with n >= 1, got {for_!r}")
        units = {"m": "minutes", "h": "hours", "d": "days"}
        end = now + timedelta(**{units[match[2]]: int(match[1])})
    elif until is not None:
        match = re.fullmatch(r"([01][0-9]|2[0-3]):([0-5][0-9])", until)
        if match is not None:
            today = now.astimezone().date()
            clock = datetime_time(int(match[1]), int(match[2]))
            end = datetime.combine(today, clock).astimezone()
            if end <= now:
                end = datetime.combine(today + timedelta(days=1), clock).astimezone()
        else:
            try:
                if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}", until) is None:
                    raise ValueError
                end = datetime.strptime(until, "%Y-%m-%dT%H:%M").astimezone()
            except (ValueError, OverflowError):
                raise ValueError(
                    f"--until must be HH:MM or YYYY-MM-DDTHH:MM (local time), got {until!r}"
                ) from None
    else:
        return None
    try:
        end = end.astimezone(UTC)
        local_end = end.astimezone().strftime("%Y-%m-%d %H:%M")
    except (ValueError, OverflowError):
        raise ValueError(
            f"--until must be HH:MM or YYYY-MM-DDTHH:MM (local time), got {until!r}"
        ) from None
    if end <= now:
        raise ValueError(f"the end {local_end} (local) is in the past")
    if end > now + PAUSE_HORIZON:
        raise ValueError(f"the end {local_end} (local) is beyond the pause horizon of 8 days")
    return end


_DROPPED_CATEGORIES = frozenset({"Cc", "Cf", "Cn", "Co", "Cs", "Zl", "Zp"})


def clean_reason(text: object) -> str:
    """Remove Unicode C* characters and the line and paragraph separators (Zl, Zp), strip and
    cut to 200; None becomes empty."""
    if text is None:
        return ""
    cleaned = "".join(c for c in str(text) if unicodedata.category(c) not in _DROPPED_CATEGORIES)
    return cleaned.strip()[:200]


def _section(d, name: str) -> dict:
    """The dict section `name` of `d`, or {} when it is missing or not a dict."""
    sec = d.get(name) if isinstance(d, dict) else None
    return sec if isinstance(sec, dict) else {}


current_job: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "current_job", default=None
)


def add_run(s, job_id: str, entry: dict) -> None:
    """Record a running job in s["runs"] (written by the next save_state)."""
    if not isinstance(s.get("runs"), dict):
        s["runs"] = {}
    s["runs"][job_id] = entry


def remove_run(s, job_id: str) -> None:
    """Drop a job from s["runs"]; a missing entry is fine."""
    if isinstance(s.get("runs"), dict):
        s["runs"].pop(job_id, None)


def is_new(entry: object) -> bool:
    """Whether a `runs` entry marks running new work: `new` is exactly True (REQ-548)."""
    return isinstance(entry, dict) and entry.get("new") is True


def runs(s) -> dict[str, dict]:
    """The well-formed entries of s["runs"]: dicts whose tid and db are a str or None."""
    return {
        k: e
        for k, e in _section(s, "runs").items()
        if isinstance(e, dict)
        and all(e.get(f) is None or isinstance(e.get(f), str) for f in ("tid", "db"))
    }


def valid_approval(e: object) -> bool:
    """A dict with exactly the str keys by, at, tip and tip matching OID_RE."""
    return (
        isinstance(e, dict)
        and set(e) == {"by", "at", "tip"}
        and all(isinstance(v, str) for v in e.values())
        and OID_RE.fullmatch(e["tip"]) is not None
    )


def approval_of(s: dict, db: str, tid: str) -> dict | None:
    """The valid `approvals` entry of db:tid, else None; never raises."""
    e = _section(s, "approvals").get(key(db, tid))
    return e if valid_approval(e) else None


def _aware(value: object) -> datetime | None:
    """`value` parsed with fromisoformat to an aware time, else None."""
    try:
        parsed = datetime.fromisoformat(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo is not None and parsed.utcoffset() is not None else None


def dispatch_pause(s: dict, now: datetime) -> dict | None:
    """{"by", "since", "until": aware datetime | None, "reason", "active": bool} for a
    well-formed s["dispatch_pause"], else None; never raises (ADR-0030 Decision 5)."""
    if not isinstance(s, dict) or "dispatch_pause" not in s:
        return None
    raw = s["dispatch_pause"]
    until = None
    ok = (
        isinstance(raw, dict)
        and "until" in raw
        and all(isinstance(raw.get(k), str) for k in ("by", "since", "reason"))
        and _aware(raw["since"]) is not None
    )
    if ok and raw.get("until") is not None:
        until = _aware(raw["until"])
        try:
            ok = until is not None and until <= now + PAUSE_HORIZON
        except TypeError:
            ok = False
    if not ok:
        if "dispatch_pause" not in _MALFORMED:
            _MALFORMED.add("dispatch_pause")
            log("state: malformed dispatch_pause; treated as absent")
        return None
    try:
        active = until is None or until > now
    except TypeError:
        active = False
    return {
        "by": raw["by"],
        "since": raw["since"],
        "until": until,
        "reason": raw["reason"],
        "active": active,
    }


def pause_entries(s, now: datetime) -> dict[str, dict]:
    """Normalised copies of s["paused"]; never raises (REQ-78)."""
    out: dict[str, dict] = {}
    for provider, e in _section(s, "paused").items():
        raw = e if isinstance(e, dict) else {}
        cls = raw.get("cls")
        open_ended = cls == "manual" and raw.get("until") is None
        until = None
        try:
            parsed = datetime.fromisoformat(str(raw.get("until")))
            if parsed.tzinfo is not None and parsed.utcoffset() is not None:
                until = parsed
        except (TypeError, ValueError):
            pass
        try:
            too_far = until is not None and until > now + PAUSE_HORIZON
        except TypeError:
            too_far = True
        expired = raw.get("expired") is True
        if (until is None and not open_ended) or too_far:
            expired = True
            if provider not in _MALFORMED:
                _MALFORMED.add(provider)
                log(f"state: malformed pause entry for {provider}; treated as expired")
        step = raw.get("step")
        if isinstance(step, bool) or not isinstance(step, int) or not 0 <= step <= PAUSE_STEPS_MAX:
            step = 0
        detail = raw.get("detail")
        try:
            active = not expired and (open_ended or (until is not None and until > now))
        except TypeError:
            active = False
        out[provider] = {
            "until": until,
            "cls": cls if isinstance(cls, str) else "",
            "detail": detail if isinstance(detail, str) else "",
            "by": raw["by"] if isinstance(raw.get("by"), str) else "",
            "since": raw["since"] if isinstance(raw.get("since"), str) else "",
            "step": step,
            "notified": raw.get("notified") is True,
            "expired": expired,
            "active": active,
        }
    return out


class _State(dict):
    """dict subclass returned by load_state; carries its own merge base as ._base.

    Behaves as a plain dict in every context (json.dumps, iteration, subscript).
    The ._base attribute is a deep copy of the state at load time (refreshed after
    each successful save) so save_state can compute per-entry deltas without a
    module-level registry that would grow without bound.
    """

    _base: dict


def _read_state_doc(who: str) -> dict:
    """The one reader of state.json: {} when missing; RuntimeError when unreadable or no object."""
    try:
        doc = json.loads(C.state_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise RuntimeError(
            f"{who}: cannot read {C.state_file.name}: {clean_reason(str(exc))}"
        ) from None
    if not isinstance(doc, dict):
        raise RuntimeError(f"{who}: cannot read {C.state_file.name}: expected an object")
    return doc


def _write_state_doc(doc: dict) -> None:
    """The one writer of state.json: temp file, then atomic replace."""
    util.atomic_write(C.state_file, json.dumps(doc, indent=2, ensure_ascii=False))


def _rewrite_state(fn: Callable[[dict], dict], who: str) -> None:
    """Under the state lock: read and validate the disk document, write what `fn(disk)` returns."""
    with state_lock():
        _write_state_doc(fn(_read_state_doc(who)))


def load_state() -> _State:
    # No lock: writers replace the file atomically, so a read sees a whole document.
    raw = _read_state_doc("state")
    s = _State(raw)
    for k in ("tickets", "reviews", "wps", "index"):
        s.setdefault(k, {})
    s.setdefault("notified", [])
    if not isinstance(s.get("bd_gc"), dict):
        s["bd_gc"] = {}
    from .decisions import load_map  # lazy: decisions imports approval, which imports state

    s["decisions"] = load_map(s.get("decisions"))
    s._base = copy.deepcopy(dict(s))
    return s


def _acquire_lock(lock_path):
    """Open lock_path with O_CREAT|O_EXCL; retry ≤ 10 s; steal when mtime > 30 s."""
    deadline = time.monotonic() + 10.0
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    while True:
        try:
            return os.open(lock_path, flags, 0o600)
        except FileExistsError:
            try:
                age = time.time() - os.stat(lock_path).st_mtime
            except FileNotFoundError:
                continue
            if age > 30.0:
                # Atomic steal: os.rename gives exactly one concurrent caller ownership.
                # The loser gets OSError and falls through to retry normally, preventing
                # the check-remove-open race where two callers could both acquire the lock.
                steal_tmp = str(lock_path) + f".stealing.{os.getpid()}"
                try:
                    os.rename(lock_path, steal_tmp)
                except OSError:
                    continue
                try:
                    os.remove(steal_tmp)
                except FileNotFoundError:
                    pass
                log(f"state: stealing stale lock ({age:.0f}s old)")
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Could not acquire {lock_path} within 10 s") from None
            time.sleep(0.05)


def _release_lock(lock_path, fd):
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        os.remove(lock_path)
    except FileNotFoundError:
        pass


@contextlib.contextmanager
def state_lock() -> Iterator[None]:
    """Hold the state lock (`state.lock`) for the body; TimeoutError after 10 s."""
    C.data.mkdir(parents=True, exist_ok=True)
    lock_path = C.data / "state.lock"
    fd = _acquire_lock(lock_path)
    try:
        yield
    finally:
        _release_lock(lock_path, fd)


def reserve_ids(
    db: str,
    prefix: str,
    count: int,
    owner: str,
    found: Iterable[IdNumber],
    base_found: Iterable[IdNumber],
    now: str,
) -> list[str]:
    """Read, prune, choose and record ids in one state lock hold (ADR-0051)."""
    printed: list[str] = []

    def update(disk: dict) -> dict:
        ids = _section(disk, "ids").copy()
        base_top = counted_top(base_found)
        remaining: list[IdNumber] = []
        pattern = re.compile(re.escape(f"{db}:{prefix}") + r"(\d{1,6})")
        for name in list(ids):
            match = pattern.fullmatch(name)
            if match is None:
                continue
            digits = match[1]
            number = IdNumber(int(digits), len(digits))
            if base_top is not None and number.value <= base_top.value:
                del ids[name]
            else:
                remaining.append(number)
        highest = counted_top([*found, *remaining])
        start = highest.value + 1 if highest is not None else 1
        width = highest.width if highest is not None else (4 if prefix == "ADR-" else 1)
        if start + count - 1 > 999999:
            raise RuntimeError(f"ids: no {prefix} ids of 6 digits left in {db}")
        printed.extend(f"{prefix}{number:0{width}d}" for number in range(start, start + count))
        for id_ in printed:
            ids[f"{db}:{id_}"] = {"ticket": owner, "at": now}
        disk["ids"] = ids
        return disk

    _rewrite_state(update, "ids")
    return printed


def take_remote_run(db: str, backend: str, cap: int, today: str) -> bool:
    """Count one remote submit of `backend` in `db` for UTC day `today`; False at the cap.

    Reads and writes `remote_runs[db][backend] = {"day", "count"}` in one state lock hold, so the
    count is on disk before the submit (ADR-0079 Decision 7). A malformed entry counts as 0 and
    is rewritten, a new day resets the count, and the write keeps today's entries only.
    """
    allowed = False

    def update(disk: dict) -> dict:
        nonlocal allowed
        old = disk.get("remote_runs")
        runs: dict[str, dict] = {}
        for repo, per in (old if isinstance(old, dict) else {}).items():
            if not isinstance(per, dict):
                continue
            for name, entry in per.items():
                if isinstance(entry, dict) and entry.get("day") == today:
                    runs.setdefault(repo, {})[name] = entry
        entry = runs.get(db, {}).get(backend)
        count = entry.get("count") if entry is not None else 0
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            count = 0
        allowed = count < cap
        if allowed:
            count += 1
        runs.setdefault(db, {})[backend] = {"day": today, "count": count}
        disk["remote_runs"] = runs
        return disk

    _rewrite_state(update, "remote runs")
    return allowed


_ID_SET_FIELDS = ("tickets",)


def _merge_id_sets(base, mine, disk):
    """Base-aware union of two id collections: (mine - removed by mine) | (disk - removed by disk).

    Lists of ids and mappings keyed by id (``tickets`` maps ticket id to task keys) both work;
    order is mine's, then disk's additions. A mapping value mine changed wins, else disk's."""
    removed_mine = {i for i in base if i not in mine}
    removed_disk = {i for i in base if i not in disk}
    keys = [i for i in mine if i not in removed_disk]
    keys += [i for i in disk if i not in mine and i not in removed_mine]
    if not isinstance(mine, dict):
        return keys
    out = {}
    for i in keys:
        mine_changed = i not in base or (i in mine and mine[i] != base[i])
        src = mine if i in mine and (mine_changed or i not in disk) else disk
        out[i] = copy.deepcopy(src[i])
    return out


def _is_id_set(v):
    if isinstance(v, dict):
        return all(isinstance(i, str) for i in v)
    return isinstance(v, list) and all(isinstance(i, str) for i in v)


def _item_key(item):
    """Identity of one list entry: an expedite mark is its db, kind and id; else its JSON."""
    if isinstance(item, dict) and all(isinstance(item.get(f), str) for f in ("db", "kind", "id")):
        return (item["db"], item["kind"], item["id"])
    return json.dumps(item, sort_keys=True, default=str)


def _merge_lists(base, mine, disk):
    """Base-aware union of three lists by entry identity: what mine or disk removed since base
    is gone, what either added stays; mine's version of an entry wins.

    Order of the surviving base entries: if mine kept base's relative order, disk's order is
    used (the operator's reorder survives); if disk kept it or both reordered alike, mine's;
    if both reordered differently, mine's wins and the disk order is reported as lost.
    Entries new on mine stay in their slot of mine's list (the slots of surviving entries are
    refilled in the chosen order); entries new on disk are appended in disk order.
    Returns (merged list, keys dropped from disk, keys kept from disk, lost disk order or
    None as a list of keys)."""
    base_keys = {_item_key(i) for i in base}
    mine_keys = {_item_key(i) for i in mine}
    disk_keys = {_item_key(i) for i in disk}
    removed_mine = base_keys - mine_keys
    removed_disk = base_keys - disk_keys
    alive = base_keys - removed_mine - removed_disk

    def order(items):
        return [k for k in (_item_key(i) for i in items) if k in alive]

    base_o, mine_o, disk_o = order(base), order(mine), order(disk)
    lost = None
    if mine_o == base_o:
        chosen = disk_o
    else:
        chosen = mine_o
        if disk_o != base_o and disk_o != mine_o:
            lost = disk_o
    slots = iter(chosen)
    by_key = {_item_key(i): i for i in mine}
    out = []
    for i in mine:
        k = _item_key(i)
        if k in alive:
            out.append(copy.deepcopy(by_key[next(slots)]))
        elif k not in removed_disk:
            out.append(copy.deepcopy(i))
    out += [
        copy.deepcopy(i)
        for i in disk
        if _item_key(i) not in mine_keys and _item_key(i) not in removed_mine
    ]
    kept = disk_keys - base_keys - mine_keys - removed_mine
    return out, removed_mine & disk_keys, kept, lost


def _entry_conflicts(base, mine, disk) -> list[str]:
    """Entries with one identity that both sides added or changed to different values: mine's
    wins, disk's is dropped (`_merge_lists`)."""
    b = {_item_key(i): i for i in base}
    d = {_item_key(i): i for i in disk}
    out = []
    for i in mine:
        k = _item_key(i)
        if k in d and d[k] != i and i != b.get(k, _MISSING) and d[k] != b.get(k, _MISSING):
            out.append(f"{_name(k)} (kept the saver's {i!r}, dropped disk's {d[k]!r})")
    return out


def _name(key) -> str:
    return key[2] if isinstance(key, tuple) else str(key)


def _id_set_merges(base, mine, disk, f) -> bool:
    """Whether field f of the three records is merged as an id union (see _merge_fields)."""
    return (
        all(f in r and _is_id_set(r[f]) for r in (base, mine, disk))
        and type(base[f]) is type(mine[f]) is type(disk[f])
        and disk[f] != base[f]
        and mine[f] != base[f]
    )


_WRITE_ONCE_FIELDS = frozenset({"integration_branch"})

#: Sections whose entries are run records that win whole; only `record_version` is merged.
_RUN_SECTIONS = ("pipeline", "release_pipeline")

#: Sections whose entries are records merged per field when both sides changed one.
_FIELD_MERGED_SECTIONS = ("specs", "tickets")


def _merge_version(base, mine, disk):
    """Stored version when both sides advanced it: disk plus this copy's own advances."""
    b, m, d = (
        v if isinstance(v, int) and not isinstance(v, bool) else 1 for v in (base, mine, disk)
    )
    return d + (m - b)


def _merge_record_version(mine, base, disk) -> None:
    """A whole run entry of the saver wins; its `record_version` is the disk's plus the saver's
    own advances, so the entry's version never steps back (ADR-0135 Decision 4)."""
    if not (isinstance(mine, dict) and isinstance(disk, dict)):
        return
    base = base if isinstance(base, dict) else {}
    if any("record_version" in x for x in (base, mine, disk)):
        mine["record_version"] = _merge_version(
            base.get("record_version"), mine.get("record_version"), disk.get("record_version")
        )


def _merge_fields(base, mine, disk):
    """Field-level three-way merge of one record: mine wins on fields it changed, disk's other
    changes (including a removed field) survive; the ``tickets`` record merges as a
    base-aware union. Non-dict records: mine wins whole."""
    if not (isinstance(base, dict) and isinstance(mine, dict) and isinstance(disk, dict)):
        return mine
    out = {}
    for f in list(base) + [f for f in mine if f not in base] + [f for f in disk if f not in base]:
        if f in out:
            continue
        mine_changed = (f in mine) != (f in base) or (f in mine and mine[f] != base[f])
        if f in _ID_SET_FIELDS and mine_changed and _id_set_merges(base, mine, disk, f):
            out[f] = _merge_id_sets(base[f], mine[f], disk[f])
            continue
        if f == "version" and mine_changed and disk.get(f) != base.get(f):
            out[f] = _merge_version(base.get(f), mine.get(f), disk.get(f))
            continue
        src = mine if mine_changed else disk
        if f in _WRITE_ONCE_FIELDS and f not in src:
            # Once set, a write-once field is never dropped by a merge (beads-orch-mf3l).
            other = disk if src is mine else mine
            if f in other:
                out[f] = copy.deepcopy(other[f])
            continue
        if f in src:
            out[f] = copy.deepcopy(src[f])
    return out


def _merge_records(base, mine, disk):
    """Record-level three-way merge of one database's decisions: mine wins on records it changed."""
    if not (isinstance(mine, dict) and isinstance(disk, dict)):
        return mine
    base = base if isinstance(base, dict) else {}
    out = copy.deepcopy(disk)
    for rid in set(base) | set(mine):
        if mine.get(rid) != base.get(rid):
            if rid in mine:
                out[rid] = copy.deepcopy(mine[rid])
            else:
                out.pop(rid, None)
    return out


def _all_lists_ok(*values) -> bool:
    return all(isinstance(v, list) for v in values)


def _saver(s) -> str:
    """Who is saving: the running job with its kind and ticket, else an explicit unknown."""
    job = current_job.get()
    if not job:
        return "an orch process that is not a job (a CLI command or the loop itself)"
    e = runs(s).get(job) or {}
    what = " ".join(str(e[f]) for f in ("kind", "tid") if e.get(f))
    return f"job {job}" + (f" ({what})" if what else "")


def _names(keys) -> str:
    return ", ".join(sorted(map(_name, keys))) or "none"


def _pause_gen(rec) -> object:
    """The generation of a provider pause: who set it, when, for how long. Flags the loop
    updates on its own (expired, notified, step) are not part of it."""
    if not isinstance(rec, dict):
        return repr(rec)
    return tuple(repr(rec.get(f)) for f in ("cls", "by", "since", "until", "detail"))


_MISSING = object()


def _id_conflicts(base, mine, disk) -> list[str]:
    """Ids of a mapping-valued id collection where `_merge_id_sets` drops one side's change: both
    changed it to different values (the saver's wins), or one side removed an id the other
    changed (the removal wins). A list has none."""
    if not (isinstance(base, dict) and isinstance(mine, dict) and isinstance(disk, dict)):
        return []
    out = []
    for i in dict.fromkeys([*mine, *disk]):
        b = base.get(i, _MISSING)
        if i in mine and i in disk:
            if mine[i] != disk[i] and mine[i] != b and disk[i] != b:
                out.append(f"{i} (kept the saver's {mine[i]!r}, dropped disk's {disk[i]!r})")
        elif i in disk and i in base and disk[i] != b:
            out.append(f"{i} (kept the saver's removal, dropped disk's {disk[i]!r})")
        elif i in mine and i in base and mine[i] != b:
            out.append(f"{i} (kept disk's removal, dropped the saver's {mine[i]!r})")
    return out


def _field_report(base, mine, disk) -> tuple[list, list, list, list]:
    """Fields (mine only, disk only, conflicting, merged per entry) that a record merge touched."""
    if not (isinstance(base, dict) and isinstance(mine, dict) and isinstance(disk, dict)):
        return [], [], [], []
    merged: list = []
    m_only: list = []
    d_only: list = []
    both: list = []
    for f in dict.fromkeys([*base, *mine, *disk]):
        if f in _ID_SET_FIELDS and _id_set_merges(base, mine, disk, f):
            conflicts = _id_conflicts(base[f], mine[f], disk[f])
            if conflicts:
                both.append(f"{f}: " + "; ".join(conflicts))
            else:
                merged.append(f)  # merged per entry: neither side's change is lost
            continue
        mc = mine.get(f, _MISSING) != base.get(f, _MISSING)
        dc = disk.get(f, _MISSING) != base.get(f, _MISSING)
        if f == "version" and mc and dc:
            merged.append(f)  # merged by advances: both sides' writes are counted
        elif mc and dc and mine.get(f, _MISSING) != disk.get(f, _MISSING):
            both.append(f)
        elif mc and not dc:
            m_only.append(f)
        elif dc and not mc:
            d_only.append(f)
    return m_only, d_only, both, merged


def _merge_list_key(where: str, base, mine, disk, saver: str):
    """Entry-wise merge of one top-level list (or the pins of the candidates entry); a missing
    key is an empty list. Logs the outcome and returns the merged list."""
    out, dropped, kept, lost = _merge_lists(base or [], mine or [], disk or [])
    conflicts = _entry_conflicts(base or [], mine or [], disk or [])
    bad = bool(conflicts) or lost is not None
    log(
        f"state: {'WARNING ' if bad else ''}{where} changed on disk (an orch command or "
        f"another job) while {saver} held an older copy; merged per entry, "
        f"{'kept both' if not bad else 'with conflicts'} (added on disk and kept: "
        f"{_names(kept)}; removed by the saver and also on disk: {_names(dropped)}"
        + (f"; conflicting entries: {'; '.join(conflicts)}" if conflicts else "")
        + (
            f"; both reordered, the saver's order wins and the order on disk is dropped: "
            f"{', '.join(map(_name, lost))}"
            if lost is not None
            else ""
        )
        + ")"
    )
    return out


def flagged(i: dict) -> bool:
    """True when the issue's metadata `release_after_merge` is the string "true" or the JSON
    boolean true (real bd stores a bare `true` as a boolean).

    Only that comparison is made; the value is never used otherwise (ADR-0103 Decision 6)."""
    meta = i.get("metadata") if isinstance(i, dict) else None
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except ValueError:
            return False
    if not isinstance(meta, dict):
        return False
    v = meta.get("release_after_merge")
    return v is True or v == "true"


def run_dbs(s: dict, kind: str = "pipeline") -> list[str]:
    """The repos that have a stored run entry of `kind` ("pipeline" or "release"), sorted."""
    sec = s.get("release_pipeline" if kind == "release" else "pipeline")
    return sorted(k for k in sec if isinstance(k, str)) if isinstance(sec, dict) else []


def flagged_dbs(s: dict) -> set[str]:
    """The repos named by a key of a release trigger or a release request."""
    out: set[str] = set()
    for name in ("release_triggers", "release_requests"):
        sec = s.get(name)
        out.update(
            k.partition(":")[0]
            for k in (sec if isinstance(sec, dict) else {})
            if isinstance(k, str)
        )
    return out


def save_state(s):
    changed_tickets: list[str] = []
    merged_doc: list[dict] = []

    def update(disk: dict) -> dict:
        base = getattr(s, "_base", {})
        merged = copy.deepcopy(disk)
        merged_doc.append(merged)

        # Per-entry merge for dict sections.
        for section in _DICT_SECTIONS:
            base_sec = _section(base, section)
            if isinstance(s, dict) and section not in s:
                s[section] = {}  # adopted disk entries need a real section to land in
            s_sec = _section(s, section)
            disk_sec = _section(disk, section)
            if not isinstance(merged.get(section), dict):
                merged[section] = {}
            merged_sec = merged[section]
            for k in set(base_sec) | set(s_sec) | set(disk_sec):
                in_base = k in base_sec
                in_s = k in s_sec
                in_disk = k in disk_sec
                s_changed = in_s != in_base or (in_s and in_base and s_sec[k] != base_sec[k])
                disk_changed = in_disk != in_base or (
                    in_disk and in_base and disk_sec[k] != base_sec[k]
                )
                if not s_changed:
                    # Adopt the disk value so a later save of s does not undo it.
                    if in_disk and disk_changed:
                        s_sec[k] = copy.deepcopy(disk_sec[k])
                    elif not in_disk and in_s:
                        s_sec.pop(k, None)
                    continue
                if section == "tickets" and in_s:
                    changed_tickets.append(k)
                if disk_changed:
                    where = f"{section}[{k!r}]"
                    saver = _saver(s)
                    if section == "paused":
                        s_new = in_s and (
                            not in_base or _pause_gen(s_sec[k]) != _pause_gen(base_sec[k])
                        )
                        d_gen = _pause_gen(disk_sec[k]) if in_disk else None
                        b_gen = _pause_gen(base_sec[k]) if in_base else None
                        s_auto = in_s and (
                            not isinstance(s_sec[k], dict) or s_sec[k].get("cls") != "manual"
                        )
                        d_manual = (
                            in_disk
                            and isinstance(disk_sec[k], dict)
                            and disk_sec[k].get("cls") == "manual"
                        )
                        # An automatic provider pause (quota, network) never overrides an
                        # operator's manual pause or unpause that landed on disk meanwhile.
                        if d_gen != b_gen and (
                            not s_new or (s_auto and (d_manual or (in_base and not in_disk)))
                        ):
                            log(
                                f"state: WARNING {where} was set or removed on disk (a pause or "
                                f"unpause command) after {saver} read it; kept the newer pause "
                                f"and dropped the stale update of {saver}"
                            )
                            if not in_disk:
                                s_sec.pop(k, None)
                            else:
                                s_sec[k] = copy.deepcopy(disk_sec[k])
                            continue
                    if section == "candidates" and k == "record_version" and in_s and in_disk:
                        # Both sides advanced the ranking: disk's version plus this copy's own
                        # advances (ADR-0135 Decision 4).
                        s_sec[k] = _merge_version(base_sec.get(k), s_sec[k], disk_sec[k])
                        merged_sec[k] = s_sec[k]
                        continue
                    if section == "candidates" and k == "pins":
                        base_p, mine_p, disk_p = (
                            base_sec.get(k, []),
                            s_sec.get(k, []),
                            disk_sec.get(k, []),
                        )
                        if _all_lists_ok(base_p, mine_p, disk_p):
                            s_sec[k] = _merge_list_key(where, base_p, mine_p, disk_p, saver)
                            merged_sec[k] = s_sec[k]
                            continue
                    if section in _FIELD_MERGED_SECTIONS and in_s and in_disk and in_base:
                        m_o, d_o, both, mrg = _field_report(base_sec[k], s_sec[k], disk_sec[k])
                        s_sec[k] = _merge_fields(base_sec[k], s_sec[k], disk_sec[k])
                        log(
                            f"state: {'WARNING ' if both else ''}{where} changed on disk "
                            f"while {saver} held an older copy; merged per field "
                            f"(kept from the saver: {', '.join(m_o) or 'none'}; kept from "
                            f"disk: {', '.join(d_o) or 'none'}"
                            f"{'; merged per entry, kept both: ' + ', '.join(mrg) if mrg else ''}"
                            f"; changed by both, the saver's value won and the disk change "
                            f"is lost: {', '.join(both) or 'none'})"
                        )
                    elif section == "decisions" and in_s and in_disk:
                        b_rec = base_sec.get(k)
                        b_rec = b_rec if isinstance(b_rec, dict) else {}
                        m_rec, d_rec = s_sec[k], disk_sec[k]
                        if isinstance(m_rec, dict) and isinstance(d_rec, dict):
                            ids = set(b_rec) | set(m_rec) | set(d_rec)
                            m_o = sorted(r for r in ids if m_rec.get(r) != b_rec.get(r))
                            d_o = sorted(r for r in ids if d_rec.get(r) != b_rec.get(r))
                            both = [r for r in m_o if r in d_o and m_rec.get(r) != d_rec.get(r)]
                        else:
                            m_o, d_o, both = [], [], []
                        s_sec[k] = _merge_records(base_sec.get(k), s_sec[k], disk_sec[k])
                        log(
                            f"state: {'WARNING ' if both else ''}{where} changed on disk "
                            f"while {saver} held an older copy; merged per record "
                            f"(saver's records: {', '.join(map(str, m_o)) or 'none'}; disk's "
                            f"records: {', '.join(map(str, d_o)) or 'none'}; changed by both, "
                            f"the saver's version won and the disk change is lost: "
                            f"{', '.join(map(str, both)) or 'none'})"
                        )
                    else:
                        log(
                            f"state: WARNING {where} changed on disk by another writer while "
                            f"{saver} held an older copy; kept the saver's value, the other "
                            f"change is lost"
                        )
                        if section in _RUN_SECTIONS and in_s and in_disk:
                            _merge_record_version(s_sec[k], base_sec.get(k), disk_sec[k])
                if in_s:
                    merged_sec[k] = s_sec[k]
                else:
                    merged_sec.pop(k, None)

        # notified: set union of disk and s.
        merged["notified"] = list(set(disk.get("notified") or []) | set(s.get("notified") or []))

        # Top-level scalars (including running): apply s's changes over disk.
        skip = set(_DICT_SECTIONS) | {"notified"}
        for k in set(base) | set(s) | set(disk):
            if k in skip:
                continue
            in_base = k in base
            in_s = k in s
            in_disk = k in disk
            s_changed = in_s != in_base or (in_s and in_base and s[k] != base[k])
            disk_changed = in_disk != in_base or (in_disk and in_base and disk[k] != base[k])
            if not s_changed:
                if in_disk and disk_changed:
                    s[k] = copy.deepcopy(disk[k])
                elif not in_disk and in_s:
                    s.pop(k, None)
                continue
            if (
                disk_changed
                and _all_lists_ok(base.get(k, []), s.get(k, []), disk.get(k, []))
                and any(isinstance(v, list) for v in (base.get(k), s.get(k), disk.get(k)))
            ):
                result = _merge_list_key(
                    repr(k), base.get(k, []), s.get(k, []), disk.get(k, []), _saver(s)
                )
                if result:
                    s[k] = result
                else:
                    s.pop(k, None)
                in_s = k in s
            elif disk_changed:
                log(
                    f"state: WARNING {k!r} changed on disk by another writer (for example an "
                    f"orch command) while {_saver(s)} held an older copy; kept the saver's "
                    f"value, the other change is lost"
                )
            if in_s:
                merged[k] = s[k]
            else:
                merged.pop(k, None)
        return merged

    _rewrite_state(update, "state")
    merged = merged_doc[0]

    # Refresh the base so the next save sees only deltas made after this one.
    if hasattr(s, "_base"):
        s._base = copy.deepcopy(merged)

    # The shared record goes to Beads outside the state lock; a failure never reaches the loop.
    try:
        from . import shared

        shared.write(changed_tickets, s)
    except Exception as error:  # noqa: BLE001 - no failure here may stop the loop
        log(f"state: shared record not written to Beads: {one_line(error, 200)}")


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
    out = []
    for p in sorted(C.qdir.glob("*.json")):
        try:
            q = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(q, dict):
            out.append(q)
    return out


QUESTION_ROUTE_AT = 3
STOP_CAUSES = ("attempts", "review-rounds")


def question_total(db: str, tid: str) -> int:
    """Agent-asked questions in q_all() with this db and blocks, answered or not."""
    return sum(
        1
        for q in q_all()
        if q["db"] == db and q["blocks"] == tid and q.get("stop") not in STOP_CAUSES
    )


def questions_since_replan(db: str, tid: str, st: Mapping | None) -> int:
    """question_total minus st["questions_at_replan"] (an int >= 0, not bool; else 0)."""
    at = (st or {}).get("questions_at_replan")
    if not isinstance(at, int) or isinstance(at, bool) or at < 0:
        at = 0
    return max(question_total(db, tid) - at, 0)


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


def normalise_question(text) -> str:
    """Compare form of a question: NFKC, casefolded, one space, no trailing ?.! or spaces."""
    t = unicodedata.normalize("NFKC", str(text or "")).casefold()
    return re.sub(r"\s+", " ", t).strip().rstrip("?.! ").strip()


def reusable_answer(db, tid, text):
    """The newest answered question on this ticket with the same normalised text, or None.

    Not eligible: answered by orch (routed to replan, earlier reuses) and answers that a
    question already reused (`reused_from`).
    """
    want = normalise_question(text)
    qs = [q for q in q_all() if q["db"] == db and q["blocks"] == tid]
    taken = {q["reused_from"] for q in qs if q.get("reused_from")}
    best = None
    for q in qs:
        if (
            q.get("answer")
            and q.get("answered_by") != "orch"
            and q["id"] not in taken
            and normalise_question(q.get("question")) == want
            and (
                best is None
                or (q.get("answered_at") or "", q.get("asked_at") or "")
                >= (best.get("answered_at") or "", best.get("asked_at") or "")
            )
        ):
            best = q
    return best


def triage_question(q, role):
    """Hand a human question to the answer role `role` instead of the human."""
    label_rm(q["db"], q["id"], "answer:human")
    label_add(q["db"], q["id"], f"role:{role}")
    q.update(answerer="opus", triage_role=role, notify_deferred=False)
    q_save(q)
    log(f"{q['id']}: question for the human on {q['blocks']} triaged to {role}")


def q_format(q):
    lines = [f"[{q['id']}] ({q['db']}, blocks {q['blocks']}) {q['question']}"]
    if q.get("mirror"):
        lines[0] += f"  [system: {q['mirror']['id']}]"
    if q.get("triage_role"):
        lines.append(f"  Asked for: human (triaged to {q['triage_role']})")
    if q.get("stop") in STOP_CAUSES:
        lines.append(f"  Before needs-human: {q['stop']} limit on {q['blocks']}")
    if q.get("context"):
        lines.append(f"  Context: {q['context']}")
    for k, v in q.get("options", {}).items():
        lines.append(f"  {k}) {v}")
    if q.get("suggest"):
        lines.append(f"  Suggested: {q['suggest']}")
    if q.get("opus_note"):
        lines.append(f"  Note from the answering agent: {q['opus_note']}")
    return "\n".join(lines)


def _q_text(text: object) -> str:
    """Multi-line untrusted text made printable; continuation lines are indented.

    Newlines stay, tabs become spaces, CR is dropped, other non-printables become ?. The indent
    keeps agent text from forging a `[id] (...)` header or an `Answer (...)` line.
    """
    return util.clean_text(text, indent="    ")


def q_clean(q: Mapping) -> dict:
    """Copy of a question with every agent-supplied field cleaned for a terminal or log."""
    c = dict(q)
    for k in ("id", "db", "blocks", "triage_role"):
        c[k] = one_line(q.get(k), 80)
    for k in ("question", "context", "suggest", "opus_note"):
        c[k] = _q_text(q.get(k))
    opts = q.get("options")
    c["options"] = (
        {one_line(k, 16): _q_text(v) for k, v in opts.items()} if isinstance(opts, dict) else {}
    )
    if isinstance(q.get("mirror"), dict):
        c["mirror"] = {"id": one_line(q["mirror"].get("id"), 80)}
    return c


def q_display(q: Mapping) -> str:
    """q_format of a cleaned question: the text to print, never the stored one."""
    return q_format(q_clean(q))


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
    # a reused answer reaches the agent once, through cmd_ask's cleaned reuse line
    log(f"{q['id']} answered ({by})" + ("" if q.get("reused_from") else f": {one_line(text, 500)}"))
    emit("answered", question=q, by=by)


# ------------------------------------------------------------------ decisions
# General answers take effect at once and get a documentation ticket, so they reach
# the repo through a reviewed branch, never by a direct commit to the base branch.


def _decision_tree(q, target):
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


def add_pending_decision(q, text):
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


def decisions_text(db, ticket=None):
    from . import decisions as D  # lazy: decisions imports approval, which imports state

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
                D.select(entries, D.records(d), areas=areas, change=change, db=d) if entries else []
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


def memories_text(db):
    """`bd remember` entries; unreviewed, so shown as notes and never as rules."""
    parts = []
    for d in _dbs_for(db):
        try:
            from .adapters.beads import tracker  # lazy: beads imports state

            m = tracker(d).memories(check=False)
        except (json.JSONDecodeError, subprocess.CalledProcessError):
            continue
        if m:
            parts.append(f"### {d}\n" + "\n".join(f"- `{k}`: {str(v)[:400]}" for k, v in m.items()))
    return "\n\n".join(parts)


register_feature(
    Feature(
        "id-allocation",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/id-allocation.md, docs/reference/cli.md",
        summary="orch ids reserves sequential ids across every local branch",
        default_on=True,
        commands=("ids",),
    ),
    module=__name__,
)


register_feature(
    Feature(
        "state-in-beads",
        since="0.49.0",
        keys=(),
        docs="docs/guide/how/state-in-beads.md",
        summary="orch keeps shared ticket state in Beads, with a local copy in state.json",
        default_on=True,
    ),
    module=__name__,
)
