"""Decision records (ADR-0074): create, supersede, import and retire the Beads issues.

The registry in the state is `store.decisions` (legacy-dissolution P2-6).
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from collections.abc import Callable, Mapping
from datetime import date as _date
from pathlib import Path
from typing import Any

from ..adapters.beads import bd as beads
from ..adapters.beads import tracker
from ..core.approval import clean
from ..core.decisions import (
    _DATE_RE,
    DECISIONS_MAX,
    Entry,
    _id_ok,
    _list_of,
    _title,
    digest,
)
from ..core.text import change_value_ok
from ..core.units import TicketRecord
from ..platform.util import git, log
from ..store.decisions import (
    _LINE_TEXT_MAX,
    _SHA_RE,
    _TEXT_MAX,
    ADR_RE,
    AREA_RE,
    _today,
    entry_ok,
    register,
    registry,
    state_of,
)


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


def records(db: str) -> dict[str, dict]:
    """All decision-labelled issues of the database by id; raises when `bd` fails."""
    rows = tracker(db).all(label="decision")
    return {r["id"]: r for r in rows or [] if isinstance(r, dict) and isinstance(r.get("id"), str)}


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
    from ..core.text import clean_reason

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
