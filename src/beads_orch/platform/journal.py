"""Run journal: append-only writer and tolerant reader of `runs.jsonl` (ADR-0022)."""

from __future__ import annotations

import json
import math
import os
import re
import stat
import statistics
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any

from .config import C
from .hooks import Feature, register_feature
from .statelock import state_lock
from .util import log, parse_time

SCHEMA_VERSION = 1
FILE_NAME = "runs.jsonl"
_MAX_LINE = 2**20
_TYPES = (
    "agent",
    "gate",
    "debt",
    "pipeline",
    "release-pipeline",
    "gate_discarded",
    "bd-gc",
    "bd-calls",
    "flow-drift",
)
SCOPES = ("attempt", "integration", "standalone", "full")
_NAME = 200
_TEST_ID = re.compile(r"[A-Za-z0-9_./:\[\]-]{1,200}")  # same as gatebackends._ID_OK
_PATH = 4096
_COMMAND = 2000
_MODEL = 100
_MAX_MODELS = 10
USAGE_KEYS = ("input", "cached_input", "cache_write", "output", "models", "cost_usd")
_COUNT_KEYS = USAGE_KEYS[:4]
_MAX_TOKEN_COUNT = 10**15
_STATUS_RE = re.compile(r"[a-z_]{1,32}")

Profile = tuple[str | None, int | None, int]
_HOST_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")


def path() -> Path:
    return C.data / FILE_NAME


def enabled() -> bool:
    return C.general.get("journal", True) is True


def now() -> datetime:
    return datetime.now(UTC)


def iso(t: datetime) -> str:
    return t.astimezone(UTC).isoformat(timespec="seconds")


