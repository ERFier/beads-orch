"""The debt registry, the pass trigger and the one filing path (ADR-0166 Decisions 1, 2, 3, 5).

A detector (`services.debt.Detector`) returns findings over data it is given; only this module
files tickets (REQ-712). `run_pass` runs the `pass` detectors after the merge pass and skips a
detector while its data is unchanged (REQ-714); `file_findings` is the one function that calls
`ensure_ticket` for debt. A failing detector or `bd` call is logged and never stops the loop
(REQ-719). The `debt` state section and its one-time migration live here (REQ-718).
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .. import hooks, journal
from ..beads import bd_create, ensure_ticket, find_keyed
from ..config import C, all_dbs, key
from ..flow import one_line
from ..notify import event as notify_event
from ..notify import ticket_text as notify_text
from ..services import debt as service
from ..services.debt import Detector, Finding
from ..util import log, parse_time, utc_z

#: The group of a finding about the whole repo (gate debt).
REPO_GROUP = "-"

_registry: dict[str, Detector] = {}
#: Per detector: the journal and config signature of its last complete run.
_seen: dict[str, tuple] = {}


@dataclass(frozen=True)
class Inputs:
    """What a detector reads: orch's own journal lines, configuration, state and one repo."""

    db: str
    lines: list[dict]
    cfg: Any
    state: dict[str, dict]
    now: datetime


def register_detector(d: Detector) -> None:
    """Add a detector; a second one of the same name is a ValueError."""
    if d.name in _registry:
        raise ValueError(f"debt detector {d.name!r} is already registered")
    _registry[d.name] = d


def detectors(trigger: str | None = None) -> list[Detector]:
    """The registered detectors in registration order, only those of `trigger` when given."""
    return [d for d in _registry.values() if trigger is None or d.trigger == trigger]


def _reset_registry() -> None:
    """Test helper: forget every detector and every stored signature."""
    _registry.clear()
    _seen.clear()


def read_entry(s: dict, name: str, db: str, group: str) -> dict | None:
    """The state entry `debt[name][db][group]`, or None when absent or malformed (logged)."""
    section = s.get("debt")
    per_db = section.get(name) if isinstance(section, dict) else None
    groups = per_db.get(db) if isinstance(per_db, dict) else None
    if not isinstance(groups, dict) or group not in groups:
        return None
    entry = groups[group]
    if (
        isinstance(entry, dict)
        and isinstance(entry.get("ticket"), str)
        and isinstance(entry.get("filed"), str)
        and parse_time(entry["filed"]) is not None
    ):
        return entry
    log(f"debt: ignored malformed entry of {name} {db} {one_line(group, 120)}")
    return None


def _entries(s: dict, name: str, db: str) -> dict[str, dict]:
    """The valid entries of one detector and repo, by group."""
    section = s.get("debt")
    per_db = section.get(name) if isinstance(section, dict) else None
    groups = per_db.get(db) if isinstance(per_db, dict) else None
    if not isinstance(groups, dict):
        return {}
    found: dict[str, dict] = {}
    for group in list(groups):
        entry = read_entry(s, name, db, group)
        if entry is not None:
            found[group] = entry
    return found


def migrate_state(s: dict) -> int:
    """Once: copy `gate_debt` and `flaky_debt` entries into `debt` (REQ-718); returns the count.

    A `gate_debt` entry becomes group `-` of `gate-debt`, a `flaky_debt` entry its group of
    `flaky-debt`, with the stored values. The old sections stay in place, unread. A malformed
    old entry is skipped and logged. Nothing happens once `debt_migrated` is set.
    """
    if "debt_migrated" in s:
        return 0
    section = s.get("debt")
    if not isinstance(section, dict):
        section = s["debt"] = {}
    n = 0

    def copy_entry(name: str, db: str, group: str, entry: object) -> None:
        nonlocal n
        if not (
            isinstance(entry, dict)
            and isinstance(entry.get("ticket"), str)
            and parse_time(entry.get("filed")) is not None
        ):
            log(f"debt: migration skipped a malformed entry of {name} {db} {one_line(group, 120)}")
            return
        target = section.setdefault(name, {}).setdefault(db, {})
        if group not in target:
            target[group] = copy.deepcopy(entry)
            n += 1

    old = s.get("gate_debt")
    for db, entry in list(old.items()) if isinstance(old, dict) else ():
        copy_entry("gate-debt", str(db), REPO_GROUP, entry)
    old = s.get("flaky_debt")
    for db, groups in list(old.items()) if isinstance(old, dict) else ():
        if not isinstance(groups, dict):
            log(f"debt: migration skipped a malformed entry of flaky-debt {db}")
            continue
        for group, entry in list(groups.items()):
            copy_entry("flaky-debt", str(db), str(group), entry)
    s["debt_migrated"] = utc_z()
    log(f"debt: migrated {n} entries")
    return n


