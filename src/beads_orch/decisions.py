"""Decision records (ADR-0074): Beads issues of type `decision` and their registry in the state.

A record is a decision only when its id is registered, its `issue_type` is `decision` and the
SHA-256 of its current title and description equals the registered `sha`. Only this module
writes the state map `decisions` and creates records.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date as _date
from pathlib import Path
from typing import Any

from . import beads
from .adapters.beads import tracker
from .approval import clean
from .beads import change_value_ok
from .core.units import TicketRecord
from .platform.hooks import Feature, register_feature
from .platform.util import git, log

AREA_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
ADR_RE = re.compile(r"ADR-[0-9]{4,6}")
_ID_RE = re.compile(r"[A-Za-z0-9_./:\[\]-]{1,200}")
_SHA_RE = re.compile(r"[0-9a-f]{64}")
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TITLE_MAX = 80
_warned: set[tuple[str, str]] = set()


def _id_ok(x: object) -> bool:
    return isinstance(x, str) and _ID_RE.fullmatch(x) is not None and not x.startswith("-")


def digest(title: str, description: str) -> str:
    return hashlib.sha256((title + "\n" + description).encode()).hexdigest()


def _title(text: str) -> str:
    if len(text) <= _TITLE_MAX:
        return text
    cut = text[:_TITLE_MAX]
    if text[_TITLE_MAX] != " " and " " in cut:
        cut = cut[: cut.rindex(" ")]
    return cut.rstrip()


def create(
    db: str,
    text: str,
    *,
    source: str,
    adr: str | None,
    areas: list[str],
    change: str | None,
    key: str | None = None,
) -> tuple[str, str]:
    """Create one closed-later decision record; return its id and the digest of its stored text."""
    text = " ".join(clean(text).split())
    title = _title(text)
    if title.startswith("-"):
        raise ValueError("decision title must not start with -")
    labels = ["decision", *(f"area:{a}" for a in areas)]
    if change is not None and change_value_ok(change):
        labels.append(f"change:{change}")
    desc = f"{text}\n\nSource: {source}"
    rid = beads.ensure_ticket(
        db,
        key or f"decision:{beads.key_part(source + chr(0) + text)}",
        title,
        desc,
        labels,
        4,
        None,
        "decision",
        create=beads.bd_create,
    )
    row = beads.issue(db, rid)
    return rid, digest(row.get("title") or "", row.get("description") or "")


def _change_ok(v: str) -> bool:
    """A label value that is a plain folder name: no path separators, not `.` or `..`."""
    return change_value_ok(v) and "/" not in v and "\\" not in v and v not in (".", "..")


def _day_ok(x: object) -> bool:
    if not (isinstance(x, str) and _DATE_RE.fullmatch(x)):
        return False
    try:
        _date.fromisoformat(x)
    except ValueError:
        return False
    return True


def entry_ok(rid: object, raw: object) -> dict | None:
    """The clean registry entry, or None when the id or any field is bad."""
    if not _id_ok(rid) or not isinstance(raw, dict):
        return None
    sha, day, adr = raw.get("sha"), raw.get("date"), raw.get("adr")
    areas, change, scope = raw.get("areas"), raw.get("change"), raw.get("scope")
    sup, source = raw.get("superseded_by"), raw.get("source")
    ret = raw.get("retired")
    if not (isinstance(sha, str) and _SHA_RE.fullmatch(sha)):
        return None
    if not _day_ok(day):
        return None
    retired = None
    if ret is not None:
        if not isinstance(ret, dict):
            return None
        ret_day, reason = ret.get("date"), ret.get("reason")
        if not _day_ok(ret_day) or not (isinstance(reason, str) and 1 <= len(reason) <= 200):
            return None
        retired = {"date": ret_day, "reason": reason}
    if adr is not None and not (isinstance(adr, str) and ADR_RE.fullmatch(adr)):
        return None
    if not isinstance(areas, list) or not all(
        isinstance(a, str) and AREA_RE.fullmatch(a) for a in areas
    ):
        return None
    if change is not None and not (isinstance(change, str) and _change_ok(change)):
        return None
    if scope != "base" and not (
        isinstance(scope, str) and scope.startswith("change:") and _change_ok(scope[7:])
    ):
        return None
    if sup is not None and not _id_ok(sup):
        return None
    if not isinstance(source, str):
        return None
    return {
        "sha": sha,
        "date": day,
        "adr": adr,
        "areas": list(areas),
        "change": change,
        "scope": scope,
        "superseded_by": sup,
        "retired": retired,
        "source": source,
    }


def load_map(raw: object) -> dict[str, dict[str, dict]]:
    """Load the `decisions` map field by field; bad entries are dropped with a log line."""
    out: dict[str, dict[str, dict]] = {}
    if not isinstance(raw, dict):
        return out
    for db, recs in raw.items():
        if not isinstance(db, str) or not isinstance(recs, dict):
            log(f"state: decisions entry {str(db)[:60]!r} dropped")
            continue
        kept = out.setdefault(db, {})
        for rid, e in recs.items():
            clean_e = entry_ok(rid, e)
            if clean_e is None:
                log(f"state: decisions {db}: entry {str(rid)[:60]!r} dropped (invalid)")
            else:
                kept[rid] = clean_e
    return out


def register(
    s: dict,
    db: str,
    rid: str,
    *,
    sha: str,
    date: str,
    adr: str | None,
    areas: list[str],
    change: str | None,
    scope: str,
    source: str,
) -> None:
    e = entry_ok(
        rid,
        {
            "sha": sha,
            "date": date,
            "adr": adr,
            "areas": areas,
            "change": change,
            "scope": scope,
            "superseded_by": None,
            "retired": None,
            "source": source,
        },
    )
    if e is None:
        raise ValueError(f"invalid decision registry entry for {rid!r}")
    s.setdefault("decisions", {}).setdefault(db, {})[rid] = e


def registry(s: dict, db: str) -> dict[str, dict]:
    reg = s.get("decisions")
    recs = reg.get(db) if isinstance(reg, dict) else None
    return recs if isinstance(recs, dict) else {}


def records(db: str) -> dict[str, dict]:
    """All decision-labelled issues of the database by id; raises when `bd` fails."""
    rows = tracker(db).all(label="decision")
    return {r["id"]: r for r in rows or [] if isinstance(r, dict) and isinstance(r.get("id"), str)}


def state_of(db: str, rid: str, entry: dict, row: dict | None) -> str:
    """Return `ok`, `changed`, `missing`, `superseded by <id>` or `retired`."""
    if not row:
        return "missing"
    if row.get("issue_type") != "decision" or entry.get("sha") != digest(
        row.get("title") or "", row.get("description") or ""
    ):
        if (db, rid) not in _warned:
            _warned.add((db, rid))
            log(f"decisions {db}: {rid} changed since it was recorded, left out")
        return "changed"
    if entry.get("superseded_by"):
        return f"superseded by {entry['superseded_by']}"
    if entry.get("retired"):
        return "retired"
    return "ok"


DECISIONS_MAX = 6000
_LINE_TEXT_MAX = 400
_TEXT_MAX = 600
_LIST_MAX = 5


def _line(rid: str, entry: dict, row: dict) -> str:
    desc = row.get("description") or ""
    text = " ".join(clean(desc.split("Source:")[0]).split())[:_LINE_TEXT_MAX]
    adr = f" [{entry['adr']}]" if entry.get("adr") else ""
    return f"- {entry['date']}{adr} {text} ({rid})"


def select(
    entries: dict[str, dict],
    rows: dict[str, dict],
    *,
    areas: set[str],
    change: str | None,
    db: str,
    limit: int = DECISIONS_MAX,
) -> list[str]:
    """The decision lines for a ticket: three groups, newest first, within `limit` characters."""
    groups: list[list[tuple[str, str]]] = [[], [], []]
    for rid, e in entries.items():
        if state_of(db, rid, e, rows.get(rid)) != "ok":
            continue
        scope = e["scope"]
        if scope == "base":
            if not e["adr"]:
                groups[0].append((rid, e["date"]))
            elif areas & set(e["areas"]):
                groups[1].append((rid, e["date"]))
        elif change is not None and scope == f"change:{change}":
            groups[2].append((rid, e["date"]))
    order = [rid for g in groups for rid, _ in sorted(g, key=lambda x: (x[1], x[0]), reverse=True)]
    out: list[str] = []
    used = 0
    for n, rid in enumerate(order):
        line = _line(rid, entries[rid], rows[rid])
        if used + len(line) + 1 > limit:
            left = len(order) - n
            out.append(f"- ({left} more decisions left out; orch decisions list --repo {db})")
            break
        out.append(line)
        used += len(line) + 1
    return out


def _text_of(raw: object) -> str:
    if not isinstance(raw, str):
        raise ValueError("decision: text must be a string")
    text = clean(raw).strip()
    if not text:
        raise ValueError("decision: text is empty")
    if "\n" in text:
        raise ValueError("decision: text must be on one line")
    if len(text) > _TEXT_MAX:
        raise ValueError(f"decision: text is longer than {_TEXT_MAX} characters")
    if text.startswith("-"):
        raise ValueError("decision: text must not start with -")
    return text


def _list_of(raw: object, name: str) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"decision: {name} must be a list")
    if len(raw) > _LIST_MAX:
        raise ValueError(f"decision: {name} has more than {_LIST_MAX} entries")
    if not all(isinstance(x, str) for x in raw):
        raise ValueError(f"decision: {name} must hold strings")
    if len(set(raw)) != len(raw):
        raise ValueError(f"decision: {name} has duplicates")
    return list(raw)


def check(res: dict, db: str, s: dict) -> dict | None:
    """The checked `decision` of a done result, or None without the field; ValueError if bad."""
    raw = res.get("decision")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("decision: must be an object")
    text = _text_of(raw.get("text"))
    adr = raw.get("adr")
    if adr is not None and not (isinstance(adr, str) and ADR_RE.fullmatch(adr)):
        raise ValueError("decision: adr must look like ADR-0074")
    areas = _list_of(raw.get("areas"), "areas")
    for a in areas:
        if not AREA_RE.fullmatch(a):
            raise ValueError("decision: area names are lowercase letters, digits and -")
    supersedes = _list_of(raw.get("supersedes"), "supersedes")
    reg = registry(s, db)
    for rid in supersedes:
        entry = reg.get(rid)
        if entry is None:
            raise ValueError(f"decision: {clean(rid)[:60]} is not a registered decision")
        if entry.get("superseded_by"):
            raise ValueError(f"decision: {rid} is already superseded")
    return {"text": text, "adr": adr, "areas": areas, "supersedes": supersedes}


def _today() -> str:
    return _date.today().isoformat()


def ensure_record(db: str, tid: str, rec: TicketRecord, change: str | None) -> TicketRecord:
    """Create the record of the ticket's `decision` once; return the next ticket record that
    keeps its change, id and digest (the same record when there is no decision); raises."""
    d: Mapping[str, Any] | None = rec.decision
    if not isinstance(d, Mapping):
        return rec
    if d.get("record"):
        return rec.evolve(decision={**d, "change": change})
    source = f"ticket {tid}" + (f", ADR {d['adr']}" if d.get("adr") else "")
    rid, sha = create(
        db,
        d["text"],
        source=source,
        adr=d.get("adr"),
        areas=list(d.get("areas") or []),
        change=change,
        key=f"decision:{db}:{tid}",
    )
    if not _id_ok(rid) or not _SHA_RE.fullmatch(sha):
        raise ValueError("decision record id or digest is invalid")
    return rec.evolve(decision={**d, "change": change, "record": rid, "sha": sha})


def supersede(
    s: dict,
    db: str,
    new: str,
    olds: list[str],
    warn: Callable[[str, str], None] | None = None,
) -> None:
    """Mark the records a new decision supersedes (ADR-0074 Decision 6); never raises on bd."""
    reg = registry(s, db)
    for old in olds:
        entry = reg.get(old)
        why = (
            "no longer registered"
            if entry is None
            else "already superseded"
            if entry.get("superseded_by")
            else None
        )
        if why is not None or entry is None:
            log(f"decisions {db}: {old} not superseded: {why}")
            continue
        entry["superseded_by"] = new
        try:
            linked = beads.dep_add(db, new, old, "supersedes")
        except Exception as e:  # noqa: BLE001
            log(f"decisions {db}: {new} not linked to {old}: {type(e).__name__}")
            if warn is not None:
                warn(old, f"link not written: {type(e).__name__}")
        else:
            if not linked:
                log(f"decisions {db}: {new} not linked to {old}: bd refused")
                if warn is not None:
                    warn(old, "link not written: bd refused")


def register_merged(s: dict, db: str, tid: str, rec: TicketRecord, scope: str, target: str) -> None:
    """Register the record of a merged ticket, supersede, then close it (ADR-0074 Decision 4)."""
    d: Mapping[str, Any] | None = rec.decision
    rid = d.get("record") if isinstance(d, Mapping) else None
    if not isinstance(d, Mapping) or not isinstance(rid, str) or not isinstance(d.get("sha"), str):
        return
    if rid not in registry(s, db):
        try:
            register(
                s,
                db,
                rid,
                sha=d["sha"],
                date=_today(),
                adr=d.get("adr"),
                areas=list(d.get("areas") or []),
                change=d.get("change"),
                scope=scope,
                source=f"ticket:{tid}",
            )
        except ValueError as e:
            log(f"decisions {db}: {rid} not registered: {e}")
            return
        supersede(s, db, rid, list(d.get("supersedes") or []))
    try:
        beads.bd_close(db, rid, f"Recorded at the merge of {tid} into {target}")
    except Exception as e:  # noqa: BLE001
        log(f"decisions {db}: {rid} not closed: {type(e).__name__}")


def promote_change(s: dict, db: str, name: str) -> None:
    """A change merge: entries of scope `change:<name>` become `base` with today's date."""
    for e in registry(s, db).values():
        if e.get("scope") == f"change:{name}":
            e["scope"], e["date"] = "base", _today()


