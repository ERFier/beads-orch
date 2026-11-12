"""Unit tests for journal.py — append-only writer and tolerant reader (ADR-0022)."""

from __future__ import annotations

import contextlib
import json
import os
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch import pool
from beads_orch.adapters import gatebackends
from beads_orch.core import text as core_text
from beads_orch.platform import journal, statelock
from beads_orch.platform.config import C


@pytest.fixture
def jd(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    return tmp_path


def test_append_ascii_roundtrip(jd):
    cmd = "a\nb c\x1bd é "
    assert journal.append({"type": "gate", "command": cmd}) is True
    raw = (jd / "runs.jsonl").read_bytes()
    assert raw.count(b"\n") == 1 and raw.endswith(b"\n")
    assert all(b < 0x80 for b in raw)
    got = journal.read()
    assert len(got) == 1 and got[0]["command"] == cmd and got[0]["v"] == 1


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_file_mode(jd):
    journal.append({"type": "gate"})
    assert (jd / "runs.jsonl").stat().st_mode & 0o777 == 0o600


def test_two_appends_in_order(jd):
    journal.append({"type": "agent", "n": 1})
    journal.append({"type": "gate", "n": 2})
    assert [e["n"] for e in journal.read()] == [1, 2]


def test_journal_off(jd):
    C.general["journal"] = False
    assert journal.append({"type": "gate"}) is False
    assert not (jd / "runs.jsonl").exists()


def test_helpers(jd):
    assert journal.path() == jd / "runs.jsonl"
    assert journal.enabled() is True
    assert journal.iso(journal.now()).endswith("+00:00")


def _boom(exc):
    def f(*a, **k):
        raise exc

    return f


@pytest.mark.parametrize("kind", ["oserror", "timeout", "nan"])
def test_failures_return_false(jd, monkeypatch, capsys, kind):
    entry = {"type": "gate"}
    if kind == "oserror":
        monkeypatch.setattr(os, "open", _boom(OSError("secret")))
        name = "OSError"
    elif kind == "timeout":
        monkeypatch.setattr("beads_orch.platform.statelock.state_lock", _boom(TimeoutError("x")))
        monkeypatch.setattr(journal, "state_lock", _boom(TimeoutError("x")))
        name = "TimeoutError"
    else:
        entry["x"] = float("nan")
        name = "ValueError"
    assert journal.append(entry) is False
    out = capsys.readouterr().out
    assert out.count(f"journal: write failed: {name}") == 1
    assert "secret" not in out


def test_short_write(jd, monkeypatch):
    real = os.write
    calls = []

    def w(fd, data):
        calls.append(1)
        return real(fd, bytes(data)[:3]) if len(calls) == 1 else real(fd, data)

    monkeypatch.setattr(os, "write", w)
    assert journal.append({"type": "gate", "k": "value"}) is True
    assert len(calls) > 1
    assert journal.read()[0]["k"] == "value"


def test_read_skips_bad_lines(jd):
    good_a = json.dumps({"v": 1, "type": "agent"})
    good_g = json.dumps({"v": 1, "type": "gate"})
    lines = [
        good_a.encode(),
        b'{"v":2,"type":"agent"}',
        b'{"v":true,"type":"agent"}',
        b'{"type":"agent"}',
        b"[1]",
        b"x" * (2**20 + 1),
        b"[" * 500000,
        b"9" * 5000,
        b"\xff\xfe",
        b'{"v":1,"type":"x"}',
        good_g.encode(),
        b'{"v":1,"type":"agent"',
    ]
    (jd / "runs.jsonl").write_bytes(b"\n".join(lines))
    got = journal.read()
    assert [e["type"] for e in got] == ["agent", "gate"]


def test_read_long_line_without_newline_at_eof(jd):
    (jd / "runs.jsonl").write_bytes(b"x" * (2**21))
    assert journal.read() == []


def test_read_missing(jd):
    assert journal.read() == []
    assert journal.read(jd / "nope.jsonl") == []


def test_read_oserror(jd):
    (jd / "d").mkdir()
    assert journal.read(jd / "d") == []


def test_state_lock_creates_and_removes(jd):
    lock = jd / "state.lock"
    with statelock.state_lock():
        assert lock.exists()
    assert not lock.exists()
    with contextlib.suppress(RuntimeError), statelock.state_lock():
        raise RuntimeError
    assert not lock.exists()


T0 = datetime(2026, 10, 17, 12, 0, 0, tzinfo=UTC)

AGENT_KEYS = [
    "v", "type", "ticket", "repo", "role", "kind", "tool", "provider", "model", "attempt",
    "rerun", "session", "start", "end", "duration_s", "exit", "class", "status", "log",
    "transcript", "host", "usage", "peak_rss_mb", "cpu_s",
]  # fmt: skip
GATE_KEYS = [
    "v", "type", "ticket", "repo", "stage", "rerun_of", "command", "start", "end",
    "duration_s", "outcome", "flaky", "scope", "gate_workers", "nice", "host",
    "cpus", "cpu_model", "mem_mb", "peak_rss_mb", "cpu_s",
]  # fmt: skip


def _agent(**over):
    kw = dict(
        ticket="t-1", repo="r", role="implementer", kind=None, tool="claude", provider="anthropic",
        model="m", attempt=1, rerun=False, session="s", start=T0, end=T0 + timedelta(seconds=5),
        duration_s=4.96, exit=0, cls=None, status="done", log="/l", transcript=None,
        usage={"input": 1},
    )  # fmt: skip
    kw.update(over)
    return journal.append_agent(**kw)


def _gate(**over):
    kw = dict(
        ticket="t-1", repo="r", stage="attempt", rerun_of=None, command="pytest", start=T0,
        end=T0, duration_s=1.26, outcome="passed", flaky=False, scope="attempt",
    )  # fmt: skip
    kw.update(over)
    return journal.append_gate(**kw)


def test_agent_line_roundtrip(jd):
    assert _agent(cls="timeout") is True
    (e,) = journal.read()
    assert list(e) == AGENT_KEYS
    assert e["class"] == "timeout" and e["duration_s"] == 5.0
    assert e["start"] == "2026-10-17T12:00:00+00:00"
    assert e["usage"]["input"] == 1


def test_agent_line_without_usage(jd):
    assert _agent(usage=None) is True
    assert _agent(usage={"input": True}) is True
    for e in journal.read():
        assert list(e) == [k for k in AGENT_KEYS if k != "usage"]


def test_gate_line_roundtrip(jd):
    assert _gate(gate_workers=4, nice=10) is True
    assert _gate(duration_s=None, outcome="reused", resources=False) is True
    a, b = journal.read()
    assert list(a) == GATE_KEYS and a["duration_s"] == 1.3
    assert (a["gate_workers"], a["nice"]) == (4, 10)
    assert b["duration_s"] is None
    assert (b["gate_workers"], b["nice"]) == (None, 0)
    assert list(b) == GATE_KEYS[:-2]  # no resource fields


@pytest.mark.req("REQ-396")
def test_req396_backend_fields(jd):
    steps = [{"name": "unit", "status": "pass", "duration_s": 2.04, "cache_hit": True}]
    assert _gate(resources=False) is True
    assert _gate(resources=False, backend="fake-local", steps=steps, fallback_of="remote") is True
    plain, new = journal.read()
    assert list(plain) == GATE_KEYS[:-2]  # the same keys as before
    assert new["backend"] == "fake-local" and new["fallback_of"] == "remote"
    assert new["steps"] == [
        {"name": "unit", "status": "pass", "duration_s": 2.0, "cache_hit": True}
    ]
    rows = journal.summarize([new], lambda ln: ln["repo"], gates=True)
    assert rows[0]["gate_s"] == 1.3


@pytest.mark.req("REQ-561")
def test_req561_flaky_rerun_without_test_ids(jd):
    assert _gate(resources=False, flaky=True, flaky_tests=()) is True
    (line,) = journal.read()
    assert line["flaky"] is True and "flaky_tests" not in line


@pytest.mark.req("REQ-561")
def test_req561_failed_rerun(jd):
    assert _gate(resources=False, flaky=False, flaky_tests=("tests/a.py::t",)) is True
    (line,) = journal.read()
    assert "flaky_tests" not in line


@pytest.mark.req("REQ-561")
def test_req561_drops_bad_ids(jd):
    good = [f"tests/a.py::t{n}" for n in range(12)]
    bad = ["-x", "a\nb", "a" * 201, 5, None]
    assert _gate(resources=False, flaky=True, flaky_tests=(*bad, *good)) is True
    (line,) = journal.read()
    assert line["flaky_tests"] == good[:10]


@pytest.mark.req("REQ-561")
@pytest.mark.parametrize("bad", ["tests/a.py::t", {"a": 1}, [1, 2, 3], None, 7])
def test_req561_malformed_flaky_tests_read_and_summarize(jd, bad):
    assert _gate(resources=False, flaky=True, flaky_tests=("t.py::a",), stage="rerun") is True
    (line,) = journal.read()
    line["flaky_tests"] = bad
    import json

    journal.path().write_text(json.dumps(line) + "\n", encoding="utf-8")
    (back,) = journal.read()
    assert back["flaky_tests"] == bad
    rows = journal.summarize([back], lambda ln: ln["repo"], gates=True)
    assert rows[0]["gate_s"] == 1.3


@pytest.mark.req("REQ-561")
def test_req561_test_id_pattern_matches_gatebackends():
    assert journal._TEST_ID.pattern == gatebackends._ID_OK.pattern


@pytest.mark.req("REQ-561")
def test_req561_older_lines(jd):
    assert _gate(resources=False, flaky=True, stage="rerun") is True
    assert _gate(resources=False, flaky=True, flaky_tests=("t.py::a",), stage="rerun") is True
    old, new = journal.read()
    assert "flaky_tests" not in old and new["flaky_tests"] == ["t.py::a"]
    rows = journal.summarize([old, new], lambda ln: ln["repo"], gates=True)
    assert rows[0]["gate_s"] == 2.6


@pytest.mark.req("REQ-535")
def test_req535_older_lines(jd):
    phases = [
        {"name": "ruff", "start": T0, "end": T0, "duration_s": 1.26, "rc": None},
        {
            "name": "pytest",
            "start": journal.iso(T0),
            "end": journal.iso(T0),
            "duration_s": 2,
            "rc": 1,
        },
    ]
    assert _gate(resources=False) is True
    assert _gate(resources=False, phases=None) is True
    assert _gate(resources=False, outcome="reused") is True
    assert _gate(resources=False, phases=phases) is True
    old, none, reused, new = journal.read()
    assert "phases" not in old and "phases" not in none and "phases" not in reused
    assert [(p["name"], p["start"], p["duration_s"], p["rc"]) for p in new["phases"]] == [
        ("ruff", journal.iso(T0), 1.3, None),
        ("pytest", journal.iso(T0), 2.0, 1),
    ]
    assert set(new["phases"][0]) == {"name", "start", "end", "duration_s", "rc"}
    # the readers take lines with and without phases alike
    rows = journal.summarize([old, new], lambda ln: ln["repo"], gates=True)
    assert rows[0]["gate_s"] == 2.6
    assert journal.gate_profile(old) == journal.gate_profile(new)
    assert journal.gate_scope(old) == journal.gate_scope(new)


@pytest.mark.req("REQ-325")
def test_req325_field(jd):
    assert _gate(resources=False) is True
    assert _gate(resources=False, rules=("docs", "code")) is True
    plain, ruled = (json.loads(x) for x in (jd / "runs.jsonl").read_text().splitlines())
    assert (jd / "runs.jsonl").read_text().splitlines()[0] == (
        '{"v":1,"type":"gate","ticket":"t-1","repo":"r","stage":"attempt","rerun_of":null,'
        '"command":"pytest","start":"2026-10-17T12:00:00+00:00",'
        '"end":"2026-10-17T12:00:00+00:00","duration_s":1.3,"outcome":"passed","flaky":false,'
        '"scope":"attempt","gate_workers":null,"nice":0,"host":null,"cpus":null,'
        '"cpu_model":null,"mem_mb":null}'
    )
    assert "rules" not in plain and ruled["rules"] == ["docs", "code"]
    assert list(ruled).index("rules") == list(ruled).index("nice") + 1


@pytest.mark.req("REQ-325")
def test_req325_debt_window():
    def gate(duration, **extra):
        return {
            "type": "gate", "repo": "r", "stage": "merge", "scope": "full",
            "outcome": "passed", "duration_s": duration, "start": "2026-10-20T01:00:00+00:00",
        } | extra  # fmt: skip

    full = [gate(400.0) for _ in range(5)]
    lines = [x for pair in zip(full, [gate(20.0, rules=["docs"])] * 5, strict=True) for x in pair]
    assert journal.debt_window(lines, "r", None, 10) == full
    forged = [gate(20.0, rules=r) for r in (True, "docs", [], [1])]
    assert journal.debt_window(forged, "r", None, 10) == forged


def _merge_gate(**extra):
    return {
        "type": "gate", "repo": "r", "ticket": "t", "stage": "merge", "scope": "full", "outcome": "passed",
        "duration_s": 400.0, "start": "2026-10-20T01:00:00+00:00",
    } | extra  # fmt: skip


@pytest.mark.req("REQ-325")
@pytest.mark.parametrize("rules", [True, "docs", [], [1], None, {"a": 1}])
def test_req325_malformed_rules_count(rules):
    plain = _merge_gate()
    forged = _merge_gate(rules=rules)
    assert journal.debt_window([forged], "r", None, 10) == [forged]
    assert journal.debt_window([plain], "r", None, 10) == [plain]
    assert journal._budget_gate(forged, "r") is journal._budget_gate(plain, "r") is True


@pytest.mark.req("REQ-325")
@pytest.mark.parametrize("rules", [["docs"], ["docs", "code"]])
def test_req325_wellformed_rules_skipped(rules):
    line = _merge_gate(rules=rules)
    assert journal.debt_window([line], "r", None, 10) == []
    assert journal._budget_gate(line, "r") is False


@pytest.mark.req("REQ-325")
def test_req325_failed_rule_gate_not_in_window():
    failed_rule = _merge_gate(rules=["docs"], outcome="failed")
    failed_full = _merge_gate(outcome="failed")
    assert journal.debt_window([failed_rule, failed_full], "r", None, 10) == []
    passed = _merge_gate()
    assert journal.debt_window([failed_rule, passed, failed_full], "r", None, 10) == [passed]


@pytest.mark.req("REQ-325")
def test_req325_field_cut(jd):
    long = "x" * 300
    assert _gate(resources=False, ticket=long, rules=("docs", long, "code")) is True
    (line,) = journal.read()
    assert len(line["rules"][1]) == len(line["ticket"]) < 300
    assert line["rules"] == ["docs", line["ticket"], "code"]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ({"gate_workers": 4, "nice": 10}, (None, 4, 10)),
        ({}, (None, None, 0)),
        ({"gate_workers": None, "nice": 0}, (None, None, 0)),
        ({"gate_workers": True}, None),
        ({"gate_workers": "4"}, None),
        ({"gate_workers": 0}, None),
        ({"nice": 40}, None),
        ({"nice": -1}, None),
        ({"nice": False}, None),
        ({"gate_workers": 10**30}, None),
        ({"nice": 10**30}, None),
        ({"gate_workers": 4.0}, None),
        ({"nice": 4.0}, None),
        ({"nice": 19}, (None, None, 19)),
        ({"nice": 20}, None),
        ({"gate_workers": -1}, None),
        ({"gate_workers": {"n": 4}}, None),
        ({"gate_workers": [4]}, None),
        ({"nice": {"n": 4}}, None),
        ({"nice": [4]}, None),
        ({"gate_workers": "\u001b[2J"}, None),
        ({"nice": "\u001b[2J"}, None),
    ],
)
def test_req283_gate_profile(line, expected):
    assert journal.gate_profile(line) == expected