def append(entry: dict) -> bool:
    """Append one entry as a JSON line; never raises. False when skipped or failed."""
    if not enabled():
        return False
    try:
        line = (
            json.dumps(
                {"v": SCHEMA_VERSION, **entry},
                ensure_ascii=True,
                separators=(",", ":"),
                allow_nan=False,
            )
            + "\n"
        ).encode("ascii")
        C.data.mkdir(parents=True, exist_ok=True)
        with state_lock():
            fd = os.open(path(), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                view = memoryview(line)
                while view:
                    view = view[os.write(fd, view) :]
            finally:
                os.close(fd)
    except (OSError, TimeoutError, ValueError) as e:
        log(f"journal: write failed: {type(e).__name__}")
        return False
    return True


def read(p: Path | None = None) -> list[dict]:
    """Valid journal entries in file order; skips bad lines, [] when missing; never raises."""
    p = p or path()
    out: list[dict] = []
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            while True:
                line = f.readline(_MAX_LINE + 1)
                if not line:
                    break
                if len(line) > _MAX_LINE:
                    while line and not line.endswith("\n"):
                        line = f.readline(_MAX_LINE + 1)
                    continue
                try:
                    v = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(v, dict):
                    continue
                ver = v.get("v")
                if type(ver) is not int or ver != SCHEMA_VERSION:
                    continue
                if v.get("type") not in _TYPES:
                    continue
                out.append(v)
    except OSError:
        pass
    return out


def _cut(v: object, n: int) -> str | None:
    return v[:n] if isinstance(v, str) else None


def _measured(v: object, digits: int) -> float | int | None:
    if isinstance(v, bool) or not isinstance(v, int | float) or v != v or v < 0:
        return None
    # math.isfinite raises OverflowError for a huge int; only a float can be inf
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return round(v, digits) if digits else round(v)


def _resources(peak_rss_mb: object, cpu_s: object) -> dict:
    """The measured-resources keys of a line (REQ-273): numbers only, null where unmeasured."""
    return {"peak_rss_mb": _measured(peak_rss_mb, 0), "cpu_s": _measured(cpu_s, 1)}


_HOST_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")


UNKNOWN_HOST = "unknown"


def _host(value: object) -> str | None:
    """A host id (ADR-0064): 1 to 64 of letters, digits, `.`, `_`, `-`, else None."""
    return value if isinstance(value, str) and _HOST_RE.fullmatch(value) else None


def _count(value: object) -> int | None:
    """An integer >= 1 (not a bool), else None."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def _cpu_model(value: object) -> str | None:
    """A non-empty string of at most 100 printable characters, else None."""
    ok = isinstance(value, str) and 1 <= len(value) <= 100 and value.isprintable()
    return value if ok and isinstance(value, str) else None


def append_agent(
    *,
    ticket: str,
    repo: str,
    role: str | None,
    kind: str | None,
    tool: str,
    provider: str,
    model: str | None,
    attempt: int | None,
    rerun: bool,
    session: str | None,
    start: datetime,
    end: datetime,
    duration_s: float,
    exit: int | None,
    cls: str | None,
    status: str | None,
    log: str | None,
    transcript: str | None,
    usage: dict | None,
    peak_rss_mb: float | None = None,
    cpu_s: float | None = None,
    resources: bool = True,
    host: str | None = None,
    prompt: dict | None = None,
    step: str | None = None,
    prompt_bytes: int | None = None,
    findings: tuple[int, int] | None = None,
) -> bool:
    """Append one agent line (ADR-0022 Decision 2); False when the journal is off or failed."""
    if not enabled():
        return False
    d: dict = {
        "type": "agent",
        "ticket": _cut(ticket, _NAME),
        "repo": _cut(repo, _NAME),
        "role": _cut(role, _NAME),
        "kind": _cut(kind, _NAME),
        "tool": _cut(tool, _NAME),
        "provider": _cut(provider, _NAME),
        "model": _cut(model, _NAME),
        "attempt": attempt,
        "rerun": rerun,
        "session": _cut(session, _NAME),
        "start": iso(start),
        "end": iso(end),
        "duration_s": round(duration_s, 1),
        "exit": exit,
        "class": _cut(cls, _NAME),
        "status": _cut(status, _NAME),
        "log": _cut(log, _PATH),
        "transcript": _cut(transcript, _PATH),
        "host": _host(host),
    }
    cleaned = clean_usage(usage)
    if cleaned is not None:
        d["usage"] = cleaned
    if prompt is not None:  # REQ-532: size and cuts of the start prompt; absent in older lines
        d["prompt"] = prompt
    if resources:
        d.update(_resources(peak_rss_mb, cpu_s))
    if step is not None:
        d["step"] = _cut(step, _NAME)
    if prompt_bytes is not None:
        d["prompt_bytes"] = prompt_bytes
    if findings is not None:  # review runs: findings reported and how many were late
        d["findings"], d["late_findings"] = findings
    return append(d)


def _step_line(step: dict) -> dict:
    """One bounded step of a gate line: name, status, duration_s, cache_hit."""
    return {
        "name": _cut(step.get("name"), 80),
        "status": _cut(step.get("status"), _NAME),
        "duration_s": _measured(step.get("duration_s"), 1),
        "cache_hit": step.get("cache_hit") is True,
    }


def _phase_line(phase: dict) -> dict:
    """One phase of a gate line: name, start, end (journal time form), duration_s, rc."""
    rc = phase.get("rc")
    return {
        "name": _cut(phase.get("name"), 80),
        "start": _phase_time(phase.get("start")),
        "end": _phase_time(phase.get("end")),
        "duration_s": _measured(phase.get("duration_s"), 1),
        "rc": rc if isinstance(rc, int) and not isinstance(rc, bool) else None,
    }


def _phase_time(value: object) -> str | None:
    return iso(value) if isinstance(value, datetime) else _cut(value, 40)


def append_gate(
    *,
    ticket: str,
    repo: str,
    stage: str,
    rerun_of: str | None,
    command: str,
    start: datetime,
    end: datetime,
    duration_s: float | None,
    outcome: str,
    flaky: bool,
    scope: str,
    gate_workers: int | None = None,
    nice: int = 0,
    tests: dict | None = None,
    peak_rss_mb: float | None = None,
    cpu_s: float | None = None,
    resources: bool = True,
    rules: tuple[str, ...] | None = None,
    host: str | None = None,
    cpus: int | None = None,
    cpu_model: str | None = None,
    mem_mb: int | None = None,
    backend: str | None = None,
    steps: list[dict] | None = None,
    fallback_of: str | None = None,
    phases: list[dict] | None = None,
    hang: dict | None = None,
    idle_max_s: int | None = None,
    flaky_tests: Sequence[str] = (),
    admission: str | None = None,
    est_mem_mb: float | None = None,
    est_cores: float | None = None,
    est_source: str | None = None,
) -> bool:
    """Append one gate line (ADR-0022 Decision 2, ADR-0028 Decision 5).

    `hang` (`idle_s`, `after_s`) and `idle_max_s` are written only when given (REQ-540).

    `backend`, `steps` and `fallback_of` (ADR-0079) are written only when given; so is `phases`
    (ADR-0108, REQ-535), a list of `name`, `start`, `end`, `duration_s`, `rc` in begin order.

    False when the journal is off or failed.
    """
    if not enabled():
        return False
    line: dict[str, Any] = {
        "type": "gate",
        "ticket": _cut(ticket, _NAME),
        "repo": _cut(repo, _NAME),
        "stage": _cut(stage, _NAME),
        "rerun_of": _cut(rerun_of, _NAME),
        "command": _cut(command, _COMMAND),
        "start": iso(start),
        "end": iso(end),
        "duration_s": None if duration_s is None else round(duration_s, 1),
        "outcome": _cut(outcome, _NAME),
        "flaky": flaky,
        "scope": _cut(scope, _NAME),
        "gate_workers": gate_workers,
        "nice": nice,
    }
    if rules is not None:
        line["rules"] = [_cut(n, _NAME) for n in rules]
    if admission is not None:  # the key and the need the gate was admitted on (beads-orch-sm5bo)
        line["admission"] = _cut(admission, _NAME)
        for key, value in (("est_mem_mb", est_mem_mb), ("est_cores", est_cores)):
            if isinstance(value, int | float) and not isinstance(value, bool):
                line[key] = round(value, 2)
        if est_source:
            line["est_source"] = _cut(est_source, _NAME)
    if flaky:
        ids = [
            _cut(t, _NAME)
            for t in flaky_tests
            if isinstance(t, str) and _TEST_ID.fullmatch(t) and not t.startswith("-")
        ][:10]
        if ids:
            line["flaky_tests"] = ids
    if backend is not None:
        line["backend"] = _cut(backend, _NAME)
    if steps is not None:
        line["steps"] = [_step_line(x) for x in steps[:50] if isinstance(x, dict)]
    if fallback_of is not None:
        line["fallback_of"] = _cut(fallback_of, _NAME)
    if phases is not None:
        line["phases"] = [_phase_line(x) for x in phases[:50] if isinstance(x, dict)]
    if isinstance(idle_max_s, int) and not isinstance(idle_max_s, bool):
        line["idle_max_s"] = max(0, idle_max_s)
    if isinstance(hang, dict):
        line["hang"] = {
            k: v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0
            for k in ("idle_s", "after_s")
            for v in (hang.get(k),)
        }
    line |= {
        "host": _host(host),
        "cpus": _count(cpus),
        "cpu_model": _cpu_model(cpu_model),
        "mem_mb": _count(mem_mb),
    }
    if isinstance(tests, dict):
        line["tests"] = tests
    if resources:
        line.update(_resources(peak_rss_mb, cpu_s))
    return append(line)


def _rule_gate(line: dict) -> bool:
    """Whether a gate line ran a command chosen by gate rules (ADR-0061): `rules` is a
    non-empty list of strings; any other value counts as a missing field."""
    rules = line.get("rules")
    return isinstance(rules, list) and bool(rules) and all(isinstance(n, str) for n in rules)


def gate_profile(line: dict) -> Profile | None:
    """Read a gate profile: host, effective workers and nice (ADR-0064 Decision 3).

    Older lines without the new fields read as no host, automatic workers (ADR-0049); a
    malformed `host`, `gate_workers`, `cpus` or `nice` gives None, which matches no profile."""
    host = line.get("host")
    if host is not None and (not isinstance(host, str) or _HOST_RE.fullmatch(host) is None):
        return None
    cpus = line.get("cpus")
    if cpus is not None and (
        isinstance(cpus, bool) or not isinstance(cpus, int) or not 1 <= cpus <= 4096
    ):
        return None
    workers = line.get("gate_workers")
    if workers is None:
        workers = cpus
    nice = line.get("nice", 0)
    if workers is not None and (
        isinstance(workers, bool) or not isinstance(workers, int) or not 1 <= workers <= 4096
    ):
        return None
    if isinstance(nice, bool) or not isinstance(nice, int) or not 0 <= nice <= 19:
        return None
    return host, workers, nice


def profile_text(profile: Profile | None) -> str:
    """Format a gate profile for display."""
    if profile is None:
        return "unknown"
    host, workers, nice = profile
    text = f"workers {workers if workers is not None else 'auto'}, nice {nice}"
    return text if host is None else f"{text}, host {host}"


def gate_scope(line: dict) -> str | None:
    """The scope of a gate line; lines of an older orch map by stage (ADR-0028 Decision 5)."""
    scope = line.get("scope")
    if isinstance(scope, str) and scope in SCOPES:
        return scope
    stage = line.get("stage")
    if stage in ("merge", "release", "base"):
        return "full"
    if stage == "rerun":
        return "attempt" if line.get("rerun_of") == "attempt" else "full"
    if stage == "attempt":
        return "attempt"
    return None


def debt_window(lines: list[dict], repo: str, after: datetime | None, size: int) -> list[dict]:
    """The last `size` gate lines of `repo` (file order) with stage "merge", gate_scope "full",
    outcome "passed", a numeric duration_s >= 0 and a start that parses and is later than
    `after`; fewer when fewer exist."""
    return debt_windows(lines, repo, after, size)[0]


def debt_windows(
    lines: list[dict], repo: str, after: datetime | None, size: int
) -> tuple[list[dict], list[dict]]:
    """The newest debt window and the window before it (REQ-752, design Decision 1).

    Both are taken from the gates `debt_window` filters, of the newest one's profile. The
    newest is what `debt_window` returns; the previous is the `size` gates directly before it,
    or [] when fewer than `2 * size` such gates exist."""
    out = []
    for line in lines:
        if line.get("type") != "gate" or line.get("repo") != repo:
            continue
        if line.get("stage") != "merge" or gate_scope(line) != "full":
            continue
        if line.get("outcome") != "passed" or _rule_gate(line):
            continue
        d = line.get("duration_s")
        if type(d) not in (int, float) or not math.isfinite(d) or d < 0:  # type: ignore[arg-type, operator]
            continue
        start = parse_time(line.get("start"))
        if start is None or (after is not None and start <= after):
            continue
        out.append(line)
    if not out or size <= 0:
        return [], []
    profile = gate_profile(out[-1])
    if profile is None:
        return [], []
    matching = [line for line in out if gate_profile(line) == profile]
    previous = matching[-2 * size : -size] if len(matching) >= 2 * size else []
    return matching[-size:], previous


def _budget_gate(line: object, repo: str) -> bool:
    """Whether a line is a passed full merge gate usable for a change's budget."""
    return (
        isinstance(line, dict)
        and line.get("type") == "gate"
        and line.get("repo") == repo
        and line.get("stage") == "merge"
        and gate_scope(line) == "full"
        and line.get("outcome") == "passed"
        and not _rule_gate(line)
        and _fin(line.get("duration_s"))
        and line["duration_s"] >= 0
        and isinstance(line.get("ticket"), str)
        and parse_time(line.get("start")) is not None
    )


def budget_gates(
    lines: list[dict], repo: str, change_tickets: Collection[str]
) -> tuple[dict, dict] | None:
    """(G, R) of a change (ADR-0029 Decision 5); None without G or R."""
    picked = budget_pick(lines, repo, change_tickets)
    if picked is None or not picked[1]:
        return None
    return picked[0], picked[1][-1]


def test_budget(
    lines: list[dict], repo: str, change_tickets: Collection[str], e2e_group: str
) -> dict | None:
    """The budget result of a change from G and R of `budget_gates`; None without them."""
    picked = budget_pick(lines, repo, change_tickets)
    if picked is None or not picked[1]:
        return None
    gate, earlier = picked
    reference = earlier[-1]
    profile = gate_profile(gate)
    like = [] if profile is None else [x for x in earlier if gate_profile(x) == profile]
    wall_ref = like[-1] if like else None
    added_tests = added_e2e = None
    est_s = None
    summaries: list[Any] = [gate.get("tests"), reference.get("tests")]
    if all(
        isinstance(tests, dict)
        and isinstance(tests.get("count"), int)
        and not isinstance(tests["count"], bool)
        and tests["count"] >= 0
        for tests in summaries
    ):
        added_tests = summaries[0]["count"] - summaries[1]["count"]
        counts = [
            next((count for name, _, count in _entries(tests, "groups", 3) if name == e2e_group), 0)
            for tests in summaries
        ]
        added_e2e = counts[0] - counts[1]
        est_s = _estimate(summaries[0], summaries[1], gate["duration_s"])
    return {
        "gate_s": round(gate["duration_s"], 1),
        "added_s": None
        if wall_ref is None
        else round(gate["duration_s"] - wall_ref["duration_s"], 1),
        "noise_s": _noise(like),
        "est_s": est_s,
        "added_tests": added_tests,
        "added_e2e": added_e2e,
        "gate_ticket": gate["ticket"],
        "gate_start": gate["start"],
        "ref_ticket": reference["ticket"],
        "ref_start": reference["start"],
        "profile": None
        if profile is None
        else {"host": profile[0], "gate_workers": profile[1], "nice": profile[2]},
        "like_gates": len(like),
        "wall_ref_ticket": None if wall_ref is None else wall_ref["ticket"],
        "wall_ref_start": None if wall_ref is None else wall_ref["start"],
    }


def budget_suffix(res: dict) -> str:
    """` (<profile_text>; <k> earlier like gates)` of a budget result; a record without the new
    keys reads as unknown profile and like-gate count (ADR-0049 Decision 3)."""
    prof = res.get("profile")
    profile: Profile | None = None
    if isinstance(prof, dict):
        profile = gate_profile(prof)
    k = res.get("like_gates")
    count = str(k) if isinstance(k, int) and not isinstance(k, bool) else "?"
    return f" ({profile_text(profile)}; {count} earlier like gates)"


NOISE_GATES = 10
NOISE_MIN = 3


def budget_pick(
    lines: list[dict], repo: str, change_tickets: Collection[str]
) -> tuple[dict, list[dict]] | None:
    """(G, earlier) of a change; earlier counts valid gates strictly before its first gate."""
    gates = [line for line in lines if _budget_gate(line, repo)]
    change = [line for line in gates if line["ticket"] in change_tickets]
    if not change:
        return None
    first = parse_time(change[0]["start"])
    earlier = [
        line
        for line in gates
        if line["ticket"] not in change_tickets and parse_time(line["start"]) < first  # type: ignore[operator]
    ]
    return change[-1], earlier


def _noise(earlier: list[dict]) -> float | None:
    """`noise_s` over at most the last ten earlier gate durations; None below three."""
    if len(earlier) < NOISE_MIN:
        return None
    try:
        durations = [line["duration_s"] for line in earlier[-NOISE_GATES:]]
        med = statistics.median(durations)
        mad = statistics.median(abs(x - med) for x in durations)
        value = round(2 * 1.4826 * mad, 1)
        return (value or 0.0) if math.isfinite(value) else None
    except (ArithmeticError, TypeError, ValueError):
        return None


def _estimate(gate_tests: dict, ref_tests: dict, duration_s: float) -> float | None:
    """`est_s` of ADR-0034 Decision 1: added tests' cost in G's wall seconds."""
    try:
        gate_entries = _entries(gate_tests, "groups", 3)
        ref_entries = _entries(ref_tests, "groups", 3)
        gate_by_name: dict[str, tuple[float, int]] = {}
        ref_by_name: dict[str, tuple[float, int]] = {}
        for name, seconds, count in gate_entries:
            gate_by_name.setdefault(name, (seconds, count))
        for name, seconds, count in ref_entries:
            ref_by_name.setdefault(name, (seconds, count))
        total_seconds = sum(seconds for seconds, _ in gate_by_name.values())
        if not total_seconds > 0:
            return None
        names = list(gate_by_name) + [name for name in ref_by_name if name not in gate_by_name]
        total = 0.0
        for name in names:
            gate_count = gate_by_name.get(name, (0, 0))[1]
            ref_count = ref_by_name.get(name, (0, 0))[1]
            seconds, count = gate_by_name.get(name, ref_by_name.get(name, (0, 0)))
            if count:
                total += (gate_count - ref_count) * seconds / count
        value = round(total * duration_s / total_seconds, 1)
        return (value or 0.0) if math.isfinite(value) else None
    except (ArithmeticError, TypeError, ValueError):
        return None


def append_pipeline(
    *,
    kind: str = "pipeline",
    repo: str,
    run: str | None,
    change: str | None,
    step: str,
    outcome: str,
    command: str | None,
    exit: int | None,
    start: datetime,
    end: datetime,
    duration_s: float | None,
) -> bool:
    """Append one pipeline line (ADR-0026 Decision 5); False when the journal is off or failed."""
    if not enabled():
        return False
    return append(
        {
            "type": kind if kind in ("pipeline", "release-pipeline") else "pipeline",
            "repo": _cut(repo, _NAME),
            "run": _cut(run, _NAME),
            "change": _cut(change, _NAME),
            "step": _cut(step, _NAME),
            "outcome": _cut(outcome, _NAME),
            "command": _cut(command, _COMMAND),
            "exit": exit if type(exit) is int else None,
            "start": iso(start),
            "end": iso(end),
            "duration_s": None if duration_s is None else round(duration_s, 1),
        }
    )


def append_debt(
    *,
    repo: str,
    detector: str,
    group: str,
    ticket: str,
    outcome: str,
    measured: float | None,
    target: float | None,
    start: datetime,
) -> bool:
    """Append one debt line per filing (ADR-0166, REQ-720); False when the journal is off."""
    if not enabled():
        return False
    return append(
        {
            "type": "debt",
            "stage": "debt",
            "repo": _cut(repo, _NAME),
            "detector": _cut(detector, _NAME),
            "group": _cut(group, _NAME),
            "ticket": _cut(ticket, _NAME),
            "outcome": outcome if outcome in ("filed", "reused") else "filed",
            "measured": measured,
            "target": target,
            "start": iso(start),
        }
    )


def append_bd_gc(
    *,
    repo: str,
    ok: bool,
    duration_s: float,
    store_before: int,
    store_after: int,
    reason: str | None = None,
) -> bool:
    """Append one bd-gc line (ADR-0115); `reason` only for a failure."""
    if not enabled():
        return False
    entry: dict[str, Any] = {
        "type": "bd-gc",
        "repo": _cut(repo, _NAME),
        "ok": ok,
        "duration_s": round(duration_s, 1),
        "store_before": int(store_before),
        "store_after": int(store_after),
    }
    if not ok:
        entry["reason"] = _cut(reason or "", 200)
    return append(entry)


def append_bd_calls(
    *, repo: str, calls: dict[str, int], cache_hits: int, run_s: float, wait_s: float
) -> bool:
    """Append one bd-calls line of a db: calls since the last line (ADR-0115 Decision 8)."""
    if not enabled():
        return False
    return append(
        {
            "type": "bd-calls",
            "repo": _cut(repo, _NAME),
            "calls": {_cut(k, 32): int(calls[k]) for k in sorted(calls)},
            "cache_hits": int(cache_hits),
            "run_s": round(run_s, 1),
            "wait_s": round(wait_s, 1),
        }
    )


def append_flow_drift(
    *, repo: str, unit: str, kind: str, frm: str, outcome: str, to: str, expected: str | None
) -> bool:
    """Append one flow-drift line: a transition the flow definition does not expect (ADR-0139)."""
    if not enabled():
        return False
    return append(
        {
            "type": "flow-drift",
            "at": iso(now()),
            "repo": _cut(repo, _NAME),
            "unit": _cut(unit, _NAME),
            "level": "ticket",
            "kind": _cut(kind, 32),
            "from": _cut(frm, _NAME),
            "outcome": _cut(outcome, _NAME),
            "to": _cut(to, _NAME),
            "expected": _cut(expected, _NAME),
        }
    )


def append_gate_discarded(*, ticket: str, repo: str, target: str, commit: str, reason: str) -> bool:
    """Record a passed merge gate discarded because its target moved."""
    if not enabled():
        return False
    return append(
        {
            "type": "gate_discarded",
            "ticket": _cut(ticket, _NAME),
            "repo": _cut(repo, _NAME),
            "target": _cut(target, _NAME),
            "commit": _cut(commit, _NAME),
            "reason": _cut(reason, _NAME),
            "at": iso(now()),
        }
    )


REPORT_FILES = 16
REPORT_BYTES = 8 * 2**20
REPORT_SLOWEST = 20
REPORT_FILES_SHOWN = 30
REPORT_GROUPS = 30
REPORT_TEXT = 300
_REPORT_DEPTH = 64
_REPORT_TIME_MAX = 10**6
_REPORT_TABLE = 4000
_REPORT_KEEP = 1000
_REPORT_REASONS = ("count", "size", "type", "encoding", "doctype", "parse")
_XML_DECL = re.compile(r"<\?xml\s[^>]*?encoding\s*=\s*([\"'])(.*?)\1", re.DOTALL)


class _Skip(Exception):
    """One report file is refused; the argument is its reason word."""


def _clean_text(s: str) -> str:
    """Drop the characters of category Cc, Zl and Zp, then cut to REPORT_TEXT."""
    kept = "".join(ch for ch in s if unicodedata.category(ch) not in ("Cc", "Zl", "Zp"))
    return kept[:REPORT_TEXT]


def _group(src: str, is_file: bool) -> str:
    """The first two path or dotted segments of a case source, joined by `/`."""
    if is_file:
        dot = src.rfind(".")
        if dot > src.rfind("/"):
            src = src[:dot]
    parts = [p for p in re.split(r"[/\\.]", src) if p]
    return "/".join(parts[:2]) or "(none)"


def _case_time(raw: str | None) -> float:
    try:
        t = float(raw) if raw is not None else 0.0
    except ValueError:
        return 0.0
    return t if 0 <= t <= _REPORT_TIME_MAX else 0.0


def _read_report(path: str) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        raise _Skip("type") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise _Skip("type")
        if st.st_size > REPORT_BYTES:
            raise _Skip("size")
        chunks: list[bytes] = []
        left = REPORT_BYTES + 1
        while left > 0:
            chunk = os.read(fd, min(left, 1 << 20))
            if not chunk:
                break
            chunks.append(chunk)
            left -= len(chunk)
    except OSError:
        raise _Skip("type") from None
    finally:
        os.close(fd)
    data = b"".join(chunks)
    if len(data) > REPORT_BYTES:
        raise _Skip("size")
    return data


def _check_report(data: bytes) -> None:
    if b"\0" in data:
        raise _Skip("encoding")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _Skip("encoding") from None
    m = _XML_DECL.match(text)
    if m and m.group(2).upper() != "UTF-8":
        raise _Skip("encoding")
    if "<!doctype" in text.lower():
        raise _Skip("doctype")


class _Agg:
    """Running totals of the cases read; the key tables stay bounded."""

    def __init__(self) -> None:
        self.count = self.failed = self.skipped = 0
        self.seconds = 0.0
        self.slowest: dict[str, float] = {}
        self.files: dict[str, list] = {}
        self.groups: dict[str, list] = {}

    def add(self, name: str, src: str, grp: str, secs: float, bad: bool, skip: bool) -> None:
        self.count += 1
        self.failed += bad
        self.skipped += skip
        self.seconds += secs
        self.slowest[name] = max(self.slowest.get(name, 0.0), secs)
        for table, key in ((self.files, src or "(none)"), (self.groups, grp)):
            row = table.setdefault(key, [0.0, 0])
            row[0] += secs
            row[1] += 1
        self._prune()

    def merge(self, other: _Agg) -> None:
        self.count += other.count
        self.failed += other.failed
        self.skipped += other.skipped
        self.seconds += other.seconds
        for name, secs in other.slowest.items():
            self.slowest[name] = max(self.slowest.get(name, 0.0), secs)
        for mine, theirs in ((self.files, other.files), (self.groups, other.groups)):
            for key, (secs, n) in theirs.items():
                row = mine.setdefault(key, [0.0, 0])
                row[0] += secs
                row[1] += n
        self._prune()

    def _prune(self) -> None:
        """Keep the top _REPORT_KEEP keys by seconds once a table passes _REPORT_TABLE."""
        if len(self.slowest) > _REPORT_TABLE:
            self.slowest = {k: v for k, v in _top(self.slowest, False)}
        for name in ("files", "groups"):
            table = getattr(self, name)
            if len(table) > _REPORT_TABLE:
                setattr(self, name, {k: [v, n] for k, v, n in _top(table, True)})


def _top(table: dict, with_count: bool) -> list[tuple]:
    rows = []
    for key, val in table.items():
        rows.append((key, *val) if with_count else (key, val))
    rows.sort(key=lambda r: (-r[1], r[0]))
    return rows[:_REPORT_KEEP]


def _parse_report(data: bytes) -> _Agg:
    """Fold the testcases of one file into a fresh aggregate, streaming."""
    agg = _Agg()
    stack: list = []
    cases: list = []  # open testcases: (element, attributes, child tags)
    try:
        for event, el in ET.iterparse(BytesIO(data), events=("start", "end")):  # noqa: S314 (no DOCTYPE, depth capped)
            if event == "start":
                if len(stack) >= _REPORT_DEPTH:
                    raise _Skip("parse")
                stack.append(el)
                if el.tag == "testcase":
                    cases.append((el, dict(el.attrib), set()))
                continue
            stack.pop()
            if cases and cases[-1][0] is el:
                _, attrs, kids = cases.pop()
                file = _clean_text(attrs.get("file") or "")
                cls = _clean_text(attrs.get("classname") or "")
                src = file or cls
                failed = bool(kids & {"failure", "error"})
                agg.add(
                    _clean_text(f"{src}::{attrs.get('name') or ''}"),
                    src,
                    _group(src, bool(file)),
                    _case_time(attrs.get("time")),
                    failed,
                    "skipped" in kids and not failed,
                )
            elif cases and stack and stack[-1] is cases[-1][0]:
                cases[-1][2].add(el.tag)
            if stack:
                stack[-1].remove(el)
    except _Skip:
        raise
    except Exception:  # noqa: BLE001 (any parser error skips the file)
        raise _Skip("parse") from None
    return agg


def _ranked(table: dict, limit: int, with_count: bool) -> list[list]:
    rows = []
    for key, val in table.items():
        secs, n = val if with_count else (val, 0)
        row = [key, round(secs, 3)]
        rows.append(row + [n] if with_count else row)
    rows.sort(key=lambda r: (-r[1], r[0]))
    return rows[:limit]


def junit_summary(directory: Path) -> tuple[dict | None, str]:
    """(the `tests` summary or None, a problem text or ""); ADR-0028 Decision 4."""
    try:
        return _junit_summary(directory)
    except Exception:  # noqa: BLE001 (never raises)
        return None, "report unreadable"


def _junit_summary(directory: Path) -> tuple[dict | None, str]:
    try:
        with os.scandir(directory) as it:
            names = sorted(
                e.name for e in it if e.name.endswith(".xml") and e.is_file(follow_symlinks=False)
            )
    except OSError:
        return None, "no JUnit files"
    if not names:
        return None, "no JUnit files"
    skipped = dict.fromkeys(_REPORT_REASONS, 0)
    skipped["count"] = max(0, len(names) - REPORT_FILES)
    read = 0
    total = _Agg()
    for name in names[:REPORT_FILES]:
        try:
            data = _read_report(os.path.join(directory, name))
            _check_report(data)
            agg = _parse_report(data)
        except _Skip as e:
            skipped[str(e)] += 1
            continue
        read += 1
        total.merge(agg)
    nskip = sum(skipped.values())
    problem = ""
    if nskip:
        why = ",".join(r for r in _REPORT_REASONS if skipped[r])
        problem = f"read {read} of {len(names)} files ({nskip} skipped: {why})"
    if not total.count:
        return None, problem or ("no test cases" if read else "")
    return {
        "count": total.count,
        "failed": total.failed,
        "skipped": total.skipped,
        "seconds": round(total.seconds, 3),
        "slowest": _ranked(total.slowest, REPORT_SLOWEST, False),
        "files": _ranked(total.files, REPORT_FILES_SHOWN, True),
        "groups": _ranked(total.groups, REPORT_GROUPS, True),
    }, problem


def status_word(res: object) -> str | None:
    """The `status` field of an agent line from a parsed result file (ADR-0022 Decision 2)."""
    if not isinstance(res, dict) or not isinstance(res.get("status"), str):
        return None
    s = res["status"]
    return s if _STATUS_RE.fullmatch(s) else "other"


def clean_usage(u: object) -> dict | None:
    """Only the six known usage keys with checked types; None when no token field is valid."""
    if not isinstance(u, dict):
        return None
    out: dict = {}
    valid = False
    for k in _COUNT_KEYS:
        v = u.get(k)
        if type(v) is int and v >= 0:
            out[k] = min(v, _MAX_TOKEN_COUNT)
            valid = True
        else:
            out[k] = 0
    if not valid:
        return None
    models: list[str] = []
    raw = u.get("models")
    if isinstance(raw, list):
        for m in raw:
            if isinstance(m, str):
                m = "".join(c if c.isprintable() else "?" for c in m[:_MODEL])
                if m != "<synthetic>":
                    models.append(m)
    out["models"] = sorted(set(models))[:_MAX_MODELS]
    c = u.get("cost_usd")
    ok = type(c) is int or (type(c) is float and math.isfinite(c))
    out["cost_usd"] = c if ok and c >= 0 else None  # type: ignore[operator]
    return out


def _num(v: object) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool)


