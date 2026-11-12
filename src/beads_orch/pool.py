"""Worker-pool resource estimates from the run journal (ADR-0046)."""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from statistics import mean
from typing import TYPE_CHECKING, Any

from .core.admission import Readings as CoreReadings
from .core.admission import ResourceLimits, ResourceNeed
from .platform import hooks, journal, util

if TYPE_CHECKING:
    from .platform import schedule
    from .services.admission import AdmissionManager


def _current_limits() -> schedule.Active:
    from .platform import schedule  # lazy: agentcli must not import it (REQ-255)

    return schedule.current()


def manager() -> AdmissionManager:
    from .app.admission import manager as _manager  # lazy: it imports schedule and config

    return _manager()


SUMMARY_KEY = "summary"

CLAIM_SLICE_S = 0.25  # equal to loop.SLICE_S; pool must not import loop


def ticket_key(db: str, tid: str) -> str:
    return f"ticket:{db}:{tid}"


def target_key(db: str, branch: str) -> str:
    return f"target:{db}:{branch}"


def pipeline_key(db: str) -> str:
    return f"pipeline:{db}"


# A pipeline tick of a cheap step (pipeline.CHEAP_STEPS) starts no agent and runs no command: it
# neither needs nor takes a job slot, so busy ticket jobs cannot starve it (beads-orch-r32a). A
# tick of any other step is a "pipeline-step" job and counts against the limit like a merge.
SLOT_FREE_KINDS = frozenset({"pipeline"})


@dataclass
class Job:
    id: str
    kind: str
    keys: frozenset[str]
    db: str | None
    tid: str | None
    thread: threading.Thread
    error: BaseException | None = None
    result: object = None
    done: threading.Event = field(default_factory=threading.Event)