@pytest.mark.parametrize(
    ("profile", "expected"),
    [
        ((None, 4, 10), "workers 4, nice 10"),
        ((None, None, 0), "workers auto, nice 0"),
        (("b", 6, 0), "workers 6, nice 0, host b"),
        (None, "unknown"),
    ],
)
def test_req283_profile_text(profile, expected):
    assert journal.profile_text(profile) == expected


def test_req283_forged_profiles_show_as_unknown():
    forged = [True, "4", 10**30, 4.0, -1, {}, [], "\u001b[2J"]
    for field in ("gate_workers", "nice"):
        for v in forged:
            assert journal.profile_text(journal.gate_profile({field: v})) == "unknown"


def test_strings_are_cut(jd):
    _gate(command="c" * 3000, ticket="t" * 300)
    _agent(log="p" * 5000)
    g, a = journal.read()
    assert len(g["command"]) == 2000 and len(g["ticket"]) == 200
    assert len(a["log"]) == 4096


def test_append_builders_journal_off(jd):
    C.general["journal"] = False
    assert _agent() is False
    assert _gate() is False
    assert not (jd / "runs.jsonl").exists()


def test_status_word():
    assert journal.status_word({"status": "done"}) == "done"
    assert journal.status_word({"status": "Done!"}) == "other"
    assert journal.status_word({"status": "a" * 33}) == "other"
    for bad in ({"status": 5}, None, []):
        assert journal.status_word(bad) is None


