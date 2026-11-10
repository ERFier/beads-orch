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
import re
import statistics
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .. import flakydebt, hooks, journal
from ..beads import (
    bd_create,
    ensure_ticket,
    find_keyed,
    has_label,
    issue,
    key_part,
    open_issues,
)
from ..config import C, all_dbs, key
from ..flow import one_line
from ..kinds import NO_CHANGE_REASON
from ..notify import event as notify_event
from ..notify import ticket_text as notify_text
from ..services import debt as service
from ..services.debt import Detector, Finding
from ..util import log, parse_time, utc_z
from . import archreview

#: The group of a finding about the whole repo (gate debt).
REPO_GROUP = "-"
#: Detectors whose repo-group ticket may be an open one made before it carried an orch-key.
_LEGACY_UNKEYED = frozenset({"gate-debt"})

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


def _open_unkeyed_gate_debt(db: str) -> str | None:
    """An open gate-debt ticket filed before it carried an orch-key, else None."""
    return next((str(x["id"]) for x in open_issues(db) if has_label(db, x, "gate-debt")), None)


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


def _writable_groups(s: dict, name: str, db: str) -> dict:
    """The group map of one detector and repo; a malformed level is logged and replaced."""
    node = s
    for level in ("debt", name, db):
        child = node.get(level)
        if child is None:
            child = node[level] = {}
        elif not isinstance(child, dict):
            log(f"debt: ignored malformed state {one_line(level, 120)} of {name} {db}")
            child = node[level] = {}
        node = child
    return node


def file_findings(s: dict, db: str, detector: Detector, findings: list[Finding]) -> list[Finding]:
    """File the findings of one detector and repo: the one `ensure_ticket` path (REQ-712).

    At most `detector.cap` new tickets are created, highest rank first; findings whose key
    is open are reused (REQ-717). State and journal lines are written only after every
    ticket exists, so a failing `bd` call leaves no entry. Returns the held-back findings.
    """

    def legacy_of(f: Finding) -> Callable[[], str | None] | None:
        if detector.name in _LEGACY_UNKEYED and f.group == REPO_GROUP:
            return lambda: _open_unkeyed_gate_debt(db)
        return None

    def is_open(f: Finding) -> bool:
        if find_keyed(db, f.key, False) is not None:
            return True
        legacy = legacy_of(f)
        return legacy is not None and legacy() is not None

    open_keys = {f.key for f in findings if is_open(f)}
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
            legacy=legacy_of(finding),
        )
        created = finding.key not in open_keys
        done.append((finding, tid, "filed" if created else "reused"))
        if created:
            extra = "".join(f"; {one_line(n, 200)}" for n in finding.notes)
            log(f"{db}: filed {tid} ({detector.name}: {one_line(finding.title, 120)}{extra})")
            archreview.request_review(db, detector.name)
            if detector.notify:
                notify_event(
                    detector.notify,
                    notify_text(db, tid, finding.title),
                    db=db,
                    subject=key(db, tid),
                )
    now = journal.now()
    groups = _writable_groups(s, detector.name, db)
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
        dbs = list(all_dbs())
    except Exception as ex:  # noqa: BLE001 - the check never stops the loop
        log(f"debt check failed: {type(ex).__name__}: {one_line(ex, 200)}")
        return
    lines: list[dict] | None = None  # read once, and only when a detector applies to a repo
    completed: list[str] = []
    for d in due:
        complete = True
        for db in dbs:
            try:
                if not d.applies(C, db):
                    continue
                if lines is None:
                    lines = journal.read()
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


_DEBT_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,199}")  # never an option like --help
_NO_TESTS_LINE = (
    "No gate in the window reported per-test data; a gate command can write JUnit XML into "
    "the directory named by ORCH_GATE_REPORT."
)
_GATE_SCOPE = (
    "Merge tests that check the same behaviour, demote tests to a cheaper tier "
    "(e2e → integration → unit), or remove redundant tests, while every spec scenario and "
    "every requirement id stays covered by at least one test. You may also change the gate "
    "configuration. Run the test files you changed and the unit tier, not the full merge "
    "gate: orch measures the gate after the merge (`orch metrics --tests`). The review judges "
    "the change by the coverage it keeps, not by a measured gate time. Report which tests you "
    "merged, demoted or removed and the estimated saving per file."
)


def _gate_diagnosis(last: dict | None, phases: dict | None, previous: str | None) -> str:
    lines = [
        "Check the `utilisation` and `alone` values of the data below first: a low "
        "utilisation or gates that overlapped other gates point to the configuration, not "
        "to the tests.",
        "Then look for causes in the configuration: the worker count, scheduling, and the "
        "gate selection.",
        "Then read the phase medians in `phases` (where present): they show how much of the "
        "gate the tests take.",
        "Only then reduce the test count, starting with the slowest files and tests.",
    ]
    if last is None:
        lines.append(_NO_TESTS_LINE)
    if previous is not None:
        lines.append(
            f"The previous gate-debt ticket {previous} closed without a change; look at the "
            "data again before you conclude that nothing can be reduced."
        )
    return "\n".join(lines)


