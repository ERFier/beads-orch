"""The debt registry, the pass trigger and the one filing path (ADR-0166 Decisions 1, 2, 3, 5).

A detector (`services.debt.Detector`) returns findings over data it is given; only this module
files tickets (REQ-712). `run_pass` runs the `pass` detectors after the merge pass and skips a
detector while its data is unchanged (REQ-714); `file_findings` is the one function that calls
`ensure_ticket` for debt. A failing detector or `bd` call is logged and never stops the loop
(REQ-719). The `debt` state section and its one-time migration live here (REQ-718).
"""

from __future__ import annotations

import copy
import json
import math
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from fractions import Fraction
from pathlib import PurePosixPath
from typing import Any

from ..adapters.beads.bd import (
    bd_create,
    ensure_ticket,
    find_keyed,
    has_label,
    issue,
    key_part,
    notes_append,
    open_issues,
)
from ..adapters.notify import event as notify_event
from ..adapters.notify import ticket_text as notify_text
from ..core.events import Event
from ..core.text import one_line
from ..platform import hooks, journal, statelock
from ..platform.config import C, all_dbs, key
from ..platform.util import log, parse_time, utc_z
from ..services import debt as service
from ..services import propagation as carry_policy
from ..services.debt import Detector, Finding
from ..store.changes import changes as change_repo
from . import archreview, boundarydebt, flakydebt, gitops, pathdebt, sizedebt
from . import propagation as flags
from .kinds.common import NO_CHANGE_REASON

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


@dataclass(frozen=True)
class ChangeInputs(Inputs):
    """What a `change-merge` detector reads: the merged change, its record and the state document.

    `lines` stay empty: a change-merge detector reads the journal itself, after its own checks.
    A detector reports through `notes` (epic notes not tied to a finding), `record` (fields to
    store on the change record), `reuse_notes` (a note for the open ticket of a finding key that
    is reused) and `legacy` (the open ticket of a finding key made before it carried an orch-key).
    """

    epic: str = ""
    name: str = ""
    change: str = ""
    rec: Any = None
    doc: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    record: dict[str, Any] = field(default_factory=dict)
    reuse_notes: dict[str, str] = field(default_factory=dict)
    legacy: dict[str, Callable[[], str | None]] = field(default_factory=dict)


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


#: Detectors whose closed candidate is filed again only when `measured` grows (REQ-732, REQ-738).
_REFILE_ON_GROWTH = frozenset({"size-debt", "boundary-debt", "path-debt"})
#: Detectors that read git, not only the journal and config: the base tip can move without
#: either changing, so they run on every pass and keep their own per-tip cache.
_EVERY_PASS = frozenset({"boundary-debt", "path-debt"})


def _grew(entry: object, f: Finding) -> bool:
    """True when the finding's measure exceeds the stored one; a missing one is never filed."""
    stored = entry.get("measured") if isinstance(entry, dict) else None
    if isinstance(stored, bool) or not isinstance(stored, (int, float)):
        return True
    return f.measured is not None and f.measured > stored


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