def _fin(v: object) -> bool:
    """True for a real number whose float value is finite (huge ints included, no raise)."""
    if not _num(v):
        return False
    try:
        return math.isfinite(float(v))  # type: ignore[arg-type]
    except OverflowError:
        return False


def _finite_or_none(v: float | None) -> float | None:
    return v if v is not None and _fin(v) else None


def summarize(lines: list[dict], key: Callable[[dict], str | None], *, gates: bool) -> list[dict]:
    """Aggregate journal lines into one row per `key(line)`, sorted by first start."""
    rows: dict[str, dict[str, Any]] = {}
    for ln in lines:
        name = key(ln)
        if name is None:
            continue
        agent = ln.get("type") == "agent"
        if not agent and not (gates and ln.get("type") == "gate"):
            continue
        r = rows.setdefault(
            name,
            {
                "name": name,
                "runs": 0,
                "agent_s": 0,
                "gate_s": 0,
                "input": 0,
                "cached_input": 0,
                "cache_write": 0,
                "output": 0,
                "cost_usd": None,
                "runs_with_usage": 0,
                "first": None,
            },
        )
        start = ln.get("start")
        if isinstance(start, str) and (r["first"] is None or start < r["first"]):
            r["first"] = start
        dur = ln.get("duration_s")
        if not agent:
            if _num(dur):
                r["gate_s"] += dur
            continue
        r["runs"] += 1
        if _num(dur):
            r["agent_s"] += dur
        u = ln.get("usage")
        if not isinstance(u, dict):
            continue
        r["runs_with_usage"] += 1
        for k in _COUNT_KEYS:
            v = u.get(k)
            if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
                r[k] += v
        cost = u.get("cost_usd")
        if _num(cost):
            r["cost_usd"] = (r["cost_usd"] or 0) + cost  # type: ignore[operator]
    return sorted(rows.values(), key=lambda r: (r["first"] is None, r["first"] or "", r["name"]))