def drop_change(s: dict, db: str, name: str) -> None:
    """The change has no integration record any more: remove its `change:<name>` entries."""
    reg = registry(s, db)
    gone = [rid for rid, e in reg.items() if e.get("scope") == f"change:{name}"]
    for rid in gone:
        del reg[rid]
    for e in reg.values():  # a removed record no longer hides the entries it superseded
        if e.get("superseded_by") in gone:
            e["superseded_by"] = None
    if gone:
        log(f"decisions {db}: change {name} dropped, removed {', '.join(gone)}")


@dataclass(frozen=True)
class Entry:
    key: str
    date: str
    adr: str | None
    text: str


def entries(path: Path) -> list[Entry]:
    """Read a decision log or the numbered Markdown files in an ADR folder."""
    out: list[Entry] = []
    if path.is_dir():
        for file in sorted(path.glob("*.md")):
            number = re.match(r"[0-9]+", file.name)
            if number is None or not file.is_file():
                continue
            key = f"ADR-{int(number[0]):04d}"
            heading = next(
                (
                    line[2:]
                    for line in file.read_text(encoding="utf-8").splitlines()
                    if line.startswith("# ")
                ),
                "",
            )
            day = _today()
            try:
                result = git("log", "-1", "--format=%cs", "--", file.name, cwd=file.parent)
                if _DATE_RE.fullmatch(result.stdout.strip()):
                    day = _date.fromisoformat(result.stdout.strip()).isoformat()
            except (OSError, RuntimeError, subprocess.SubprocessError, ValueError):
                pass
            out.append(Entry(key, day, key, clean(f"{heading} see {file}")[:2000]))
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("- "):
            continue
        text = line[2:]
        day, adr = _today(), None
        dated = re.match(r"([0-9]{4}-[0-9]{2}-[0-9]{2}) ", text)
        if dated:
            text = text[dated.end() :]
            try:
                day = _date.fromisoformat(dated[1]).isoformat()
            except ValueError:
                pass  # an impossible date uses today, like an absent date
        tagged = re.match(r"\[(ADR-[0-9]{4,6})\] ", text)
        if tagged:
            adr, text = tagged[1], text[tagged.end() :]
        key = adr or "log:" + hashlib.sha256(text.encode()).hexdigest()[:12]
        out.append(Entry(key, day, adr, clean(text)[:2000]))
    return out