class Pool:
    """Own job keys and threads within one scheduler process."""

    def __init__(self, *, max_parallel: Callable[[], int] | None = None) -> None:
        self._limit = max_parallel if max_parallel is not None else self._default_limit
        self._condition = threading.Condition()
        self._owned: set[str] = set()
        self._wanted: dict[str, dict[str, int]] = {}  # key -> waiting job id -> count
        self._jobs: list[Job] = []
        self._ended: list[Job] = []
        self._parked: dict[int, int] = {}  # thread ident -> park order
        self._slot_queue: list[int] = []  # admitted parked starts waiting for a slot, FIFO
        self._parks = 0
        self.failed: list[Job] = []
        self.interrupted: set[str] = set()

    @staticmethod
    def _default_limit() -> int:
        return _current_limits().max_parallel

    @property
    def owned(self) -> set[str]:
        with self._condition:
            return self._owned.copy()

    @property
    def subtree_owned(self) -> set[str]:
        """The owned keys whose descendants must wait: those of running non-merge jobs."""
        return {k for j in self.running() if j.kind != "merge" for k in j.keys}

    @contextmanager
    def claim(
        self,
        keys: Iterable[str],
        *,
        wait: bool,
        stopping: Callable[[], bool],
        on_wait: Callable[[set[str]], None] | None = None,
        waiter: str | None = None,
    ) -> Iterator[bool]:
        """Own keys for the block; yield False when they stayed busy or stopping became true.

        `waiter` names the waiting job (default: the calling thread's job) for `refusal`."""
        keys = frozenset(keys)
        who = waiter or self._job_of_thread() or "?"
        owned = False
        wanted = False
        notified = False
        try:
            with self._condition:
                while True:
                    busy = set(self._owned.intersection(keys))
                    if wanted and stopping():
                        break
                    if not busy:
                        self._owned.update(keys)
                        owned = True
                        break
                    if not wait or stopping():
                        break
                    if not wanted:
                        for key in keys:
                            row = self._wanted.setdefault(key, {})
                            row[who] = row.get(who, 0) + 1
                        wanted = True
                    if not notified:
                        notified = True
                        if on_wait is not None:
                            self._condition.release()
                            try:
                                on_wait(busy)
                            finally:
                                self._condition.acquire()
                            continue
                    self._condition.wait(CLAIM_SLICE_S)
            yield owned
        finally:
            with self._condition:
                if owned:
                    self._owned.difference_update(keys)
                if wanted:
                    for key in keys:
                        row = self._wanted[key]
                        if row[who] <= 1:
                            del row[who]
                        else:
                            row[who] -= 1
                        if not row:
                            del self._wanted[key]
                self._condition.notify_all()

    def _job_of_thread(self) -> str | None:
        """The id of the job whose thread is the caller's (condition held or not)."""
        ident = threading.get_ident()
        with self._condition:
            return next((j.id for j in self._jobs if j.thread.ident == ident), None)

    def running(self) -> list[Job]:
        with self._condition:
            return [j for j in self._jobs if j.thread.is_alive() and not j.done.is_set()]

    def counted_running(self) -> list[Job]:
        """The running jobs that take a slot."""
        with self._condition:
            return [
                j
                for j in self.running()
                if j.kind not in SLOT_FREE_KINDS and j.thread.ident not in self._parked
            ]

    def free_slots(self) -> int:
        with self._condition:
            return max(0, self._limit() - len(self.counted_running()) - len(self._slot_queue))

    def _current_job(self) -> Job | None:
        ident = threading.get_ident()
        return next(
            (j for j in self._jobs if j.thread.ident == ident and not j.done.is_set()), None
        )

    def park(self, *, behind_head: bool = False) -> bool:
        """Park the job run by the current thread so its slot is free (ADR-0098)."""
        with self._condition:
            job = self._current_job()
            if job is None or job.kind in SLOT_FREE_KINDS or self._limit() < 2:
                return False
            ident = threading.get_ident()
            if ident in self._parked:
                return True
            if len(self._parked) >= self._limit() and not behind_head:
                return False
            self._parks += 1
            self._parked[ident] = self._parks
            self._condition.notify_all()
            return True

    def unpark(self) -> None:
        with self._condition:
            ident = threading.get_ident()
            if ident in self._parked or ident in self._slot_queue:
                self._parked.pop(ident, None)
                if ident in self._slot_queue:
                    self._slot_queue.remove(ident)
                self._condition.notify_all()

    def slot_for_parked(self) -> bool:
        """True when the current parked start may take a slot now (it is then unparked)."""
        with self._condition:
            ident = threading.get_ident()
            if ident not in self._parked:
                return True
            if ident not in self._slot_queue:
                order = self._parked[ident]
                at = sum(1 for i in self._slot_queue if self._parked.get(i, 0) < order)
                self._slot_queue.insert(at, ident)
                self._condition.notify_all()
            if self._limit() - len(self.counted_running()) > self._slot_queue.index(ident):
                self._slot_queue.remove(ident)
                del self._parked[ident]
                self._condition.notify_all()
                return True
            return False

    def release_slot(self) -> None:
        with self._condition:
            ident = threading.get_ident()
            if ident in self._slot_queue:
                self._slot_queue.remove(ident)
                self._condition.notify_all()

    def parks(self) -> int:
        with self._condition:
            return self._parks

    def refusal(self, kind: str, keys: Iterable[str]) -> str | None:
        """Why `start` would refuse a job of this kind and keys now; None when it would start."""
        keys = frozenset(keys)
        with self._condition:
            for key in sorted(self._owned.intersection(keys)):
                by = next((j.id for j in self._jobs if key in j.keys), None)
                return f"key {key} owned by job {by or '?'}"
            for key in sorted(keys.intersection(self._wanted)):
                return f"key {key} wanted by job {sorted(self._wanted[key])[0]}"
            if kind not in SLOT_FREE_KINDS and self.free_slots() == 0:
                return "no free slot"
        return None

    def start(
        self,
        kind: str,
        keys: Iterable[str],
        fn: Callable[[Job], object],
        *,
        job_id: str,
        db: str | None = None,
        tid: str | None = None,
    ) -> Job | None:
        keys = frozenset(keys)
        with self._condition:
            if self.refusal(kind, keys) is not None:
                return None
            self._owned.update(keys)

            def run() -> None:
                try:
                    job.result = fn(job)
                except BaseException as exc:  # noqa: BLE001 - workers report all failures as data
                    job.error = exc
                finally:
                    with self._condition:
                        if job.error is not None and not isinstance(job.error, StartCancelled):
                            self.failed.append(job)
                        self._owned.difference_update(job.keys)
                        self._ended.append(job)
                        job.done.set()
                        self._condition.notify_all()

            thread = threading.Thread(target=run, name=f"orch-job-{job_id}", daemon=True)
            job = Job(job_id, kind, keys, db, tid, thread)
            # Register before the thread runs, so its own claim() finds its job id; completion
            # also takes the condition, so registration still precedes it.
            self._jobs.append(job)
            try:
                thread.start()
            except BaseException:
                self._jobs.remove(job)
                self._owned.difference_update(keys)
                raise
            return job

    def wait(self, timeout: float | None) -> list[Job]:
        """Collect completed jobs once, joining their threads before returning."""
        with self._condition:
            parks = self._parks
            self._condition.wait_for(
                lambda: bool(self._ended) or self._parks != parks, timeout=timeout
            )
            ended, self._ended = self._ended, []
            for job in ended:
                self._jobs.remove(job)
        for job in ended:
            job.thread.join()
        return ended

    def stop(self, timeout: float) -> list[Job]:
        """Join started jobs up to one overall deadline, without interrupting them."""
        deadline = time.monotonic() + timeout
        with self._condition:
            jobs = self._jobs.copy()
        for job in jobs:
            if job.thread.ident is not None:
                job.thread.join(timeout=max(0, deadline - time.monotonic()))
        return [job for job in jobs if job.thread.is_alive()]