def _median(times: list[float]) -> float | None:
    try:
        return statistics.median(times) if times else None
    except OverflowError:
        return None


def scope_rows(lines: list[dict]) -> list[dict]:
    """One row per gate scope and profile: gates, reused, total and median seconds.

    Rows follow `SCOPES` order; within a scope auto workers come first, then workers and nice,
    an unknown profile last (ADR-0049 Decision 5)."""
    acc: dict[tuple[str, Profile | None], dict] = {}
    for ln in lines:
        if ln.get("type") != "gate":
            continue
        scope = gate_scope(ln)
        if scope is None:
            continue
        r = acc.setdefault(
            (scope, gate_profile(ln)), {"gates": 0, "reused": 0, "gate_s": 0, "times": []}
        )
        r["gates"] += 1
        dur = ln.get("duration_s")
        reused = ln.get("outcome") == "reused"
        r["reused"] += reused
        if _fin(dur):
            r["gate_s"] += dur
            if not reused:
                r["times"].append(dur)

    def order(key: tuple[str, Profile | None]) -> tuple:
        scope, prof = key
        if prof is None:
            return (SCOPES.index(scope), 1, (0, ""), 0, 0)
        host, workers, nice = prof
        return (
            SCOPES.index(scope),
            0,
            (0, "") if host is None else (1, host),
            0 if workers is None else workers,
            nice,
        )

    return [
        {
            "scope": scope,
            "profile": profile_text(prof),
            "host": None if prof is None else prof[0],
            "gate_workers": None if prof is None else prof[1],
            "nice": None if prof is None else prof[2],
            "gates": r["gates"],
            "reused": r["reused"],
            "gate_s": _finite_or_none(r["gate_s"]),
            "median_s": _finite_or_none(_median(r["times"])),
        }
        for (scope, prof), r in sorted(acc.items(), key=lambda kv: order(kv[0]))
    ]


