"""The admission manager: every rule that decides whether a unit or a job may start (ADR-0138).

Pure: it is given facts and answers; it reads no file, calls no process and never blocks.
Six questions: `hold` (pass-wide), `decide` (one start), `room` (WIP), `grant` (change slots),
`order` (which waiting gate or agent run is served first, REQ-673) and `resource` (agent runs and
gates; a waiting release gate holds the other gate starts, REQ-674). Imports only core (ADR-0119).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TypeGuard

from ..core.admission import (
    CLASS_OF,
    AdmissionClass,
    Readings,
    Refusal,
    ResourceLimits,
    ResourceNeed,
    StartRequest,
    is_rule_work,
)
from ..core.units import UnitKind, UnitRef

UNLIMITED = 1 << 30
#: The reason a gate start waits while a release gate waits (REQ-674).
RELEASE_HOLD = "waiting for release gate"


def is_release_gate(need: ResourceNeed) -> bool:
    """A release gate: a gate run of the `release` work (REQ-673)."""
    return need.gate and need.work == "release"


def holds_gates(reason: str) -> bool:
    """True for the two reasons a release gate waits for that hold other gates (REQ-674).

    Those are `max_gates <n> reached` and the gate CPU share reason. Every other reason, the
    CPU target included, lets other gates start while the release gate waits.
    """
    if reason.startswith("max_gates ") and reason.endswith(" reached"):
        return True
    return reason.startswith("cpu: gates ")


@dataclass(frozen=True)
class Pause:
    """An active `orch pause --all`: who, until when (text) and why."""

    by: str
    until: str
    reason: str = ""


@dataclass(frozen=True)
class Drain:
    """A set drain (ADR-0138 Decision 7)."""

    by: str
    since: str
    reason: str = ""


@dataclass(frozen=True)
class Wip:
    """The tickets that count against `wip_limit`, by key; `merging` ones do not count.

    `gated` are the tickets waiting for gate capacity behind the first of their target's queue,
    as `(key, target)`; they count as well (beads-orch-7jlh8).
    """

    review: Sequence[str] = ()
    queued: Sequence[str] = ()
    running_new: Sequence[str] = ()
    merging: Sequence[str] = ()
    gated: Sequence[tuple[str, str]] = ()


@dataclass(frozen=True)
class SlotUnit:
    """A unit that waits for a change slot (a bug batch, or the `plan` step as kind `change`)."""

    key: str
    name: str
    kind: UnitKind
    priority: int = 2
    since: str | None = None
    expedited: bool = False
    plan: str | None = None  # the plan ticket of a held planned change


@dataclass(frozen=True)
class RepoSlots:
    """The change slots of one repo with a pipeline: `max_changes`, holders and waiting units.

    `held` has the keys of the holders, `units` the same holders with name, kind and plan.
    """

    limit: int
    held: tuple[str, ...] = ()
    waiting: tuple[SlotUnit, ...] = ()
    units: tuple[SlotUnit, ...] = ()


def gate_waits_text(gated: Sequence[tuple[str, str]]) -> str:
    """`, N gate waits behind the first (target: n, ...)` for the WIP line, "" when none."""
    if not gated:
        return ""
    per: dict[str, int] = {}
    for _k, target in gated:
        per[target] = per.get(target, 0) + 1
    shown = ", ".join(f"{t}: {n}" for t, n in sorted(per.items()))
    return f", {len(gated)} gate waits behind the first ({shown})"


def _no_wip() -> Wip:
    return Wip()


@dataclass(frozen=True)
class AdmissionFacts:
    """What the manager decides from; the caller gathers it. The WIP count is read lazily."""

    paused: Pause | None = None
    schedule_hold: frozenset[str] = frozenset()
    drain: Drain | None = None
    paused_providers: Mapping[str, str] = field(default_factory=dict)  # provider -> until text
    wip_limit: int = 2
    wip: Callable[[], Wip] = _no_wip
    slots: Mapping[str, RepoSlots] = field(default_factory=dict)


def usable_priority(p: object) -> TypeGuard[int]:
    return isinstance(p, int) and not isinstance(p, bool) and 0 <= p <= 4


def change_merge_priority(
    epic_prio: object, ticket_prios: Iterable[object], expedited: bool
) -> int:
    """Priority of a ticket that holds up a change merge (beads-orch-hfyu).

    The epic's priority, or the highest one (lowest number) among the change's tickets when that
    is higher; 0 while the change is expedited. Values that are not ints 0-4 are ignored; 2 when
    none is usable.
    """
    known = [p for p in [epic_prio, *ticket_prios] if usable_priority(p)]
    if expedited:
        return 0
    return min(known) if known else 2


def _time(v: str | None) -> datetime | None:
    if not isinstance(v, str):
        return None
    try:
        t = datetime.fromisoformat(v.strip())
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def rank_key(priority: int, since: str | None, key: str) -> tuple[int, int, datetime, str]:
    """Order of waiting units: priority, then the oldest wait, then the key."""
    t = _time(since)
    if t is None:
        return (priority, 1, datetime.max.replace(tzinfo=UTC), key)
    return (priority, 0, t, key)


def _rank(u: SlotUnit) -> tuple[int, int, datetime, str]:
    return rank_key(u.priority, u.since, u.key)


def _source_note(need: ResourceNeed) -> str:
    """The reason's note naming a fallback estimate source (REQ-551); a rule-chosen gate always
    names its estimate and where it came from (beads-orch-sm5bo)."""
    if is_rule_work(need.work):
        mem = "?" if need.mem_mb is None else f"{need.mem_mb:g}"
        cores = "?" if need.cores is None else f"{need.cores:g}"
        return f" (rule gate estimate {mem} MB, {cores} cores, {need.source or 'none'})"
    if need.source == "work":
        return f" (estimate from {need.work} runs of any tool)"
    if need.source == "type":
        return f" (estimate from {'gate' if need.gate else 'agent'} runs)"
    return ""


class AdmissionManager:
    """Stateless; every answer comes from the arguments."""

    def hold(self, work: str, facts: AdmissionFacts) -> Refusal | None:
        """The pass-wide hold of `tickets`, `merges`, `pipeline` or `summary`, else None.

        `summary` is what `orch status` shows: the pause, the schedule's ticket hold, the drain.
        """
        if work in ("tickets", "summary") and facts.paused is not None:
            p = facts.paused
            why = f": {p.reason}" if p.reason else ""
            return Refusal("paused", f"dispatch paused by {p.by} until {p.until}{why}")
        if work == "summary":
            if "tickets" in facts.schedule_hold:
                return Refusal("schedule-hold", "tickets held by schedule")
            if facts.drain is not None:
                return Refusal("drain", "drain")
            return None
        if work in ("tickets", "merges", "pipeline") and work in facts.schedule_hold:
            return Refusal("schedule-hold", f"{work} held by schedule")
        return None

    def decide(self, request: StartRequest, facts: AdmissionFacts) -> Refusal | None:
        """The first refusal of drain, provider pause and change slot, else None."""
        return (
            self._drain(request, facts)
            or self._provider(request, facts)
            or self._slot(request, facts)
        )

    def _drain(self, r: StartRequest, facts: AdmissionFacts) -> Refusal | None:
        if facts.drain is None:
            return None
        cls = CLASS_OF[r.kind]
        if cls is AdmissionClass.NEW_WORK:
            held = r.stage == 4 and not r.holds_slot
        elif cls is AdmissionClass.CHANGE_SLOT:
            held = r.new and r.kind is not UnitKind.MINI_CHANGE
        elif cls is AdmissionClass.CHANGE_START:
            held = r.new
        else:
            held = False
        return Refusal("drain", "drain") if held else None

    def _provider(self, r: StartRequest, facts: AdmissionFacts) -> Refusal | None:
        provs = tuple(dict.fromkeys(r.providers))
        if not provs or not all(p in facts.paused_providers for p in provs):
            return None
        shown = ", ".join(f"{p} until {facts.paused_providers[p]}" for p in provs)
        return Refusal("provider-paused", shown)

    def _slot(self, r: StartRequest, facts: AdmissionFacts) -> Refusal | None:
        if r.expedited:  # REQ-575
            return None
        repo = facts.slots.get(r.db)
        if r.waiting_record:
            if repo is None:
                return Refusal("change-slot", "waiting for a change slot")
            return Refusal(
                "change-slot", f"waiting for a change slot: {len(repo.held)} of {repo.limit}"
            )
        if not r.asks_slot or repo is None:
            return None
        n = len(repo.held)
        mine = rank_key(r.priority, r.since, r.key)
        if n >= repo.limit or any(_rank(u) < mine for u in repo.waiting if u.key != r.key):
            names = ", ".join(x[:100] for x in repo.held)
            return Refusal(
                "change-slot", f"waiting for a change slot: {n} of {repo.limit} in flight ({names})"
            )
        return None

    def room(self, facts: AdmissionFacts, started: frozenset[str] = frozenset()) -> int:
        """How many stage-4 tickets may start now (REQ-548, REQ-576); 0 limit means no limit."""
        limit = facts.wip_limit
        if limit == 0:
            return UNLIMITED
        wip = facts.wip()
        gated = {k for k, _t in wip.gated}
        counted = set(wip.review) | set(wip.queued) | set(wip.running_new) | gated
        extra = started - counted - set(wip.merging)
        used = len(wip.review) + len(wip.queued) + len(wip.running_new) + len(gated) + len(extra)
        return max(0, limit - used)

    def grant(self, facts: AdmissionFacts) -> list[UnitRef]:
        """The waiting bug batches that take a free slot now, in grant order.

        Expedited ones first, past the limit; then by `(priority, since, key)` while slots are
        free, stopping at a waiting `plan` step.
        """
        out: list[UnitRef] = []
        for db, repo in facts.slots.items():
            n = len(repo.held)
            queue = [u for u in repo.waiting if u.kind is UnitKind.BUG_BATCH and u.expedited]
            for u in queue:
                out.append(UnitRef(UnitKind.BUG_BATCH, db, u.name))
                n += 1
            rest = sorted((u for u in repo.waiting if u not in queue), key=_rank)
            for u in rest:
                if n >= repo.limit or u.kind is not UnitKind.BUG_BATCH:
                    break
                out.append(UnitRef(UnitKind.BUG_BATCH, db, u.name))
                n += 1
        return out

    def order(self, waiting: Sequence[ResourceNeed]) -> list[int]:
        """Positions of the waiting starts in the order they are served (REQ-673).

        Waiting release gates come first, then the gates of expedited units (rank 1), then every
        other start (rank 2); each rank keeps the order in which the starts began to wait. An
        agent start is never reordered by `expedited`.
        """

        def rank(i: int) -> int:
            need = waiting[i]
            if is_release_gate(need):
                return 0
            return 1 if need.gate and need.expedited else 2

        return sorted(range(len(waiting)), key=lambda i: (rank(i), i))

    def resource(
        self,
        start: ResourceNeed,
        running: Sequence[ResourceNeed],
        limits: ResourceLimits,
        readings: Readings,
        swap: bool,
        *,
        release_waits: bool = False,
    ) -> str:
        """Why `start` waits for machine resources, or "" when it may start (REQ-644).

        `release_waits` says a release gate waits for `max_gates` or the gate CPU share (REQ-674):
        then a gate start that is not a release gate waits with `RELEASE_HOLD`, before any other
        check. Agent runs are never held, and a release gate is checked as before.
        """
        if release_waits and start.gate and not is_release_gate(start):
            return f"{RELEASE_HOLD}{_source_note(start)}"
        r = readings
        # a light gate (small own history under gate rules) takes no `max_gates` slot
        if (
            start.gate
            and not start.light
            and sum(s.gate and not s.light for s in running) >= limits.max_gates
        ):
            return f"max_gates {limits.max_gates} reached{_source_note(start)}"
        if not start.gate and start.tool_limit is not None:
            count = sum(not s.gate and s.tool == start.tool for s in running)
            if count >= start.tool_limit:
                return f"tool {start.tool} at max_parallel {start.tool_limit}"
        share = limits.gate_cpu_target if start.gate else None
        cpu_check = share is not None or limits.cpu_target is not None
        if not running:
            return ""
        if limits.memory_reserve_mb is None and not cpu_check:
            return ""
        if start.mem_mb is None or start.cores is None:
            return f"no estimate yet{_source_note(start)}, waits until nothing else runs"
        note = _source_note(start)
        if limits.memory_reserve_mb is not None:
            if r.mem_available_mb is not None:
                headroom = sum(
                    max(0, s.mem_mb - (s.rss_mb or 0)) for s in running if s.mem_mb is not None
                )
                free = r.mem_available_mb - headroom
                if free - start.mem_mb < limits.memory_reserve_mb:
                    return (
                        f"memory: need {start.mem_mb:g} MB{note}, free {free:g} MB "
                        f"above reserve {limits.memory_reserve_mb} MB"
                    )
            if swap:
                return f"swap use growing{note}"
        if r.load1 is not None:
            if share is not None:
                # the gate share counts only running gates; agents and outside load do not count
                gates = sum(s.cores or 0 for s in running if s.gate)
                cap = r.cpus * share / 100
                if gates + start.cores > cap:
                    return (
                        f"cpu: gates {gates:.1f} of {cap:.1f} cores, need {start.cores:.1f}{note}, "
                        f"gate share {share} %"
                    )
            cpu_target = limits.cpu_target
            if cpu_target is not None:
                busy = max(r.load1, sum(s.cores or 0 for s in running))
                if busy + start.cores > r.cpus * cpu_target / 100:
                    return (
                        f"cpu: busy {busy:.1f} of {r.cpus} cores, need {start.cores:.1f}{note}, "
                        f"target {cpu_target} %"
                    )
        return ""