def test_clean_usage_requires_token_field():
    junk = {
        "input": True, "output": -1, "x": 1, "models": ["\x1b]52;c;eA==\x07a"] * 20,
        "cost_usd": float("nan"),
    }  # fmt: skip
    assert journal.clean_usage(junk) is None
    got = journal.clean_usage({**junk, "cached_input": 5})
    assert got is not None and list(got) == list(journal.USAGE_KEYS)
    assert got["cached_input"] == 5 and got["input"] == 0 and got["cost_usd"] is None
    assert len(got["models"]) == 1
    assert "\x1b" not in got["models"][0] and "\x07" not in got["models"][0]
    assert "x" not in got


def test_clean_usage_bounds_token_counts():
    limit = 10**15
    got = journal.clean_usage(
        {
            "input": limit + 1,
            "cached_input": limit,
            "cache_write": limit + 10**20,
            "output": 1,
        }
    )
    assert got == {
        "input": limit,
        "cached_input": limit,
        "cache_write": limit,
        "output": 1,
        "models": [],
        "cost_usd": None,
    }


def test_clean_usage_models_and_cost():
    names = [f"m{i:02d}" for i in range(15)]
    models = [*names, "x" * 150, "<synthetic>", 3]
    got = journal.clean_usage({"output": 2, "models": models, "cost_usd": 1.5})
    assert got["models"] == sorted(got["models"]) and len(got["models"]) == 10
    assert all(len(m) <= 100 for m in got["models"]) and "<synthetic>" not in got["models"]
    assert got["cost_usd"] == 1.5
    long_only = journal.clean_usage({"output": 1, "models": ["x" * 150]})
    assert long_only["models"] == ["x" * 100]
    for bad in (True, -1, float("inf"), "1"):
        assert journal.clean_usage({"output": 1, "cost_usd": bad})["cost_usd"] is None
    assert journal.clean_usage({"output": 1, "cost_usd": 2})["cost_usd"] == 2
    assert journal.clean_usage({"output": 1, "models": "x"})["models"] == []
    for bad in (None, [], "x", 3):
        assert journal.clean_usage(bad) is None