UNMARKED = "(unmarked)"


def _gate_phase_times(ln: dict) -> list[tuple[str, float]] | None:
    """(name, duration) of each valid phase of a gate line, plus `(unmarked)` when the gate's
    own duration is known; None for a line without `phases` (ADR-0108)."""
    if ln.get("type") != "gate":
        return None
    raw = ln.get("phases")
    if not isinstance(raw, list) or not raw:
        return None
    out: list[tuple[str, float]] = []
    for p in raw:
        name = p.get("name") if isinstance(p, dict) else None
        dur = p.get("duration_s") if isinstance(p, dict) else None
        # a negative duration is forged (REQ-536): skipped, like a non-finite one
        if isinstance(name, str) and name and _fin(dur) and float(dur) >= 0:  # type: ignore[arg-type]
            out.append((name, float(dur)))  # type: ignore[arg-type]
    if not out:
        return None
    total = ln.get("duration_s")
    if _fin(total):
        out.append((UNMARKED, max(0.0, float(total) - sum(d for _, d in out))))  # type: ignore[arg-type]
    return out


def phase_rows(lines: list[dict]) -> list[dict]:
    """One row per repo, stage, scope and phase name over the gate lines with `phases`:
    `gates`, `median_s` and `total_s`; `(unmarked)` is the gate time outside the phases, never
    below 0. Rows are sorted by total, largest first (REQ-536)."""
    acc: dict[tuple[str, str, str, str], list[float]] = {}
    for ln in lines:
        times = _gate_phase_times(ln)
        if times is None:
            continue
        repo, stage = ln.get("repo"), ln.get("stage")
        key = (
            repo if isinstance(repo, str) else "-",
            stage if isinstance(stage, str) else "-",
            gate_scope(ln) or "-",
        )
        for name, dur in times:
            acc.setdefault((*key, name), []).append(dur)
    rows: list[dict[str, Any]] = []
    for (repo, stage, scope, name), durs in acc.items():
        total = _finite_or_none(sum(durs))
        median = _finite_or_none(_median(durs))
        rows.append(
            {
                "repo": repo,
                "stage": stage,
                "scope": scope,
                "phase": name,
                "gates": len(durs),
                "median_s": None if median is None else round(median, 1),
                "total_s": None if total is None else round(total, 1),
            }
        )
    rows.sort(
        key=lambda r: (-float(r["total_s"] or 0), r["repo"], r["stage"], r["scope"], r["phase"])
    )
    return rows


