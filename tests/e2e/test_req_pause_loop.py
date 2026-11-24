"""Security test cases REQ-69 (c), REQ-78, REQ-80 (b) and REQ-82 (a)-(d): a pause in the loop.

Every test starts `orch` against the fakes (a fake `bd`, the fake agent). The `fake` tool gets
`agent = "claude-code"` (provider `anthropic`), the `qwen` tool keeps its own provider. The pause
is seeded into `state.json` where a case needs a given state; nothing here calls a real model.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from tests.e2e.test_req_provider_pause import (
    _expire,
    _lines,
    _print_and_fail,
    _setup,
    _state,
    _ticket,
)

pytestmark = pytest.mark.component("dispatch")

DB = "csaf-toolkit"
LIMIT = "You've hit your weekly limit · resets Oct 11, 12pm (Europe/Berlin)"
MALFORMED = "state: malformed pause entry for anthropic; treated as expired"

# 2026-10-11 14:00 Berlin (CEST, UTC+2): the stated reset (12:00 Berlin) is two hours ago.
FIXED_CLOCK = """
import datetime as _dt

import importlib as _importlib

_LM = [_importlib.import_module("beads_orch.app.loop." + _n) for _n in ("common", "order", "housekeeping", "recovery", "merges", "jobs", "run")]

_KM = [_importlib.import_module("beads_orch.app.kinds." + _n)
       for _n in ("common", "work", "review", "plan", "answer", "rank", "delegate", "summary")]


def _kget(name):
    return next(getattr(m, name) for m in _KM if hasattr(m, name))


def _kset(name, value):
    for m in [m for m in _KM if hasattr(m, name)] or _KM[:1]:
        setattr(m, name, value)
from beads_orch.adapters import strategies

FIXED = _dt.datetime(2026, 10, 11, 12, 0, tzinfo=_dt.UTC)


class _Meta(type):
    def __instancecheck__(cls, obj):
        return isinstance(obj, _dt.datetime)


class FixedDatetime(_dt.datetime, metaclass=_Meta):
    @classmethod
    def now(cls, tz=None):
        return FIXED if tz is None else FIXED.astimezone(tz)


_kset("datetime", FixedDatetime)
for _m in _LM:
    if hasattr(_m, "datetime"):
        _m.datetime = FixedDatetime
strategies.now_utc = lambda: FIXED
"""

RAISING_RESUMED = """
from beads_orch.platform import hooks


@hooks.on("provider_resumed")
def boom(**kw):
    raise RuntimeError("resumed boom")


@hooks.on("provider_resumed")
def cancel(**kw):
    return False