@pytest.mark.parametrize(
    ("sec", "want"),
    [(None, "-"), (59.4, "59s"), (724.3, "12m04s"), (3600, "1h00m"), (7265, "2h01m")],
)
def test_duration_text(sec, want):
    assert core_text.duration_text(sec) == want


def _ag(change="x", start="2026-01-01T00:00:00+00:00", **kw):
    return {"type": "agent", "change": change, "start": start, **kw}


def _by_change(ln):
    return ln.get("change")


def test_summarize_usage_and_gates():
    lines = [
        _ag(duration_s=2.0, usage={"input": 1, "output": 2, "cost_usd": 0.5}) for _ in range(20)
    ] + [_ag(duration_s=1.0) for _ in range(2)]
    lines += [
        {"type": "gate", "change": "x", "duration_s": 300.0, "start": "2025-01-01"},
        {"type": "gate", "change": "x", "duration_s": None},
    ]
    (row,) = journal.summarize(lines, _by_change, gates=True)
    assert row["runs"] == 22 and row["runs_with_usage"] == 20
    assert row["cost_usd"] == 10.0 and row["gate_s"] == 300
    assert row["agent_s"] == 42.0 and row["input"] == 20 and row["output"] == 40
    assert row["first"] == "2025-01-01"
    (row,) = journal.summarize(lines, _by_change, gates=False)
    assert row["gate_s"] == 0 and row["runs"] == 22