def debt_phases(window_lines: list[dict]) -> dict[str, dict] | None:
    """Per phase name of the debt window: the number of gates with it and their median
    duration, plus `(unmarked)`; None when no window line carries `phases` (REQ-537)."""
    acc: dict[str, list[float]] = {}
    for ln in window_lines:
        for name, dur in _gate_phase_times(ln) or []:
            acc.setdefault(name, []).append(dur)
    if not acc:
        return None
    out = {}
    for name in sorted(acc, key=lambda n: (n == UNMARKED, n)):
        median = _finite_or_none(_median(acc[name]))
        out[name] = {
            "gates": len(acc[name]),
            "median_s": None if median is None else round(median, 1),
        }
    return out


def debt_rows(lines: list[dict]) -> list[dict]:
    """One row per (repo, detector) of the `debt` lines (ADR-0166 Decision 7, REQ-720), sorted
    by repo then detector: the filed and reused counts, and measured, target and ticket of the
    newest line in file order. Malformed lines are skipped."""
    acc: dict[tuple[str, str], dict[str, Any]] = {}
    for ln in lines:
        if ln.get("type") != "debt":
            continue
        repo, det, outcome = ln.get("repo"), ln.get("detector"), ln.get("outcome")
        if not isinstance(repo, str) or not isinstance(det, str):
            continue
        if outcome not in ("filed", "reused"):
            continue
        row = acc.setdefault((repo, det), {"repo": repo, "detector": det, "filed": 0, "reused": 0})
        row[outcome] += 1
        ticket = ln.get("ticket")
        row["measured"] = _measured(ln.get("measured"), 3)
        row["target"] = _measured(ln.get("target"), 3)
        row["ticket"] = ticket if isinstance(ticket, str) else None
    return [acc[k] for k in sorted(acc)]