def gate_debt_text(
    repo: str,
    median: float,
    target: int,
    window: int,
    last: dict | None,
    previous: str | None = None,
    profile: journal.Profile | None = None,
    window_lines: list[dict] | None = None,
    all_gates: list[dict] | None = None,
) -> str:
    """The candidate text of gate debt; `last` is the newest window line with tests.

    `previous` names the last debt ticket of the repo when it closed without a change.
    `window_lines` are the window's gate lines (phase medians, REQ-537, utilisation and
    alone); `all_gates` are every gate line of the journal, for `alone`.
    """
    window_lines = window_lines or []
    phases = journal.debt_phases(window_lines) if window_lines else None
    block: dict = {}
    if last is not None:
        block = {"ticket": last["ticket"], "start": last["start"], "tests": last["tests"]}
    if phases is not None:
        block["phases"] = phases
    if profile is not None:
        block["profile"] = journal.profile_text(profile)
    block["utilisation"] = service.utilisation(window_lines)
    block["alone"] = service.alone(window_lines, all_gates or [])
    target_line = (
        f"median full merge gate <= {target} s (repos.{repo}.gate_target_s); measured "
        f"{round(median)} s over the last {window} gates "
        f"({journal.profile_text(profile) if profile is not None else 'unknown profile'})."
    )
    intro = (
        "The last test summary, the phase medians, the utilisation and the gates that ran "
        "alone in the window, from orch's run journal"
        if last is not None
        else "The phase medians, the utilisation and the gates that ran alone in the window, "
        "from orch's run journal"
    )
    return service.candidate_text(
        "gate-debt", target_line, _gate_diagnosis(last, phases, previous), _GATE_SCOPE, intro, block
    )


def _unchanged_debt_ticket(db: str, entry: object) -> str | None:
    """The recorded debt ticket when it was closed without a change, else None; never raises."""
    tid = entry.get("ticket") if isinstance(entry, dict) else None
    if not isinstance(tid, str) or not _DEBT_ID_RE.fullmatch(tid):
        return None
    try:
        i = issue(db, tid)
    except Exception as ex:  # noqa: BLE001 - a lost ticket only drops the line
        log(f"{db}: previous gate-debt ticket {tid} unreadable: {type(ex).__name__}")
        return None
    reason = i.get("close_reason") if isinstance(i, dict) else None
    closed = isinstance(i, dict) and i.get("status") == "closed"
    if closed and isinstance(reason, str) and reason.startswith(NO_CHANGE_REASON):
        return tid
    return None


def _gate_debt_applies(cfg: Any, db: str) -> bool:
    return cfg.repos[db].get("gate_target_s") is not None


def _detect_gate_debt(inputs: Inputs) -> list[Finding]:
    """The gate-debt measurement: the window's median against `gate_target_s` (REQ-713)."""
    cfg = inputs.cfg.repos[inputs.db]
    target = cfg["gate_target_s"]
    size = cfg.get("gate_target_window", 10)
    entry = inputs.state.get(REPO_GROUP)
    after = parse_time(entry["filed"]) if entry is not None else None
    window = journal.debt_window(inputs.lines, inputs.db, after, size)
    if len(window) < size:
        return []
    median = statistics.median(d["duration_s"] for d in window)
    if median <= target:
        return []
    last = next((x for x in reversed(window) if isinstance(x.get("tests"), dict)), None)
    previous = _unchanged_debt_ticket(inputs.db, entry) if entry is not None else None
    profile = journal.gate_profile(window[-1])
    gates = [x for x in inputs.lines if x.get("type") == "gate"]
    text = gate_debt_text(inputs.db, median, target, size, last, previous, profile, window, gates)
    return [
        Finding(
            group=REPO_GROUP,
            key=f"gate-debt:{inputs.db}",
            title=f"Reduce gate time of {inputs.db}",
            measured=float(median),
            target=float(target),
            rank=median / target,
            text=text,
            notes=(
                f"median gate {round(median)} s > target {target} s, "
                f"{journal.profile_text(profile)}",
            ),
        )
    ]


GATE_DEBT = Detector(
    name="gate-debt",
    trigger="pass",
    output="candidate",
    cap=1,
    applies=_gate_debt_applies,
    detect=_detect_gate_debt,
)


def _flaky_debt_applies(cfg: Any, db: str) -> bool:
    return cfg.repos[db].get("flaky_debt_threshold") is not None


def _detect_flaky_debt(inputs: Inputs) -> list[Finding]:
    """Groups of tests with at least `flaky_debt_threshold` flaky reruns in the window (REQ-558).

    A group with an open ticket is reported too, so its recorded time moves to this check.
    """
    cfg = inputs.cfg.repos[inputs.db]
    threshold = cfg["flaky_debt_threshold"]
    days = cfg.get("flaky_debt_window_days", 7)
    role = cfg.get("flaky_debt_role", "impl-complex")
    recorded = {g: parse_time(e["filed"]) for g, e in inputs.state.items()}
    found = flakydebt.counts(
        inputs.lines, inputs.db, inputs.now, days, {g: t for g, t in recorded.items() if t}
    )
    due = sorted(
        ((grp, rows) for grp, rows in found.items() if len(rows) >= threshold),
        key=lambda item: (-len(item[1]), item[0]),
    )
    return [
        Finding(
            group=grp,
            key=f"flaky-debt:{inputs.db}:{key_part(grp)}",
            title=flakydebt.title(grp),
            measured=float(len(rows)),
            target=float(threshold),
            rank=float(len(rows)),
            text=flakydebt.ticket_text(inputs.db, grp, rows, threshold, days),
            role=role,
            priority=1,
            notes=(f"flaky test {one_line(grp, 120)}: {len(rows)} flakes in {days} days",),
        )
        for grp, rows in due
    ]


FLAKY_DEBT = Detector(
    name="flaky-debt",
    trigger="pass",
    output="ticket",
    cap=3,
    notify="flaky-debt",
    applies=_flaky_debt_applies,
    detect=_detect_flaky_debt,
)


def _register_builtins() -> None:
    """Register the built-in detectors; `_reset_registry` callers put them back with it."""
    register_detector(GATE_DEBT)
    register_detector(FLAKY_DEBT)


_register_builtins()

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