def import_entries(
    s: dict, db: str, entries: list[Entry], only: list[str], dry_run: bool, path: str
) -> int:
    """Import selected entries, keeping completed registrations after a failure."""
    keys = {e.key for e in entries}
    for key in only:
        if key not in keys:
            print(f"decisions import: {clean(key)} is not in the source", file=sys.stderr)
            return 2
    for e in entries:
        if only and e.key not in only:
            continue
        registered = any(
            r.get("source") == f"import:{e.key}" or r.get("adr") == e.key
            for r in registry(s, db).values()
        )
        if dry_run:
            print(f"{e.key}  {e.date}  {e.text[:80]}" + (" (registered)" if registered else ""))
            continue
        if registered:
            print(f"{e.key} already registered")
            continue
        if e.text.lstrip().startswith("-"):
            print(f"decisions import: {e.key}: text must not start with -", file=sys.stderr)
            return 2
        # Validate source metadata before creating a record that could not be registered.
        if (
            entry_ok(
                "import",
                {
                    "sha": "0" * 64,
                    "date": e.date,
                    "adr": e.adr,
                    "areas": [],
                    "change": None,
                    "scope": "base",
                    "superseded_by": None,
                    "source": f"import:{e.key}",
                },
            )
            is None
        ):
            print(f"decisions import: {e.key}: invalid registry metadata", file=sys.stderr)
            return 2
        try:
            rid, sha = create(
                db,
                e.text[:2000],
                source=clean(f"import {e.key} from {path}")[:2000],
                adr=e.adr,
                areas=[],
                change=None,
                key=f"decision-import:{db}:{e.key}",
            )
            register(
                s,
                db,
                rid,
                sha=sha,
                date=e.date,
                adr=e.adr,
                areas=[],
                change=None,
                scope="base",
                source=f"import:{e.key}",
            )
            beads.bd_close(db, rid, "Imported decision")
        except Exception as error:  # noqa: BLE001 - preserve partial imports on any bd failure
            print(f"decisions import: {e.key}: {type(error).__name__}", file=sys.stderr)
            return 1
        print(f"{e.key}  {rid}")
    return 0