ESTIMATE_WINDOW = 10
ESTIMATE_MARGIN = 1.25
SAMPLE_INTERVAL_S = 2.0
SWAP_GROWTH_MB = 64


def estimate(
    lines: list[dict],
    work: str,
    repo: str,
    tool: str,
    profile: journal.Profile | None = None,
) -> tuple[float | None, float | None, str]:
    """Estimate memory (MB), CPU (cores) and the source ("", "work" or "type") of a start.

    The own key comes first; without a measured line the same work with any tool (agents
    only), then the same type in the repo (REQ-550).
    """

    def collect(
        match: Callable[[dict], bool], *, match_profile: bool = False
    ) -> list[tuple[float, float]]:
        samples: list[tuple[float, float]] = []
        for line in reversed(lines):
            if line.get("repo") != repo or not match(line):
                continue
            if match_profile and journal.gate_profile(line) != profile:
                continue
            peak, cpu, duration = (line.get(k) for k in ("peak_rss_mb", "cpu_s", "duration_s"))
            if any(isinstance(v, bool) or not isinstance(v, int | float) for v in (peak, cpu)):
                continue
            if (
                isinstance(duration, bool)
                or not isinstance(duration, int | float)
                or not duration > 0
            ):
                continue
            samples.append((peak, cpu / duration))
            if len(samples) == ESTIMATE_WINDOW:
                break
        return samples

    def own(line: dict) -> bool:
        if line.get("type") == "agent":
            return line.get("kind") == work and line.get("tool") == tool
        return line.get("type") == "gate" and line.get("stage") == work and tool == ""

    def same_work(line: dict) -> bool:
        return line.get("type") == "agent" and line.get("kind") == work

    def same_type(line: dict) -> bool:
        return line.get("type") == ("agent" if tool != "" else "gate")

    with_profile = profile is not None and tool == ""
    chain: list[tuple[str, list[tuple[float, float]]]] = [
        ("", collect(own, match_profile=with_profile))
    ]
    if with_profile:
        chain.append(("", collect(own)))
    if tool != "":
        chain.append(("work", collect(same_work)))
    chain.append(("type", collect(same_type)))
    for source, samples in chain:
        if samples:
            return (
                mean(peak for peak, _ in samples) * ESTIMATE_MARGIN,
                mean(cpu for _, cpu in samples) * ESTIMATE_MARGIN,
                source,
            )
    return None, None, ""