def test_summarize_no_cost_is_none():
    (row,) = journal.summarize([_ag(usage={"input": 3})], _by_change, gates=True)
    assert row["cost_usd"] is None and row["input"] == 3


def test_summarize_wrong_types_count_as_missing():
    lines = [
        _ag(duration_s="x", usage=[], start=5),
        _ag(duration_s=True, usage={"input": True, "cost_usd": "1", "output": -4}),
    ]
    (row,) = journal.summarize(lines, _by_change, gates=True)
    assert row["runs"] == 2 and row["runs_with_usage"] == 1
    assert row["agent_s"] == 0 and row["input"] == 0 and row["output"] == 0
    assert row["cost_usd"] is None and row["first"] == "2026-01-01T00:00:00+00:00"


def test_summarize_sorted_and_skips_none_key():
    lines = [
        _ag("b", start="2026-02-01"),
        _ag("a", start="2026-03-01"),
        _ag("c", start=None),
        _ag(None, start="2020-01-01"),
        {"type": "other", "change": "a"},
    ]
    rows = journal.summarize(lines, _by_change, gates=True)
    assert [r["name"] for r in rows] == ["b", "a", "c"]


def _pipeline(**kw):
    t = datetime(2026, 1, 1, tzinfo=UTC)
    d = dict(
        repo="r",
        run="abc",
        change="c",
        step="command:install",
        outcome="done",
        command="make",
        exit=0,
        start=t,
        end=t + timedelta(seconds=41.24),
        duration_s=41.24,
    )
    return journal.append_pipeline(**{**d, **kw})


def test_pipeline_line_roundtrip(jd):
    assert _pipeline() is True
    assert _pipeline(run=None, command=None, exit=None, duration_s=None) is True
    a, b = journal.read()
    assert list(a) == [
        "v",
        "type",
        "repo",
        "run",
        "change",
        "step",
        "outcome",
        "command",
        "exit",
        "start",
        "end",
        "duration_s",
    ]
    assert a["type"] == "pipeline" and a["step"] == "command:install" and a["exit"] == 0
    assert a["duration_s"] == 41.2 and a["command"] == "make"
    assert b["run"] is None and b["command"] is None and b["duration_s"] is None


def test_pipeline_command_cut_and_bool_exit(jd):
    _pipeline(command="c" * 5000, exit=True)
    (e,) = journal.read()
    assert len(e["command"]) == 2000 and e["exit"] is None


def test_pipeline_journal_off(jd):
    C.general["journal"] = False
    assert _pipeline() is False
    assert not (jd / "runs.jsonl").exists()


def test_summarize_ignores_pipeline_lines():
    base = [
        _ag(duration_s=2.0, usage={"input": 1}),
        {"type": "gate", "change": "x", "duration_s": 3.0},
    ]
    extra = [
        {"type": "pipeline", "change": "x", "duration_s": 99.0, "start": "2020-01-01"},
        *base,
    ]
    for gates in (True, False):
        assert journal.summarize(extra, _by_change, gates=gates) == journal.summarize(
            base, _by_change, gates=gates
        )


def test_req273_platform_without_readings(jd):
    assert _agent(peak_rss_mb=None, cpu_s=None) is True
    assert _gate(peak_rss_mb=None, cpu_s=None) is True
    assert _agent(peak_rss_mb=312.4, cpu_s=2.26) is True
    a, g, m = journal.read()
    assert (a["peak_rss_mb"], a["cpu_s"], g["peak_rss_mb"], g["cpu_s"]) == (None,) * 4
    assert (m["peak_rss_mb"], m["cpu_s"]) == (312, 2.3)


def test_req273_fields_are_numbers_only(jd):
    _gate(peak_rss_mb=1234.6, cpu_s=0.04)
    _gate(peak_rss_mb="1234", cpu_s="9")
    _agent(peak_rss_mb=True, cpu_s=-1)
    _agent(peak_rss_mb=float("nan"), cpu_s=float("nan"))
    _agent(peak_rss_mb=float("inf"), cpu_s=float("-inf"))
    g1, g2, a1, a2, a3 = journal.read()
    assert (g1["peak_rss_mb"], g1["cpu_s"]) == (1235, 0.0)
    assert isinstance(g1["peak_rss_mb"], int)
    assert (g2["peak_rss_mb"], g2["cpu_s"]) == (None, None)
    assert (a1["peak_rss_mb"], a1["cpu_s"]) == (None, None)
    assert a2["peak_rss_mb"] is None and a2["cpu_s"] is None
    assert (a3["peak_rss_mb"], a3["cpu_s"]) == (None, None)