def file_findings(
    s: dict,
    db: str,
    detector: Detector,
    findings: list[Finding],
    *,
    legacy: Mapping[str, Callable[[], str | None]] | None = None,
    outcomes: list[tuple[Finding, str, str]] | None = None,
) -> list[Finding]:
    """File the findings of one detector and repo: the one `ensure_ticket` path (REQ-712).

    At most `detector.cap` new tickets are created, highest rank first; findings whose key
    is open are reused (REQ-717). State and journal lines are written only after every
    ticket exists, so a failing `bd` call leaves no entry. Returns the held-back findings.
    `legacy` names, per finding key, the lookup of an open ticket made before the key existed;
    `outcomes` receives (finding, ticket, "filed" | "reused") for every ticket.
    """

    def legacy_of(f: Finding) -> Callable[[], str | None] | None:
        if detector.name in _LEGACY_UNKEYED and f.group == REPO_GROUP:
            return lambda: _open_unkeyed_gate_debt(db)
        return legacy.get(f.key) if legacy else None

    def is_open(f: Finding) -> bool:
        if find_keyed(db, f.key, False) is not None:
            return True
        legacy = legacy_of(f)
        return legacy is not None and legacy() is not None

    open_keys = {f.key for f in findings if is_open(f)}
    if detector.name in _REFILE_ON_GROWTH:
        # Refile on growth only: a closed candidate is not filed again until the excess grows.
        findings = [
            f
            for f in findings
            if f.key in open_keys or _grew(read_entry(s, detector.name, db, f.group), f)
        ]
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
    if outcomes is not None:
        outcomes.extend(done)
    for finding, tid, outcome in done:
        groups[finding.group] = {"ticket": tid, "filed": utc_z(now)}
        if detector.name in _REFILE_ON_GROWTH and finding.measured is not None:
            groups[finding.group]["measured"] = int(finding.measured)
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
        due = [d for d in due if d.name in _EVERY_PASS or _seen.get(d.name) != sig]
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