def accept(s: dict, db: str, ids: list[str]) -> int:
    """Vouch for existing decision records, validating the whole selection first."""
    rows = {}
    for rid in ids:
        if not _id_ok(rid) or rid in registry(s, db) or rid in rows:
            print(f"decisions accept: {clean(rid)}: invalid or already registered", file=sys.stderr)
            return 2
        row = beads.issue(db, rid)
        if row.get("issue_type") != "decision":
            print(f"decisions accept: {rid}: not a decision", file=sys.stderr)
            return 2
        rows[rid] = row
    for rid, row in rows.items():
        register(
            s,
            db,
            rid,
            sha=digest(row.get("title") or "", row.get("description") or ""),
            date=_today(),
            adr=None,
            areas=[],
            change=None,
            scope="base",
            source="accept",
        )
        print(rid)
    return 0


def retire(s: dict, db: str, ids: list[str], by: str | None, reason: str) -> int:
    """Take registered decision records out of the prompt (ADR-0076); checks come before writes."""
    from .state import clean_reason

    cleaned = clean_reason(reason)
    if not cleaned:
        print("decisions retire: --reason is empty", file=sys.stderr)
        return 2
    reg = registry(s, db)

    def why_not(rid: str) -> str | None:
        entry = reg.get(rid)
        if not _id_ok(rid) or entry is None:
            return "not registered"
        if entry.get("superseded_by") or entry.get("retired"):
            return "already superseded or retired"
        return None

    seen: set[str] = set()
    for rid in ids:
        why = "repeated" if rid in seen else why_not(rid)
        if why is not None:
            print(f"decisions retire: {clean(rid)}: {why}", file=sys.stderr)
            return 2
        seen.add(rid)
    if by is not None:
        why = "is one of the ids" if by in seen else why_not(by)
        if why is not None:
            print(f"decisions retire: {clean(by)}: {why}", file=sys.stderr)
            return 2
    for rid in ids:
        reg[rid]["retired"] = {"date": _today(), "reason": cleaned}
    if by is not None:

        def warn(rid: str, what: str) -> None:
            print(f"decisions retire: {rid}: {what}", file=sys.stderr)

        supersede(s, db, by, ids, warn=warn)
    text = (
        f"Superseded by {by} (orch decisions retire): {cleaned}"
        if by is not None
        else f"Retired (orch decisions retire): {cleaned}"
    )
    for rid in ids:
        try:
            beads.comment_add(db, rid, text)
        except Exception as e:  # noqa: BLE001
            print(
                f"decisions retire: {rid}: comment not written: {type(e).__name__}", file=sys.stderr
            )
    for rid in ids:
        print(rid)
    return 0


def list_lines(s: dict, db: str) -> list[str]:
    rows = records(db)
    lines = []
    for rid, e in registry(s, db).items():
        title = " ".join(clean((rows.get(rid) or {}).get("title") or "").split())
        lines.append(
            f"{rid}  {e['date']}  {e.get('adr') or '-'}  {e['scope']}  "
            f"{state_of(db, rid, e, rows.get(rid))}  {title}"
        )
    return lines


register_feature(
    Feature(
        "decision-records",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/decision-records.md, docs/reference/configuration.md",
        summary="decisions are Beads records that orch registers at the merge",
        default_on=True,
        tunes=("repos.*.adr_dir", "repos.*.decisions_file"),
        commands=("decisions",),
    ),
    module=__name__,
)