def host_filter(lines: list[dict], host: str) -> list[dict]:
    """The lines whose valid `host` is `host`; `unknown` keeps those without a valid host."""
    if host == UNKNOWN_HOST:
        return [ln for ln in lines if _host(ln.get("host")) is None]
    return [ln for ln in lines if _host(ln.get("host")) == host]


def host_rows(lines: list[dict]) -> list[dict]:
    """One row per host (`unknown` for lines without a valid one, last): the CPU model,
    memory and `cpus` of its newest gate line, its first and last start, runs and gates."""
    acc: dict[str, dict] = {}
    for ln in lines:
        kind = ln.get("type")
        if kind not in ("agent", "gate"):
            continue
        name = _host(ln.get("host")) or UNKNOWN_HOST
        r = acc.setdefault(
            name,
            {"first": None, "last": None, "runs": 0, "gates": 0, "newest": None, "newest_at": ""},
        )
        start = ln.get("start")
        if isinstance(start, str):
            if r["first"] is None or start < r["first"]:
                r["first"] = start
            if r["last"] is None or start > r["last"]:
                r["last"] = start
        if kind == "agent":
            r["runs"] += 1
            continue
        r["gates"] += 1
        at = start if isinstance(start, str) else ""
        if r["newest"] is None or at >= r["newest_at"]:
            r["newest"], r["newest_at"] = ln, at
    return [
        {
            "host": name,
            "cpu_model": _cpu_model(r["newest"].get("cpu_model")) if r["newest"] else None,
            "mem_mb": _count(r["newest"].get("mem_mb")) if r["newest"] else None,
            "cpus": _count(r["newest"].get("cpus")) if r["newest"] else None,
            "first": r["first"],
            "last": r["last"],
            "runs": r["runs"],
            "gates": r["gates"],
        }
        for name, r in sorted(acc.items(), key=lambda kv: (kv[0] == UNKNOWN_HOST, kv[0]))
    ]