_TREND_DIAGNOSIS = (
    "The median rose by more than gate_trend_pct percent between two windows while still at "
    "most the target: a structural signal for the architecture review."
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
    median: float | Fraction,
    target: int,
    window: int,
    last: dict | None,
    previous: str | None = None,
    profile: journal.Profile | None = None,
    window_lines: list[dict] | None = None,
    all_gates: list[dict] | None = None,
    trend: dict | None = None,
    trend_pct: int | None = None,
) -> str:
    """The candidate text of gate debt; `last` is the newest window line with tests.

    `previous` names the last debt ticket of the repo when it closed without a change.
    `window_lines` are the window's gate lines (phase medians, REQ-537, utilisation and
    alone); `all_gates` are every gate line of the journal, for `alone`. `trend` is the rise
    over the previous window (REQ-753); `trend_pct` is set for a trend finding only.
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
    if trend is not None:
        block["trend"] = trend
    diagnosis = _gate_diagnosis(last, phases, previous)
    if trend is not None and trend_pct is not None:
        target_line = (
            f"median full merge gate <= {target} s (repos.{repo}.gate_target_s); measured "
            f"{round(median)} s, up {trend['rise_pct']} % from {trend['previous_median_s']} s "
            f"over the previous {trend['window']} gates "
            f"(repos.{repo}.gate_trend_pct = {trend_pct})."
        )
        diagnosis = _TREND_DIAGNOSIS + "\n" + diagnosis
    else:
        target_line = (
            f"median full merge gate <= {target} s (repos.{repo}.gate_target_s); measured "
            f"{round(median)} s over the last {window} gates "
            f"({journal.profile_text((None, *profile[1:])) if profile else 'unknown profile'})."
        )
    intro = (
        "The last test summary, the phase medians, the utilisation and the gates that ran "
        "alone in the window, from orch's run journal"
        if last is not None
        else "The phase medians, the utilisation and the gates that ran alone in the window, "
        "from orch's run journal"
    )
    return service.candidate_text("gate-debt", target_line, diagnosis, _GATE_SCOPE, intro, block)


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


def _exact_median(window: list[dict]) -> Fraction:
    """The median duration as an exact rational: extreme finite values cannot overflow."""
    ds = sorted(Fraction(d["duration_s"]) for d in window)
    mid = len(ds) // 2
    return ds[mid] if len(ds) % 2 else (ds[mid - 1] + ds[mid]) / 2


def _ffloat(value: Fraction) -> float:
    """`value` as a float, clamped to the largest finite float instead of overflowing."""
    try:
        return float(value)
    except OverflowError:
        return sys.float_info.max


def _detect_gate_debt(inputs: Inputs) -> list[Finding]:
    """The gate-debt measurement: the window's median against `gate_target_s` (REQ-713)."""
    cfg = inputs.cfg.repos[inputs.db]
    target = cfg["gate_target_s"]
    size = cfg.get("gate_target_window", 10)
    entry = inputs.state.get(REPO_GROUP)
    after = parse_time(entry["filed"]) if entry is not None else None
    window, prev = journal.debt_windows(inputs.lines, inputs.db, after, size)
    if len(window) < size:
        return []
    median = _exact_median(window)
    tr = service.trend(prev, window)
    pct = cfg.get("gate_trend_pct")
    rise = Fraction(0)
    if median <= target:
        old = _exact_median(prev) if tr is not None else Fraction(0)
        if pct is None or tr is None or old == 0:
            return []
        rise = (median - old) / old * 100
        if rise <= pct:
            return []
    last = next((x for x in reversed(window) if isinstance(x.get("tests"), dict)), None)
    previous = _unchanged_debt_ticket(inputs.db, entry) if entry is not None else None
    profile = journal.gate_profile(window[-1])
    gates = [x for x in inputs.lines if x.get("type") == "gate"]
    trend_pct = pct if median <= target else None
    text = gate_debt_text(
        inputs.db, median, target, size, last, previous, profile, window, gates, tr, trend_pct
    )
    if trend_pct is not None:
        note = f"median gate {round(median)} s <= target {target} s, up {round(rise)} %"
    else:
        note = f"median gate {round(median)} s > target {target} s"
    return [
        Finding(
            group=REPO_GROUP,
            key=f"gate-debt:{inputs.db}",
            title=f"Reduce gate time of {inputs.db}",
            measured=_ffloat(median),
            target=float(target),
            rank=_ffloat(rise / 100 if trend_pct is not None else median / target),
            text=text,
            notes=(f"{note}, {journal.profile_text(profile)}",),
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


_TEST_DEBT = "test-debt"
_BUDGET_SCOPE = (
    "Merge, parametrize, demote (e2e → integration → unit) or remove the tests the change "
    "added beyond one test per behaviour.\n"
    "Keep every spec scenario and every requirement id covered by at least one test.\n"
    "Do not run the full merge gate to measure the change: orch measures it at its change "
    "merge and notes the result on the change's epic (`Test debt measured`); "
    "`orch metrics --tests` shows it afterwards."
)


def _measured_group(epic: str) -> str:
    """The `debt` group that marks a change as measured: the pass's save of the change record
    can replace the `test_budget` the subscriber wrote there, this entry stays."""
    return f"measured:{epic}"


def _fmt_budget(v: object, spec: str = "") -> str:
    return "-" if v is None else format(v, spec)


def test_debt_text(
    db: str,
    tid: str,
    name: str,
    res: dict,
    budget_s: int | None,
    budget_e2e: int | None,
    data: dict,
) -> str:
    """The description of a new test-debt candidate (ADR-0029 Decision 7, ADR-0166 Decision 4)."""
    est_s = _fmt_budget(res["est_s"], "+.1f")
    added_s = _fmt_budget(res["added_s"], "+.1f")
    added_e2e = _fmt_budget(res["added_e2e"], "+d")
    noise_s = _fmt_budget(res["noise_s"], ".1f")
    target_line = (
        f"estimated gate time added by change {name} <= {_fmt_budget(budget_s)} s "
        f"(repos.{db}.test_budget_s) and added e2e tests <= {_fmt_budget(budget_e2e)} "
        f"(repos.{db}.test_budget_e2e); measured {est_s} s and {added_e2e} e2e tests."
    )
    diagnosis = (
        f"Change {name} (epic {tid}) exceeded the test budget of {db} at its change merge: "
        f"{est_s} s estimated gate time (budget {_fmt_budget(budget_s)}, "
        f"[repos.{db}] test_budget_s), "
        f"{added_e2e} e2e tests (budget {_fmt_budget(budget_e2e)}, "
        f"[repos.{db}] test_budget_e2e); wall {added_s} s, noise {noise_s} s"
        f"{journal.budget_suffix(res)}.\n\n"
        "This candidate asks for a change that pays this test debt:"
    )
    scope = "\n".join(f"- {line}" for line in _BUDGET_SCOPE.splitlines())
    return service.candidate_text(
        _TEST_DEBT,
        target_line,
        diagnosis,
        scope,
        "The budget result and the change gate's test summary, from orch's run journal",
        data,
    )


def _measured_text(
    pair: tuple[dict, dict],
    earlier: list[dict],
    res: dict,
    est_s: str,
    added_s: str,
    noise_s: str,
) -> str:
    """The `Test debt measured` note (ADR-0034 Decision 4): numbers and checked ids only."""
    gate, ref = pair
    wall_ref = next(
        (
            x
            for x in earlier
            if res.get("wall_ref_ticket") is not None
            and x.get("ticket") == res.get("wall_ref_ticket")
            and x.get("start") == res.get("wall_ref_start")
        ),
        None,
    )

    def count(line: dict) -> str:
        tests = line.get("tests")
        n = tests.get("count") if isinstance(tests, dict) else None
        return f"{n:d}" if isinstance(n, int) and not isinstance(n, bool) else "-"

    def ident(line: dict) -> str:
        v = line.get("ticket")
        return v if isinstance(v, str) and gitops._ID_OK.fullmatch(v) else "?"

    def groups(line: dict) -> list:
        tests = line.get("tests")
        g = tests.get("groups") if isinstance(tests, dict) else None
        return g[:30] if isinstance(g, list) else []

    block = json.dumps(
        {"after": groups(gate), "before": groups(ref), "result": res},
        ensure_ascii=True,
        indent=1,
        sort_keys=True,
    )
    before = "-" if wall_ref is None else f"{wall_ref['duration_s']:.1f} s ({ident(wall_ref)})"
    return (
        f"Test debt measured: gate {before} -> "
        f"{gate['duration_s']:.1f} s ({ident(gate)}), wall {added_s} s, noise {noise_s} s"
        f"{journal.budget_suffix(res)}; "
        f"tests {count(ref)} -> {count(gate)}; estimated {est_s} s\n\n"
        f"```json\n{block}\n```"
    )


def _detect_test_debt(inputs: Inputs) -> list[Finding]:
    """The budget of a merged change (ADR-0029 Decision 6): measured once, filed when over."""
    if not isinstance(inputs, ChangeInputs):
        raise TypeError("test-debt runs on a change merge")
    db, tid, rec = inputs.db, inputs.epic, inputs.rec
    if (
        getattr(rec, "test_budget", None) is not None
        or read_entry(inputs.doc, _TEST_DEBT, db, _measured_group(tid)) is not None
    ):
        return []  # measured with an earlier delivery of this merge
    repo = inputs.cfg.repos[db]
    group = repo.get("test_budget_e2e_group", "tests/e2e")
    lines = journal.read()
    pair = journal.budget_gates(lines, db, {tid})
    earlier = (journal.budget_pick(lines, db, {tid}) or ({}, []))[1]
    res = journal.test_budget(lines, db, {tid}, group)
    inputs.record["test_budget"] = res if res is not None else {}
    if res is None:
        return []
    est_s = _fmt_budget(res["est_s"], "+.1f")
    added_s = _fmt_budget(res["added_s"], "+.1f")
    added_e2e = _fmt_budget(res["added_e2e"], "+d")
    noise_s = _fmt_budget(res["noise_s"], ".1f")
    log(
        f"{tid}: test budget {est_s} s estimated gate time, {added_e2e} e2e tests; "
        f"wall {added_s} s, noise {noise_s} s{journal.budget_suffix(res)}"
    )
    budget_s = repo.get("test_budget_s")
    budget_e2e = repo.get("test_budget_e2e")
    over = (budget_s is not None and res["est_s"] is not None and res["est_s"] > budget_s) or (
        budget_e2e is not None and res["added_e2e"] is not None and res["added_e2e"] > budget_e2e
    )
    own: set[str] = set()
    try:
        own = set(gitops.change_candidate_ids(inputs.doc, db, inputs.change))
    except Exception as e:  # noqa: BLE001 - the lookup never changes the merge
        log(
            f"{tid}: test budget: candidate ids unreadable, none skipped: "
            f"{type(e).__name__}: {one_line(str(e), 200)}"
        )
    if own:
        try:
            paid = [
                x["id"]
                for x in open_issues(db)
                if x.get("id") in own and has_label(db, x, _TEST_DEBT)
            ]
            if paid and pair is not None:
                inputs.notes.append(_measured_text(pair, earlier, res, est_s, added_s, noise_s))
                log(f"{tid}: test debt measured for {', '.join(paid)}")
        except Exception as e:  # noqa: BLE001 - the note never changes the merge
            log(f"{db}: test-debt check failed: {type(e).__name__}: {one_line(str(e), 200)}")
    if not over:
        return []
    note = (
        f"Test budget exceeded: {est_s} s estimated gate time "
        f"(budget {_fmt_budget(budget_s)}), "
        f"{added_e2e} e2e tests (budget {_fmt_budget(budget_e2e)}); "
        f"wall {added_s} s, noise {noise_s} s{journal.budget_suffix(res)}"
    )
    tests = pair[0].get("tests") if pair else None
    tests = tests if isinstance(tests, dict) else {}
    groups = tests.get("groups")
    slowest = tests.get("slowest")
    name = inputs.name
    data = {
        "change": name,
        "epic": tid,
        "repo": db,
        "budget": {
            "test_budget_s": budget_s,
            "test_budget_e2e": budget_e2e,
            "test_budget_e2e_group": group,
        },
        "result": res,
        "groups": groups[:30] if isinstance(groups, list) else [],
        "slowest": slowest[:20] if isinstance(slowest, list) else [],
    }
    fkey = f"{_TEST_DEBT}:{db}:{tid}"

    def stale() -> str | None:  # an open debt ticket filed before it carried an orch-key
        return next(
            (
                str(x["id"])
                for x in open_issues(db)
                if has_label(db, x, _TEST_DEBT) and x.get("id") not in own
            ),
            None,
        )

    inputs.legacy[fkey] = stale
    block = json.dumps(data, ensure_ascii=True, indent=1, sort_keys=True)
    inputs.reuse_notes[fkey] = (
        f"Change {name} (epic {tid}) also exceeded the test budget: {note}\n\n```json\n{block}\n```"
    )
    parent = flags.merge_parent(db, rec, name, inputs.doc, tolerant=True, reader=issue)
    priority = flags.first_priority(carry_policy.TEST_DEBT, parent, (), inputs.doc)
    return [
        Finding(
            group=tid,
            key=fkey,
            title=f"Pay test debt of change {name}",
            measured=res["est_s"] if isinstance(res["est_s"], int | float) else None,
            target=float(budget_s) if budget_s is not None else None,
            rank=1.0,
            text=test_debt_text(db, tid, name, res, budget_s, budget_e2e, data),
            priority=priority,
            notes=(note,),
        )
    ]


TEST_DEBT = Detector(
    name=_TEST_DEBT,
    trigger="change-merge",
    output="candidate",
    cap=1,
    applies=lambda cfg, db: True,
    detect=_detect_test_debt,
)


def _store(db: str, change: str, fields: dict[str, Any], debt: dict, name: str) -> None:
    """Write the change record fields and the debt entries of one detector into state.json."""

    def apply(doc: dict) -> dict:
        _, _, folder = change.partition(":")
        rec = change_repo(doc).get(db, folder) if fields and folder else None
        if rec is not None:
            change_repo(doc).put(rec.evolve(**fields))
        if debt:
            _writable_groups(doc, name, db).update(copy.deepcopy(debt))
        return doc

    statelock._rewrite_state(apply, "debt")


def on_change_merged(event: Event) -> None:
    """Run every `change-merge` detector for a change merged into its base (REQ-714).

    The detector's record fields, epic notes and tickets are written here, in one call; every
    error is logged and never changes the merge, the epic's close or the `merged` event (REQ-719).
    """
    db = event.unit.db
    try:
        found = detectors("change-merge")
        epic = event.row.get("id")
        change = getattr(event, "change", "")
        if not found or not journal.enabled() or not isinstance(epic, str) or not epic:
            return
        doc = statelock._read_state_doc("debt")
        folder = change.partition(":")[2] if isinstance(change, str) else ""
        rec = change_repo(doc).get(db, folder) if folder else None
        if rec is None:
            return
    except Exception as ex:  # noqa: BLE001 - the check never stops the loop
        log(f"{db}: test-debt check failed: {type(ex).__name__}: {one_line(str(ex), 200)}")
        return
    name = re.sub(r"[^A-Za-z0-9._-]", "", PurePosixPath(rec.ref.key).name)[:60] or epic
    for d in found:
        try:
            if not d.applies(C, db):
                continue
            inputs = ChangeInputs(
                db, [], C, {}, journal.now(), epic, name, change, rec, doc, [], {}, {}, {}
            )
            findings = d.detect(inputs)
            if inputs.record:
                mark = {_measured_group(epic): {"ticket": "-", "filed": utc_z()}}
                _store(db, change, inputs.record, mark, d.name)
            for text in [*inputs.notes, *(n for f in findings for n in f.notes)]:
                try:
                    notes_append(db, epic, text)
                except Exception as ex:  # noqa: BLE001 - a note never changes the merge
                    why = f"{type(ex).__name__}: {one_line(str(ex), 200)}"
                    log(f"{db}: {d.name} check failed: {why}")
            outcomes: list[tuple[Finding, str, str]] = []
            scratch: dict = {}
            file_findings(scratch, db, d, findings, legacy=inputs.legacy, outcomes=outcomes)
            _store(db, change, {}, scratch.get("debt", {}).get(d.name, {}).get(db, {}), d.name)
            for finding, tid, outcome in outcomes:
                if outcome == "filed":
                    flags.publish_created("debt", db, tid, carry_policy.TEST_DEBT, epic)
                elif finding.key in inputs.reuse_notes:
                    notes_append(db, tid, inputs.reuse_notes[finding.key])
                    log(f"{db}: noted test budget of change {name} on {tid}")
        except Exception as ex:  # noqa: BLE001 - one detector never stops the loop
            log(f"{db}: {d.name} check failed: {type(ex).__name__}: {one_line(str(ex), 200)}")


def _register_builtins() -> None:
    """Register the built-in detectors; `_reset_registry` callers put them back with it."""
    register_detector(GATE_DEBT)
    register_detector(FLAKY_DEBT)
    register_detector(TEST_DEBT)
    register_detector(sizedebt.SIZE_DEBT)
    register_detector(boundarydebt.BOUNDARY_DEBT)
    register_detector(pathdebt.PATH_DEBT)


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

hooks.register_feature(
    hooks.Feature(
        "gate-debt",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/gate-debt.md, docs/reference/configuration.md",
        summary="a gate slower than its target, or rising fast, files one candidate to speed it up",
        default_on=True,
        tunes=(
            "repos.*.gate_target_s",
            "repos.*.gate_target_window",
            "repos.*.gate_trend_pct",
            "repos.*.gate_debt_role",
        ),
    ),
    module=__name__,
)

hooks.register_feature(
    hooks.Feature(
        "test-budget",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/test-budget.md, docs/reference/configuration.md",
        summary="a change that adds too much test time or too many e2e tests is noted",
        default_on=True,
        tunes=(
            "repos.*.test_budget_s",
            "repos.*.test_budget_e2e",
            "repos.*.test_budget_e2e_group",
        ),
    ),
    module=__name__,
)