def test_req273_huge_integer_keeps_the_line(jd):
    # a huge int is no float: it must not raise OverflowError and drop the whole line
    assert _agent(peak_rss_mb=10**309, cpu_s=10**309) is True
    assert _gate(peak_rss_mb=10**309, cpu_s=10**309) is True
    a, g = journal.read()
    assert a["type"] == "agent" and g["type"] == "gate"


def test_req273_line_from_older_orch(jd):
    old = {"v": 1, "type": "gate", "ticket": "t", "repo": "r", "stage": "attempt",
           "command": "x", "start": "2026-10-17T12:00:00+00:00",
           "end": "2026-10-17T12:00:01+00:00", "duration_s": 1.0, "outcome": "passed",
           "flaky": False, "scope": "attempt"}  # fmt: skip
    (jd / "runs.jsonl").write_text(json.dumps(old) + "\n", encoding="utf-8")
    _gate()
    a, b = journal.read()
    assert a.get("peak_rss_mb") is None and a.get("cpu_s") is None
    assert "peak_rss_mb" not in a and b["peak_rss_mb"] is None


@pytest.mark.req("REQ-334")
@pytest.mark.parametrize(
    ("kind", "over", "want"),
    [
        ("agent", {"host": "xeon-vm"}, {"host": "xeon-vm"}),
        (
            "gate",
            {"host": "ab12cd34ef56", "cpus": 8, "cpu_model": "Xeon 6", "mem_mb": 16000},
            {"host": "ab12cd34ef56", "cpus": 8, "cpu_model": "Xeon 6", "mem_mb": 16000},
        ),
        (
            "gate",
            {"outcome": "reused", "resources": False, "host": "h", "cpus": 4,
             "cpu_model": "m", "mem_mb": 2},
            {"host": "h", "cpus": 4, "cpu_model": "m", "mem_mb": 2},
        ),
        (
            "gate",
            {"host": "h", "cpus": 2, "cpu_model": None, "mem_mb": None},
            {"host": "h", "cpus": 2, "cpu_model": None, "mem_mb": None},
        ),
        (
            "gate",
            {"host": "bad host/\n", "cpus": True, "cpu_model": "x" * 101, "mem_mb": 0},
            {"host": None, "cpus": None, "cpu_model": None, "mem_mb": None},
        ),
        ("gate", {"cpu_model": "a\x1bb", "cpus": 1.5}, {"cpu_model": None, "cpus": None}),
        ("agent", {}, {"host": None}),
    ],
)  # fmt: skip
def test_req334_line_fields(jd, kind, over, want):
    assert (_agent if kind == "agent" else _gate)(**over) is True
    (e,) = journal.read()
    assert {k: e[k] for k in want} == want
    if kind == "gate" and over.get("outcome") == "reused":
        assert "peak_rss_mb" not in e


@pytest.mark.req("REQ-334")
def test_req334_older_line(jd):
    old = {"v": 1, "type": "gate", "ticket": "t", "repo": "r", "stage": "attempt",
           "command": "x", "start": "2026-10-17T12:00:00+00:00",
           "end": "2026-10-17T12:00:01+00:00", "duration_s": 1.0, "outcome": "passed",
           "flaky": False, "scope": "attempt"}  # fmt: skip
    (jd / "runs.jsonl").write_text(json.dumps(old) + "\n", encoding="utf-8")
    (line,) = journal.read()
    assert line.get("host") is None and line.get("cpus") is None
    assert journal.gate_profile(line) == (None, None, 0)


def _full_gate(i=0, ticket=None, **extra):
    return {
        "type": "gate", "repo": "r", "ticket": ticket or f"t{i}", "stage": "merge",
        "scope": "full", "outcome": "passed", "duration_s": 400.0 + i,
        "start": f"2026-10-20T01:{i:02d}:00+00:00",
    } | extra  # fmt: skip