class Estimates:
    """Reuse journal lines across keys until the file's size or nanosecond mtime changes."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path if path is not None else journal.path()
        self._stamp: tuple[int, int] | None = None
        self._loaded = False
        self._lines: list[dict] = []

    def lines(self) -> list[dict]:
        """Read history again only when its size or nanosecond mtime changed."""
        try:
            stat = self.path.stat()
            stamp = (stat.st_size, stat.st_mtime_ns)
        except OSError:
            stamp = None
        if not self._loaded or stamp != self._stamp:
            try:
                self._lines = journal.read(self.path)
            except Exception:  # noqa: BLE001 - an unreadable journal means no estimate
                self._lines = []
            self._stamp = stamp
            self._loaded = True
        return self._lines

    def estimate(
        self,
        work: str,
        repo: str,
        tool: str,
        profile: journal.Profile | None = None,
    ) -> tuple[float | None, float | None, str]:
        """Read changed history through the journal reader and estimate one key."""
        return estimate(self.lines(), work, repo, tool, profile)


Need = ResourceNeed
Readings = CoreReadings


def read_readings(proc_root: Path = Path("/proc")) -> Readings:
    """Read supported host counters; unavailable counters do not prevent admission."""
    values: dict[str, float] = {}
    try:
        lines = (proc_root / "meminfo").read_text().splitlines()
    except (OSError, UnicodeError):
        lines = []
    for line in lines:
        key, _, raw = line.partition(":")
        if key not in ("MemAvailable", "SwapTotal", "SwapFree"):
            continue
        try:
            number, unit = raw.split()
            if unit == "kB":
                values[key] = int(number) / 1024
        except ValueError:
            continue
    swap = (
        values["SwapTotal"] - values["SwapFree"]
        if "SwapTotal" in values and "SwapFree" in values
        else None
    )
    try:
        load = os.getloadavg()[0]
    except (OSError, AttributeError):
        load = None
    return Readings(values.get("MemAvailable"), swap, load, os.cpu_count() or 1)


class StartCancelled(BaseException):
    """A start waiting for admission was dropped because a stop was requested.

    A BaseException so processors' `except Exception` blocks cannot swallow it; the scheduler
    reopens the job's ticket (ADR-0046).
    """


@dataclass(eq=False)
class _Start:
    need: Need
    label: str
    tool_limit: int | None
    thread_id: int
    reason: str = ""
    parked: bool = False
    slot_wait: bool = False
    first_logged: bool = False


class Admission:
    """Admission within one orch process, independent of scheduler job slots."""

    def __init__(
        self,
        *,
        readings: Callable[[], Readings] = read_readings,
        limits: Callable[[], schedule.Active] = _current_limits,
        clock: Callable[[], float] = time.monotonic,
        waiting_path: Path | None = None,
        rss: Callable[[int], float | None] = util.current_rss_mb,
        stopping: Callable[[], bool] = lambda: False,
    ) -> None:
        self.stopping = stopping
        self.readings = readings
        self.limits = limits
        self.clock = clock
        self.waiting_path = waiting_path
        self.rss = rss
        self.condition = threading.Condition()
        self._waiting: list[_Start] = []
        self._running: list[_Start] = []
        self._swap: float | None = None

    def slots_free(self, running_jobs: int) -> bool:
        return running_jobs < self.limits().max_parallel

    def _running_needs(self, limits: schedule.Active) -> list[ResourceNeed]:
        """The running starts as needs, with their resident memory (the headroom reading)."""
        read_rss = limits.memory_reserve_mb is not None
        return [
            replace(
                s.need,
                tool_limit=s.tool_limit,
                rss_mb=self.rss(s.thread_id) if read_rss else None,
            )
            for s in self._running
        ]

    @contextmanager
    def admit(self, need: Need, label: str, *, tool_limit: int | None = None) -> Iterator[None]:
        from .services.admission import holds_gates, is_release_gate  # lazy, as manager()

        start = _Start(need, label, tool_limit, threading.get_ident())
        try:
            with self.condition:
                self._waiting.append(start)
                waited = False  # local: other threads rewrite start.reason
                while True:
                    # only a start that already waited is dropped; one that is free goes on
                    if waited and self.stopping():
                        util.log(f"{label}: not started, stop requested")
                        raise StartCancelled(label)
                    limits, readings = self.limits(), self.readings()
                    swap = (
                        readings.swap_used_mb is not None
                        and self._swap is not None
                        and readings.swap_used_mb - self._swap > SWAP_GROWTH_MB
                    )
                    self._swap = readings.swap_used_mb
                    running = self._running_needs(limits)
                    caps = ResourceLimits(
                        limits.max_gates,
                        limits.memory_reserve_mb,
                        limits.cpu_target,
                        limits.gate_cpu_target,
                    )
                    adm = manager()
                    # release gates first, each in its waiting order (REQ-673); the list keeps
                    # that order for the next check and for pool.json
                    order = adm.order([s.need for s in self._waiting])
                    before = list(self._waiting)
                    self._waiting[:] = [before[i] for i in order]
                    for pos, s in enumerate(self._waiting):
                        if (
                            s.need.gate
                            and s.need.expedited
                            and not is_release_gate(s.need)
                            and not s.first_logged
                            and before.index(s) > pos
                        ):  # it passed an earlier-waiting start
                            s.first_logged = True
                            util.log(f"gate of {s.label.split(':')[0]} goes first (expedited)")

                    needs = [replace(s.need, tool_limit=s.tool_limit) for s in self._waiting]
                    reasons = [adm.resource(n, running, caps, readings, swap) for n in needs]
                    if any(
                        is_release_gate(n) and holds_gates(reason)
                        for n, reason in zip(needs, reasons, strict=True)
                    ):  # a release gate waits for gate room: it holds the other gates (REQ-674)
                        reasons = [
                            reason
                            if is_release_gate(n)
                            else adm.resource(n, running, caps, readings, swap, release_waits=True)
                            for n, reason in zip(needs, reasons, strict=True)
                        ]
                    own = reasons[self._waiting.index(start)]
                    if start.slot_wait and own:
                        release_slot()  # the checks refuse again: give the reservation back
                        start.slot_wait = False
                    first = next(
                        (s for s, reason in zip(self._waiting, reasons, strict=True) if not reason),
                        None,
                    )
                    go = False
                    if first is start:
                        if not start.parked or slot_for_parked():
                            go = True
                        else:
                            start.slot_wait = True
                    for s, reason in zip(self._waiting, reasons, strict=True):
                        if s is first and s.slot_wait:
                            reason = "waiting for a job slot"
                        elif s is not first and not reason:
                            reason = "waiting for earlier start"
                        if reason and reason != s.reason:
                            util.log(f"{s.label} waits: {reason}")
                        s.reason = reason
                    if go:
                        self._waiting.remove(start)
                        self._running.append(start)
                        self._write_waiting()
                        self.condition.notify_all()
                        break
                    if not start.parked:
                        behind = first is not None and first.slot_wait and not own
                        if behind or (not waited and own):
                            start.parked = park(behind_head=behind)
                    self._write_waiting()
                    waited = True
                    deadline = self.clock() + (
                        CLAIM_SLICE_S if start.slot_wait else SAMPLE_INTERVAL_S
                    )
                    self.condition.wait(timeout=max(0, deadline - self.clock()))
            unpark()
            yield
        finally:
            unpark()
            with self.condition:
                if start in self._waiting:
                    self._waiting.remove(start)
                if start in self._running:
                    self._running.remove(start)
                self._write_waiting()
                self.condition.notify_all()

    def _write_waiting(self) -> None:
        if self.waiting_path is not None:
            self.write_waiting(self.waiting_path)
            self.condition.notify_all()  # observers of pool.json wake after the write

    def gate_waits(self) -> list[tuple[str, str]]:
        """The `(db, ticket)` of every gate start that waits for capacity, in queue order."""
        with self.condition:
            return [
                (s.need.repo, s.need.ticket)
                for s in self._waiting
                if s.need.gate and s.need.ticket and s.reason
            ]

    def write_waiting(self, path: Path) -> None:
        """Atomically publish the queue only when its contents change."""
        with self.condition:
            rows = [
                dict(
                    label=s.label,
                    work=s.need.work,
                    reason=s.reason,
                    mem_mb=s.need.mem_mb,
                    cores=s.need.cores,
                )
                for s in self._waiting
            ]
            text = json.dumps(rows, indent=2) + "\n"
            try:
                if path.read_text(encoding="utf-8") == text:
                    return
            except (OSError, UnicodeError):
                pass
            path.parent.mkdir(parents=True, exist_ok=True)
            util.atomic_write(path, text)


def read_waiting(path: Path) -> list[dict]:
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return []
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def write_refusal(path: Path, row: dict | None) -> None:
    """Publish why the loop refuses to start a dispatchable ticket; None removes the file."""
    try:
        if row is None:
            path.unlink(missing_ok=True)
            return
        text = json.dumps(row, indent=2) + "\n"
        try:
            if path.read_text(encoding="utf-8") == text:
                return
        except (OSError, UnicodeError):
            pass
        path.parent.mkdir(parents=True, exist_ok=True)
        util.atomic_write(path, text)
    except OSError:
        pass  # a diagnostic file must never stop the loop


def read_refusal(path: Path) -> dict | None:
    try:
        row = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    return row if isinstance(row, dict) else None


_admission: Admission | None = None
_pool: Pool | None = None


def install(adm: Admission) -> None:
    global _admission
    _admission = adm


def uninstall() -> None:
    global _admission
    _admission = None


def install_pool(p: Pool) -> None:
    global _pool
    _pool = p


AGENT_JOB_KINDS = frozenset({"ticket", "summary"})  # the jobs that run an agent


def agent_jobs_running() -> int:
    """The number of running ticket and summary jobs; 0 without a pool (REQ-154 (i))."""
    p = _pool
    if p is None:
        return 0
    return sum(1 for j in p.running() if j.kind in AGENT_JOB_KINDS)


def park(*, behind_head: bool = False) -> bool:
    """Park the current job in the installed pool; False without one (ADR-0098)."""
    p = _pool
    return p.park(behind_head=behind_head) if p is not None else False


def unpark() -> None:
    p = _pool
    if p is not None:
        p.unpark()


def slot_for_parked() -> bool:
    p = _pool
    return p.slot_for_parked() if p is not None else True


def release_slot() -> None:
    p = _pool
    if p is not None:
        p.release_slot()


def uninstall_pool() -> None:
    global _pool
    _pool = None


@contextmanager
def claim(
    keys: Iterable[str],
    *,
    wait: bool,
    stopping: Callable[[], bool] = lambda: False,
    on_wait: Callable[[set[str]], None] | None = None,
) -> Iterator[bool]:
    """Pool.claim on the installed pool; True without owning anything when none is installed."""
    p = _pool
    if p is None:
        yield True
        return
    with p.claim(keys, wait=wait, stopping=stopping, on_wait=on_wait) as got:
        yield got


@contextmanager
def admit(need: Need, label: str, *, tool_limit: int | None = None) -> Iterator[None]:
    adm = _admission
    if adm is None:
        yield
    else:
        with adm.admit(need, label, tool_limit=tool_limit):
            yield


def gate_waits() -> list[tuple[str, str]]:
    """`(db, ticket)` of the waiting gate starts of the installed admission, else none."""
    adm = _admission
    return adm.gate_waits() if adm is not None else []


def gate_waits_with_targets(s: dict) -> list[tuple[str, str, str]]:
    """`(db, ticket, target)` of the waiting gates; an unreadable target is the base."""
    from .app.gitops import ticket_base
    from .platform.config import (
        base_of,  # lazy, as `pool_need`: the pool stays free of the repo layers
    )

    out: list[tuple[str, str, str]] = []
    for db, tid in gate_waits():
        try:
            target = ticket_base(db, {"id": tid}, s)
        except Exception:  # noqa: BLE001 - a target that cannot be read must not stop the pass
            target = base_of(db)
        out.append((db, tid, target))
    return out


def write_waiting(path: Path) -> None:
    """Publish the installed pool's waiting list, if admission is active."""
    adm = _admission
    if adm is not None:
        adm.write_waiting(path)