def _entries(tests: object, key: str, width: int) -> list[tuple]:
    """The well-formed `[name, seconds(, count)]` entries of `tests[key]`; others are skipped."""
    if not isinstance(tests, dict) or not isinstance(tests.get(key), list):
        return []
    out: list[tuple] = []
    for e in tests[key]:
        if not isinstance(e, list | tuple) or len(e) < width:
            continue
        name, secs = e[0], e[1]
        if not isinstance(name, str) or not _fin(secs) or secs < 0:
            continue
        if width == 3:
            count = e[2]
            if not isinstance(count, int) or isinstance(count, bool) or count < 0:
                continue
            out.append((name, secs, count))
        else:
            out.append((name, secs))
    return out


def _ranked_rows(
    samples: dict[str, list[float]], counts: dict[str, int], label: str, limit: int | None
) -> list[dict]:
    rows: list[dict[str, Any]] = []
    for name, secs in samples.items():
        row: dict[str, Any] = {label: name, "mean": sum(x / len(secs) for x in secs)}
        if label == "test":
            row["max"] = max(secs)
        else:
            row["tests"] = counts[name]
        row["gates"] = len(secs)
        rows.append(row)
    rows.sort(key=lambda r: (-r["mean"], r[label]))
    return rows[:limit]


def test_tables(
    lines: list[dict],
    change: Callable[[dict], str | None] | None = None,
    *,
    history: list[dict] | None = None,
    e2e_group: Mapping[str, str] | None = None,
) -> dict[str, list[dict]]:
    """The tables of `orch metrics --tests` (ADR-0028 Decision 5, ADR-0029 Decision 9): tests,
    files, groups, trend, budget.

    `change` names the change of a line (default: its ticket); never raises on odd lines.
    `history` is the whole journal (default `lines`) and holds the references of the budget.
    """
    samples: dict[str, dict[str, list[float]]] = {"tests": {}, "files": {}, "groups": {}}
    counts: dict[str, dict[str, int]] = {"files": {}, "groups": {}}
    trend: dict[str, dict] = {}
    repos: set[str] = set()
    for ln in lines:
        if ln.get("type") != "gate":
            continue
        tests = ln.get("tests")
        for e in _entries(tests, "slowest", 2):
            samples["tests"].setdefault(e[0], []).append(e[1])
        for key in ("files", "groups"):
            for name, secs, count in _entries(tests, key, 3):
                samples[key].setdefault(name, []).append(secs)
                counts[key][name] = count
        dur, start = ln.get("duration_s"), ln.get("start")
        if (
            ln.get("stage") == "merge"
            and gate_scope(ln) == "full"
            and ln.get("outcome") == "passed"
            and _fin(dur)
        ):
            name = change(ln) if change else ln.get("ticket")
            if isinstance(name, str):
                if isinstance(ln.get("repo"), str):
                    repos.add(ln["repo"])
                t = trend.setdefault(name, {"times": [], "first": None})
                t["times"].append(dur)
                when = parse_time(start)
                if when is not None and (t["first"] is None or when < t["first"]):
                    t["first"] = when
    rows = [
        {
            "change": n,
            "gates": len(t["times"]),
            "median_s": _finite_or_none(_median(t["times"])),
            "first": _local_date(t["first"]),
            "_at": t["first"],
        }
        for n, t in trend.items()
    ]
    rows.sort(
        key=lambda r: (r["_at"] is None, r["_at"] or datetime.max.replace(tzinfo=UTC), r["change"])
    )
    for r in rows:
        del r["_at"]
    return {
        "tests": _ranked_rows(samples["tests"], {}, "test", 20),
        "files": _ranked_rows(samples["files"], counts["files"], "file", 20),
        "groups": _ranked_rows(samples["groups"], counts["groups"], "group", None),
        "trend": rows,
        "budget": _budget_rows(
            rows, history if history is not None else lines, repos, change, e2e_group
        ),
    }


def _budget_rows(
    trend: list[dict],
    history: list[dict],
    repos: set[str],
    change: Callable[[dict], str | None] | None,
    e2e_group: Mapping[str, str] | None,
) -> list[dict]:
    """One budget row per trend row (ADR-0029 Decision 9); `change` runs only on candidate lines
    of repos that occur in the window."""
    if not trend:
        return []
    by_change: dict[str, list[dict]] = {}
    for ln in history:
        repo = ln.get("repo") if isinstance(ln, dict) else None
        if not isinstance(repo, str) or repo not in repos or not _budget_gate(ln, repo):
            continue
        name = change(ln) if change else ln.get("ticket")
        if isinstance(name, str):
            by_change.setdefault(name, []).append(ln)
    rows = []
    for r in trend:
        n = r["change"]
        mine = by_change.get(n, [])
        result = None
        if mine:
            repo = mine[-1]["repo"]
            tickets = {ln["ticket"] for ln in mine if ln["repo"] == repo}
            group = (e2e_group or {}).get(repo) or "tests/e2e"
            result = test_budget(history, repo, tickets, group)
        rows.append(
            {
                "change": n,
                **{
                    k: None if result is None else result[k]
                    for k in (
                        "gate_s",
                        "added_s",
                        "noise_s",
                        "est_s",
                        "added_tests",
                        "added_e2e",
                    )
                },
                "suffix": "" if result is None else budget_suffix(result),
            }
        )
    return rows


def _local_date(when: datetime | None) -> str:
    if when is None:
        return "-"
    try:
        return f"{when.astimezone():%Y-%m-%d}"
    except (OverflowError, ValueError, OSError):
        return "-"


register_feature(
    Feature(
        "run-journal",
        since="0.49.0",
        keys=(),
        docs="docs/guide/how/run-journal.md, docs/reference/configuration.md",
        summary="orch records every run and gate in an append-only journal",
        default_on=True,
        tunes=("general.journal",),
        commands=("logs", "metrics"),
    ),
    module=__name__,
)
