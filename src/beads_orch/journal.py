"""Run journal: append-only writer and tolerant reader of `runs.jsonl` (ADR-0022)."""

from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from .config import C
from .state import state_lock
from .util import log

SCHEMA_VERSION = 1
FILE_NAME = "runs.jsonl"
_MAX_LINE = 2**20
_TYPES = ("agent", "gate", "pipeline")
SCOPES = ("attempt", "integration", "full")
_NAME = 200
_PATH = 4096
_COMMAND = 2000
_MODEL = 100
_MAX_MODELS = 10
USAGE_KEYS = ("input", "cached_input", "cache_write", "output", "models", "cost_usd")
_COUNT_KEYS = USAGE_KEYS[:4]
_STATUS_RE = re.compile(r"[a-z_]{1,32}")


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
    }
    cleaned = clean_usage(usage)
    if cleaned is not None:
        d["usage"] = cleaned
    return append(d)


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
    tests: dict | None = None,
) -> bool:
    """Append one gate line (ADR-0022 Decision 2, ADR-0028 Decision 5).

    False when the journal is off or failed.
    """
    if not enabled():
        return False
    line = {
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
    }
    if isinstance(tests, dict):
        line["tests"] = tests
    return append(line)


def gate_scope(line: dict) -> str | None:
    """The scope of a gate line; lines of an older orch map by stage (ADR-0028 Decision 5)."""
    scope = line.get("scope")
    if isinstance(scope, str) and scope in SCOPES:
        return scope
    stage = line.get("stage")
    if stage in ("merge", "release"):
        return "full"
    if stage == "rerun":
        return "attempt" if line.get("rerun_of") == "attempt" else "full"
    if stage == "attempt":
        return "attempt"
    return None


def append_pipeline(
    *,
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
            "type": "pipeline",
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
            out[k] = v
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
    out["cost_usd"] = c if ok and c >= 0 else None
    return out


def duration_text(seconds: float | None) -> str:
    """Short human duration: `-`, `59s`, `12m04s`, `2h01m`."""
    if seconds is None:
        return "-"
    s = round(seconds)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m{s % 60:02d}s"
    return f"{s // 3600}h{s % 3600 // 60:02d}m"


def _num(v: object) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool)


def summarize(lines: list[dict], key: Callable[[dict], str | None], *, gates: bool) -> list[dict]:
    """Aggregate journal lines into one row per `key(line)`, sorted by first start."""
    rows: dict[str, dict] = {}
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
            r["cost_usd"] = (r["cost_usd"] or 0) + cost
    return sorted(rows.values(), key=lambda r: (r["first"] is None, r["first"] or "", r["name"]))