_slots_cond = threading.Condition()
_slots_leased: set[int] = set()


@contextmanager
def _lease(max_slots: int) -> Iterator[int]:
    with _slots_cond:
        while True:
            free = [k for k in range(max(1, max_slots)) if k not in _slots_leased]
            if free:
                k = free[0]
                _slots_leased.add(k)
                break
            _slots_cond.wait()
    try:
        yield k
    finally:
        with _slots_cond:
            _slots_leased.discard(k)
            _slots_cond.notify_all()


def lease_snapshot_slot(max_slots: int) -> AbstractContextManager[int]:
    """Lease the lowest free snapshot slot below max_slots; blocks while none is free."""
    return _lease(max_slots)


def slot_root(root: Path, k: int) -> Path:
    """The snapshot root of slot k: `root` for slot 0, `root/.slot-<k>` otherwise."""
    return root if k == 0 else root / f".slot-{k}"


def slot0_leased() -> bool:
    with _slots_cond:
        return 0 in _slots_leased


hooks.register_feature(
    hooks.Feature(
        "parallel-dispatch",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/dispatch.md, docs/reference/configuration.md",
        summary="jobs run in parallel under pool and admission limits",
        default_on=True,
        tunes=(
            "general.poll_s",
            "general.branch_prefixes",
            "tools.*.max_parallel",
            "profiles.*.max_parallel",
            "profiles.*.max_gates",
            "profiles.*.cpu_target",
            "profiles.*.gate_cpu_target",
            "profiles.*.memory_reserve_mb",
        ),
        commands=("run", "status", "queue"),
    ),
    module=__name__,
)