"""


def _seed(ws, paused):
    d = ws.sys / ".orchestra"
    d.mkdir(exist_ok=True)
    (d / "state.json").write_text(json.dumps({"paused": paused}), encoding="utf-8")


def _entry(minutes, **extra):
    until = datetime.now(UTC) + timedelta(minutes=minutes)
    return {
        "until": until.isoformat(),
        "cls": "quota",
        "detail": "seeded",
        "step": 0,
        "notified": True,
        "expired": False,
        **extra,
    }


def _ran(dump):
    return [r["ticket"] for r in _lines(dump)]


# ------------------------------------------------------------------ REQ-69 (c)


def test_req69_c_reset_in_the_past_pauses_one_hour_and_does_not_spin(workspace, tmp_path):
    ws, hook, dump = _setup(workspace, tmp_path, plugin=FIXED_CLOCK, body=_print_and_fail(LIMIT))
    tid = _ticket(ws, hook)
    out = ws.orch("run", "--max", "1")
    assert f"{tid}: quota anthropic until " in out
    entry = _state(ws)["paused"]["anthropic"]
    assert entry["cls"] == "quota" and entry["detail"] == LIMIT
    assert datetime.fromisoformat(entry["until"]) == datetime(2026, 10, 11, 13, 0, tzinfo=UTC)
    assert tid in _ran(dump)
    # a second pass at the same clock starts no run of that provider
    again = ws.orch("run", "--once")
    assert _ran(dump) == [tid], "the paused provider was dispatched again (spin)"
    assert f"{tid}: quota" not in again
    assert _state(ws)["paused"]["anthropic"]["until"] == entry["until"]
    issue = ws.issues(DB)[tid]
    assert issue["status"] == "open" and "needs-human" not in issue["labels"]


# ------------------------------------------------------------------ REQ-78


def _past(_):
    return (datetime.now(UTC) - timedelta(minutes=5)).isoformat()


# `state.pause_entries` is unit-tested for every malformed shape; these three stand for the loop:
# a bad section, a bad entry and an out-of-range step.
MALFORMED_PAUSES = {
    "section-list": ([], 0),
    "until-garbage": ({"anthropic": {"until": "garbage"}}, 1),
    "step-7": ("step7", 0),
}


@pytest.mark.parametrize("case", list(MALFORMED_PAUSES))
def test_req78_malformed_pause_never_crashes_or_stalls(workspace, tmp_path, case):
    paused, logged = MALFORMED_PAUSES[case]
    if paused == "step7":
        paused = {"anthropic": {"cls": "network", "step": 7, "until": _past(0)}}
    ws, hook, dump = _setup(workspace, tmp_path)
    tid = _ticket(ws, hook)
    _seed(ws, paused)
    out = ws.orch("run", "--once")  # exit 0 (checked); two passes: dispatch, then nothing left
    assert tid in _ran(dump), out
    assert out.count(MALFORMED) == logged
    assert "Traceback" not in out
    assert "Traceback" not in ws.orch("status")
    # a following network failure pauses 1 minute, or 2 after a network entry; no IndexError
    _seed(ws, paused)
    net = _ticket(ws, hook, "FAKE_FAIL_ALWAYS: network")
    before = datetime.now(UTC)
    out = ws.orch("run", "--max", "1")
    assert f"{net}: network anthropic until " in out and "IndexError" not in out
    entry = _state(ws)["paused"]["anthropic"]
    minutes = round((datetime.fromisoformat(entry["until"]) - before).total_seconds() / 60)
    assert entry["cls"] == "network"
    assert (entry["step"], minutes) == ((1, 2) if case == "step-7" else (0, 1))


# ------------------------------------------------------------------ REQ-80 (b)


def test_req80_b_raising_resumed_handler_still_expires_and_dispatches(workspace, tmp_path):
    ws, hook, dump = _setup(workspace, tmp_path, plugin=RAISING_RESUMED, body="EXIT = 1\n")
    tid = _ticket(ws, hook)
    _seed(ws, {"anthropic": _entry(-5)})
    out = ws.orch("run", "--once")
    assert "anthropic available again" in out
    assert "failed" in out and "resumed boom" in out
    assert _state(ws)["paused"]["anthropic"]["expired"] is True
    assert tid in _ran(dump), "the waiting ticket was not dispatched in that pass"


# ------------------------------------------------------------------ REQ-82


def test_req82_a_only_the_paused_provider_is_skipped(workspace, tmp_path):
    ws, hook, dump = _setup(workspace, tmp_path)
    held_complex = _ticket(ws, hook, role="impl-complex")
    held_test = _ticket(ws, hook, role="test")
    other = _ticket(ws, hook, role="impl-simple")
    before = {t: ws.issues(DB)[t] for t in (held_complex, held_test)}
    _seed(ws, {"anthropic": _entry(60)})
    out = ws.orch("run", "--once")
    assert _ran(dump) == [other], out
    assert "waiting for anthropic until " in out
    for t, was in before.items():
        now = ws.issues(DB)[t]
        assert now["status"] == "open" and now["labels"] == was["labels"]
        assert "needs-human" not in now["labels"]
    assert _state(ws)["paused"]["anthropic"]["expired"] is False


def test_req82_b_merge_continues_during_a_pause(workspace):
    ws = workspace()
    merge = ws.bd(
        DB,
        "create",
        "Update readme",
        "-t",
        "docs",
        "-l",
        "role:arch",
        "--metadata",
        '{"test": "true"}',
        "-p",
        "0",
    )["id"]
    ws.orch("run", "--max", "1")
    assert "ready-to-merge" in ws.issues(DB)[merge]["labels"]
    toml = ws.sys / "orch.toml"
    text = toml.read_text(encoding="utf-8").replace(
        'require_approval = true\ntest_command = "true"',
        'require_approval = false\ntest_command = "true"',
    )
    toml.write_text(text.replace("[tools.fake]\n", '[tools.fake]\nagent = "claude-code"\n', 1))
    waiting = ws.bd(
        DB,
        "create",
        "Waiting",
        "-t",
        "task",
        "-l",
        "role:impl-complex",
        "--metadata",
        '{"test": "true"}',
    )["id"]
    _seed(ws, {"anthropic": _entry(60)})
    out = ws.orch("run", "--once")
    assert ws.issues(DB)[merge]["status"] == "closed", out
    issue = ws.issues(DB)[waiting]
    assert issue["status"] == "open" and "needs-human" not in issue["labels"]
    assert not (_state(ws)["tickets"].get(f"{DB}:{waiting}") or {}).get("attempts")
    assert "waiting for anthropic until " in out


def test_req82_c_expired_pause_dispatches_the_waiting_ticket(workspace, tmp_path):
    ws, hook, dump = _setup(workspace, tmp_path)
    tid = _ticket(ws, hook)
    _seed(ws, {"anthropic": _entry(60)})
    ws.orch("run", "--once")
    assert _ran(dump) == []
    _expire(ws)
    out = ws.orch("run", "--once")
    assert "anthropic available again" in out
    assert tid in _ran(dump)


def test_req82_c_removed_pause_dispatches_the_waiting_ticket(workspace, tmp_path):
    ws, hook, dump = _setup(workspace, tmp_path)
    tid = _ticket(ws, hook)
    _seed(ws, {"anthropic": _entry(60)})
    ws.orch("run", "--once")
    assert _ran(dump) == []
    assert "unpaused anthropic" in ws.orch("unpause", "anthropic")
    ws.orch("run", "--once")
    assert tid in _ran(dump)


def test_req82_d_a_restart_during_the_pause_keeps_it(workspace, tmp_path):
    ws, hook, dump = _setup(workspace, tmp_path)
    tid = _ticket(ws, hook)
    _seed(ws, {"anthropic": _entry(60)})
    until = _state(ws)["paused"]["anthropic"]["until"]
    for _ in range(3):  # each `orch run` is a fresh process
        ws.orch("run", "--once")
        assert _ran(dump) == []
        assert _state(ws)["paused"]["anthropic"]["until"] == until
        assert _state(ws)["paused"]["anthropic"]["expired"] is False
    assert "  anthropic  quota  until " in ws.orch("status")
    assert ws.issues(DB)[tid]["status"] == "open"