def _number(value: float | None) -> float | None:
    return float(value) if value is not None and math.isfinite(value) else None


def _labels_type_priority(d: Detector, f: Finding) -> tuple[list[str], str, int]:
    """Labels, type and priority of a filed finding (REQ-715, REQ-716)."""
    if d.output == "candidate":
        # An aggregate finding: priority 1, or a higher propagated one; never a role.
        prio = 1 if f.priority is None else min(1, f.priority)
        return ["openspec-candidate", d.name], "task", prio
    if not f.role:
        raise ValueError(f"finding {f.key!r} of {d.name!r} has no role")
    # The service names no ticket type; a bounded finding is a defect to fix.
    return [d.name, f"role:{f.role}"], "bug", 2 if f.priority is None else f.priority


def file_findings(s: dict, db: str, detector: Detector, findings: list[Finding]) -> list[Finding]:
    """File the findings of one detector and repo: the one `ensure_ticket` path (REQ-712).

    At most `detector.cap` new tickets are created, highest rank first; findings whose key
    is open are reused (REQ-717). State and journal lines are written only after every
    ticket exists, so a failing `bd` call leaves no entry. Returns the held-back findings.
    """
    open_keys = {f.key for f in findings if find_keyed(db, f.key, False) is not None}
    create, reuse, held_back = service.plan(findings, open_keys, detector.cap)
    done: list[tuple[Finding, str, str]] = []
    for finding in [*create, *reuse]:
        lbls, itype, prio = _labels_type_priority(detector, finding)
        tid = ensure_ticket(
            db,
            finding.key,
            finding.title,
            finding.text,
            lbls,
            prio,
            None,
            itype,
            create=bd_create,
            closed_ok=False,
        )
        created = finding.key not in open_keys
        done.append((finding, tid, "filed" if created else "reused"))
        if created:
            log(f"{db}: filed {tid} ({detector.name}: {one_line(finding.title, 120)})")
            if detector.notify:
                notify_event(
                    detector.notify,
                    notify_text(db, tid, finding.title),
                    db=db,
                    subject=key(db, tid),
                )
    now = journal.now()
    groups = s.setdefault("debt", {}).setdefault(detector.name, {}).setdefault(db, {})
    for finding, tid, outcome in done:
        groups[finding.group] = {"ticket": tid, "filed": utc_z(now)}
        journal.append_debt(
            repo=db,
            detector=detector.name,
            group=finding.group,
            ticket=tid,
            outcome=outcome,
            measured=_number(finding.measured),
            target=_number(finding.target),
            start=now,
        )
    return held_back


def _signature() -> tuple:
    try:
        st = journal.path().stat()
        return (st.st_size, st.st_mtime_ns, C._mtime_ns)
    except OSError:
        return (-1, -1, C._mtime_ns)


def run_pass(s: dict) -> None:
    """Run the `pass` detectors whose data changed; never raises (REQ-714, REQ-719)."""
    try:
        if not journal.enabled():
            return
        due = detectors("pass")
        sig = _signature()
        due = [d for d in due if _seen.get(d.name) != sig]
        if not due:
            return
        lines = journal.read()
        dbs = list(all_dbs())
    except Exception as ex:  # noqa: BLE001 - the check never stops the loop
        log(f"debt check failed: {type(ex).__name__}: {one_line(ex, 200)}")
        return
    completed: list[str] = []
    for d in due:
        complete = True
        for db in dbs:
            try:
                if not d.applies(C, db):
                    continue
                inputs = Inputs(db, lines, C, _entries(s, d.name, db), journal.now())
                if file_findings(s, db, d, d.detect(inputs)):
                    complete = False
            except Exception as ex:  # noqa: BLE001 - one detector and repo never stops the loop
                complete = False
                log(f"{db}: {d.name} check failed: {type(ex).__name__}: {one_line(ex, 200)}")
        if complete:
            completed.append(d.name)
    # One signature after every detector filed: no line this pass wrote starts one next time.
    sig = _signature()
    for name in completed:
        _seen[name] = sig


hooks.register_feature(
    hooks.Feature(
        "debt",
        since="0.64.0",
        keys=(),
        default_on=True,
        docs="docs/guide/how/debt.md",
        summary="one registry of debt detectors files every debt ticket, with a cap per check",
        tunes=(
            "repos.*.gate_target_s",
            "repos.*.test_budget_s",
            "repos.*.flaky_debt_threshold",
        ),
    ),
    module=__name__,
)