_estimates: Estimates | None = None


def _safe(fn: Callable[[], object]) -> Any:
    """`fn()`, or None when it raises: a host reading never fails a start (ADR-0064)."""
    try:
        return fn()
    except Exception:  # noqa: BLE001
        return None


def gate_expedited(db: str, ticket: str) -> bool:
    """True when an `orch expedite` mark of `db` covers `ticket` (itself or its tree)."""
    if not ticket:
        return False
    try:
        from .app.admission import gate_marked
        from .store.state import load_state

        return gate_marked(load_state(), db, ticket)
    except Exception:  # noqa: BLE001 - a state read never fails a gate
        return False


def pool_need(
    work: str, db: str, tool: str, *, gate: bool, ticket: str = "", expedited: bool = False
) -> Need:
    """The admission need of one start, with memory and cores from the journal's history."""
    global _estimates
    if _admission is None:  # outside `orch run` nothing waits, so nothing is estimated
        return Need(
            work=work,
            repo=db,
            tool=tool,
            gate=gate,
            mem_mb=None,
            cores=None,
            ticket=ticket,
            expedited=expedited,
        )
    if _estimates is None or _estimates.path != journal.path():
        _estimates = Estimates()
    profile = None
    if gate:
        from .platform import schedule  # lazy: agentcli must not import it (REQ-255)

        act = schedule.current()
        profile = (
            _safe(lambda: schedule.host_info().host),
            act.gate_workers or _safe(schedule.usable_cpus),
            act.nice or 0,
        )
    mem, cores, source = _estimates.estimate(work, db, tool, profile)
    return Need(
        work=work,
        repo=db,
        tool=tool,
        gate=gate,
        mem_mb=mem,
        cores=cores,
        source=source,
        expedited=expedited,
        ticket=ticket,
    )