@pytest.mark.req("REQ-335")
@pytest.mark.parametrize(
    ("line", "expected", "text"),
    [
        pytest.param(
            {"host": "b", "gate_workers": 6, "nice": 0},
            ("b", 6, 0),
            "workers 6, nice 0, host b",
            id="set-workers",
        ),
        pytest.param(
            {"host": "b", "cpus": 6, "nice": 0},
            ("b", 6, 0),
            "workers 6, nice 0, host b",
            id="automatic-workers",
        ),
        pytest.param({"host": "b", "cpus": 6}, ("b", 6, 0), "workers 6, nice 0, host b", id="x"),
        pytest.param(
            {"host": "b", "cpus": 8}, ("b", 8, 0), "workers 8, nice 0, host b", id="resized"
        ),
        pytest.param({"host": "b"}, ("b", None, 0), "workers auto, nice 0, host b", id="no-cpus"),
        pytest.param(
            {"host": None, "cpus": None}, (None, None, 0), "workers auto, nice 0", id="null"
        ),
        pytest.param({}, (None, None, 0), "workers auto, nice 0", id="no-host"),
        pytest.param({"host": 42}, None, "unknown", id="host-int"),
        pytest.param({"host": "a b"}, None, "unknown", id="host-space"),
        pytest.param({"host": "a\u001b[2J"}, None, "unknown", id="host-control"),
        pytest.param({"host": ""}, None, "unknown", id="host-empty"),
        pytest.param({"host": "h" * 65}, None, "unknown", id="host-long"),
        pytest.param({"host": "b", "cpus": True}, None, "unknown", id="cpus-bool"),
        pytest.param({"host": "b", "cpus": 0}, None, "unknown", id="cpus-zero"),
        pytest.param({"host": "b", "cpus": 4097}, None, "unknown", id="cpus-large"),
        pytest.param({"host": "b", "cpus": "6"}, None, "unknown", id="cpus-str"),
        pytest.param({"host": "../x", "cpus": 6}, None, "unknown", id="host-path"),
        pytest.param({"host": "unknown host"}, None, "unknown", id="host-unknown-space"),
        pytest.param({"host": ["b"], "cpus": 6}, None, "unknown", id="host-list"),
        pytest.param({"host": {"b": 1}, "cpus": 6}, None, "unknown", id="host-dict"),
        pytest.param({"host": "b", "cpus": -1}, None, "unknown", id="cpus-negative"),
        pytest.param({"host": "b", "cpus": 6.0}, None, "unknown", id="cpus-float"),
        pytest.param(
            {"host": "b", "gate_workers": 6, "cpus": True}, None, "unknown", id="workers-cpus-bool"
        ),
        pytest.param(
            {"host": "b", "gate_workers": 6, "cpus": "6"}, None, "unknown", id="workers-cpus-str"
        ),
    ],
)
def test_req335_profile(line, expected, text):
    profile = journal.gate_profile(line)
    assert profile == expected
    assert journal.profile_text(profile) == text


FORGED_HOSTS = ["h" * 65, "../x", "unknown host", "un known", ["b"], {"b": 1}]
FORGED_CPUS = [0, 4097, -1, "6", True, 6.0]
FORGED_LINES = [{"host": h, "cpus": 6} for h in FORGED_HOSTS] + [
    {"host": "b", "cpus": c} for c in FORGED_CPUS
]


@pytest.mark.req("REQ-335")
@pytest.mark.parametrize("forged", FORGED_LINES, ids=[repr(f) for f in FORGED_LINES])
def test_req335_hj2_forged_line_joins_no_comparison(forged):
    def full(i, **kw):
        return _full_gate(i, **kw) | {"tests": None}

    like = [full(i, host="b", cpus=6) for i in range(3)]
    bad = full(5, **forged)
    # debt window: a forged line is dropped from the like set and never makes the window
    assert journal.debt_window([*like, bad], "r", None, 10) == []
    window = journal.debt_window([like[0], bad, *like[1:]], "r", None, 10)
    assert [x["ticket"] for x in window] == ["t0", "t1", "t2"]
    window = journal.debt_window([bad, *like], "r", None, 10)
    assert [x["ticket"] for x in window] == ["t0", "t1", "t2"]
    # test budget: neither as the change's gate (no profile) nor as an earlier "like" gate
    gate = full(9, host="b", cpus=6)
    res = journal.test_budget([bad, like[0], gate], "r", ["t9"], "tests/e2e")
    assert res["like_gates"] == 1 and res["wall_ref_ticket"] == "t0"
    res = journal.test_budget([like[0], bad | {"ticket": "c"}], "r", ["c"], "tests/e2e")
    assert res["profile"] is None and res["like_gates"] == 0 and res["added_s"] is None
    # admission estimate: only the true like gate gives samples
    measured = {"type": "gate", "repo": "r", "stage": "merge", "duration_s": 3}
    good = measured | {"host": "b", "cpus": 6, "nice": 0, "peak_rss_mb": 1000, "cpu_s": 3}
    hostile = measured | {"nice": 0, "peak_rss_mb": 9000, "cpu_s": 90} | forged
    assert pool.estimate([hostile, good], "merge", "r", "", ("b", 6, 0)) == (1250.0, 1.25, "")


@pytest.mark.req("REQ-335")
def test_req335_set_and_automatic_workers_are_one_profile():
    assert journal.gate_profile({"host": "b", "gate_workers": 6}) == journal.gate_profile(
        {"host": "b", "cpus": 6}
    )
    assert journal.gate_profile({"host": "b", "cpus": 6}) != journal.gate_profile(
        {"host": "b", "cpus": 8}
    )


@pytest.mark.req("REQ-335")
def test_req335_budget_move():
    lines = [_full_gate(0, "other", host="a", cpus=6), _full_gate(1, "change", host="b", cpus=6)]
    res = journal.test_budget(lines, "r", ["change"], "tests/e2e")
    assert res["profile"] == {"host": "b", "gate_workers": 6, "nice": 0}
    assert res["like_gates"] == 0 and res["added_s"] is None and res["noise_s"] is None
    assert journal.budget_suffix(res) == " (workers 6, nice 0, host b; 0 earlier like gates)"
    old = {"profile": {"gate_workers": 4, "nice": 10}, "like_gates": 2}
    assert journal.budget_suffix(old) == " (workers 4, nice 10; 2 earlier like gates)"


@pytest.mark.req("REQ-335")
def test_req335_debt_window_upgrade():
    old = [_full_gate(i) for i in range(10)]
    new = _full_gate(10, host="b", cpus=6)
    assert journal.debt_window([*old, new], "r", None, 10) == [new]
    assert journal.debt_window(old, "r", None, 10) == old
    res = journal.test_budget([*old, new], "r", ["t10"], "tests/e2e")
    assert res["like_gates"] == 0


@pytest.mark.req("REQ-335")
def test_req335_scope_rows_key_and_order_by_host():
    lines = [
        _full_gate(0, host="b", cpus=6),
        _full_gate(1),
        _full_gate(2, host="a", cpus=8),
        _full_gate(3, host="a", cpus=4),
        _full_gate(4, host="b!"),
    ]
    rows = journal.scope_rows(lines)
    assert [(r["host"], r["gate_workers"]) for r in rows] == [
        (None, None), ("a", 4), ("a", 8), ("b", 6), (None, None),
    ]  # fmt: skip
    assert [r["profile"] for r in rows][-1] == "unknown"


@pytest.mark.req("REQ-336")
def test_req336_host_rows():
    lines = [_full_gate(i, host="a", cpus=6, cpu_model="X", mem_mb=100) for i in range(30)]
    lines += [_full_gate(31, host="a", cpus=8, cpu_model="Y", mem_mb=200)]
    lines += [
        {"type": "agent", "host": "a", "start": f"2026-10-20T02:{i:02d}:00+00:00"}
        for i in range(40)
    ]
    lines += [_full_gate(i, host="b", cpus=2) for i in range(5)]
    lines += [{"type": "agent", "host": "b", "start": "2026-10-21T00:00:00+00:00"}] * 8
    lines += [_full_gate(40), {"type": "agent", "host": "a b"}, {"type": "other", "host": "z"}]
    rows = {r["host"]: r for r in journal.host_rows(lines)}
    assert list(rows) == ["a", "b", "unknown"]
    a = rows["a"]
    assert (a["gates"], a["runs"], a["cpus"], a["cpu_model"], a["mem_mb"]) == (31, 40, 8, "Y", 200)
    assert a["first"] == "2026-10-20T01:00:00+00:00" and a["last"] == "2026-10-20T02:39:00+00:00"
    b = rows["b"]
    assert (b["gates"], b["runs"], b["cpu_model"], b["mem_mb"]) == (5, 8, None, None)
    assert b["last"] == "2026-10-21T00:00:00+00:00"
    u = rows["unknown"]
    assert (u["gates"], u["runs"], u["cpus"]) == (1, 1, None)
    assert [len(journal.host_filter(lines, h)) for h in ("a", "b", "unknown", "c")] == [
        71,
        13,
        2,
        0,
    ]


@pytest.mark.req("REQ-336")
def test_req336_scope_rows_per_host():
    lines = [_full_gate(0, host="a", cpus=6, duration_s=490.0)]
    lines += [_full_gate(1, host="b", cpus=6, duration_s=610.0)]
    rows = journal.scope_rows(lines)
    assert [(r["scope"], r["host"], r["median_s"]) for r in rows] == [
        ("full", "a", 490.0),
        ("full", "b", 610.0),
    ]


def test_req547_rank_lines_with_and_without_step_count_under_the_ticket(jd):
    assert _agent(ticket="rk-1", kind="rank", step="bugs", prompt_bytes=10) is True
    assert _agent(ticket="rk-1", kind="rank") is True
    new, old = journal.read()
    assert new["step"] == "bugs" and new["prompt_bytes"] == 10
    assert "step" not in old and "prompt_bytes" not in old
    (row,) = journal.summarize([old, new], lambda ln: ln["ticket"], gates=False)
    (before,) = journal.summarize([old], lambda ln: ln["ticket"], gates=False)
    assert row["runs"] == 2 and before["runs"] == 1
    assert row["agent_s"] == 2 * before["agent_s"] and row["input"] == 2 * before["input"]


def test_flow_drift_line_kept_malformed_skipped_and_cut(jd):
    long = "x" * 500
    assert journal.append_flow_drift(
        repo=long, unit=long, kind="other-target", frm="a", outcome="o", to="b", expected=None
    )
    journal.append({"type": "flow-drift", "bad": float("nan")})  # not serializable: skipped
    (jd / "runs.jsonl").open("a").write("{not json\n")
    got = journal.read()
    assert len(got) == 1 and got[0]["type"] == "flow-drift"
    assert got[0]["level"] == "ticket" and got[0]["expected"] is None
    assert len(got[0]["repo"]) == 200 and len(got[0]["unit"]) == 200
    assert {"at", "kind", "from", "outcome", "to"} <= set(got[0])
