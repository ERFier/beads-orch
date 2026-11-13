"""The orch metrics commands (legacy-dissolution P2-13)."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

from ...adapters import specs as adapters_specs
from ...core import reviewresult
from ...core import text as core_text
from ...core.text import one_line
from ...platform import journal
from ...platform.config import (
    C,
)
from ...platform.util import parse_time
from ...store.state import (
    load_state,
)
from .. import specs
from .common import _CSV_HEAD, _DEBT_HEAD, _METRIC_HEAD


def _csv_cell(v):
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def _cost_text(c) -> str:
    return "-" if c is None else f"${c:.2f}"


def _metrics_cells(r: dict) -> list[str]:
    return [
        one_line(r["name"], 200),
        str(r["runs"]),
        core_text.duration_text(r["agent_s"]),
        core_text.duration_text(r["gate_s"]),
        str(r["input"]),
        str(r["cached_input"]),
        str(r["cache_write"]),
        str(r["output"]),
        _cost_text(r["cost_usd"]),
        f"{r['runs_with_usage']}/{r['runs']} runs with usage",
    ]


def _metrics_table(title: str, rows: list[dict]) -> list[str]:
    allrows = [[title, *_METRIC_HEAD], *[_metrics_cells(r) for r in rows]]
    w = [max(len(r[i]) for r in allrows) for i in range(len(allrows[0]))]
    return [
        "  ".join(c.ljust(w[i]) if i == 0 else c.rjust(w[i]) for i, c in enumerate(r)).rstrip()
        for r in allrows
    ]


def _write_metrics_csv(d: Path, name: str, rows: list[dict]) -> None:
    with open(d / f"metrics-{name}.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(_CSV_HEAD)
        for r in rows:
            w.writerow(
                [
                    _csv_cell(r["name"]),
                    r["runs"],
                    r["agent_s"],
                    r["gate_s"],
                    r["input"],
                    r["cached_input"],
                    r["cache_write"],
                    r["output"],
                    "" if r["cost_usd"] is None else r["cost_usd"],
                    r["runs_with_usage"],
                    r["runs"],
                ]
            )


def _opt(v):
    return "" if v is None else v


def _grid(head: list[str], rows: list[list[str]]) -> list[str]:
    allrows = [head, *[[one_line(c, 300) for c in r] for r in rows]]
    w = [max(len(r[i]) for r in allrows) for i in range(len(head))]
    return [
        "  ".join(c.ljust(w[i]) if i == 0 else c.rjust(w[i]) for i, c in enumerate(r)).rstrip()
        for r in allrows
    ]


def _scope_table(rows: list[dict]) -> list[str]:
    return _grid(
        ["scope", "host", "profile", "gates", "reused", "gate time", "median"],
        [
            [
                r["scope"],
                "-" if r["host"] is None else r["host"],
                r["profile"],
                str(r["gates"]),
                str(r["reused"]),
                core_text.duration_text(r["gate_s"]),
                core_text.duration_text(r["median_s"]),
            ]
            for r in rows
        ],
    )


def _phase_table(rows: list[dict]) -> list[str]:
    return _grid(
        ["gate phases", "stage", "scope", "repo", "gates", "median", "total"],
        [
            [
                r["phase"],
                r["stage"],
                r["scope"],
                r["repo"],
                str(r["gates"]),
                core_text.duration_text(r["median_s"]),
                core_text.duration_text(r["total_s"]),
            ]
            for r in rows
        ],
    )


def _review_table(rows: list[dict]) -> list[str]:
    return _grid(
        ["review findings", "runs", "findings", "late"],
        [[r["tool"], str(r["runs"]), str(r["findings"]), str(r["late"])] for r in rows],
    )


def _host_table(rows: list[dict]) -> list[str]:
    dash = lambda v: "-" if v is None else str(v)  # noqa: E731
    return _grid(
        ["host", "cpu model", "mem_mb", "cpus", "first", "last", "runs", "gates"],
        [
            [
                r["host"],
                dash(r["cpu_model"]),
                dash(r["mem_mb"]),
                dash(r["cpus"]),
                dash(r["first"]),
                dash(r["last"]),
                str(r["runs"]),
                str(r["gates"]),
            ]
            for r in rows
        ],
    )


def _write_csv(d: Path, name: str, head: list[str], rows: list[list]) -> None:
    with open(d / f"metrics-{name}.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(head)
        for r in rows:
            w.writerow([_csv_cell(c) for c in r])


def _metrics_tests(a, lines, change, history=None) -> None:
    t = journal.test_tables(
        lines,
        change,
        history=history,
        e2e_group={
            db: r.get("test_budget_e2e_group", "tests/e2e")
            for db, r in C.repos.items()
            if isinstance(r, dict)
        },
    )
    out: list[str] = []
    secs = lambda x: f"{x:.2f} s"  # noqa: E731
    specs_ = [
        ("tests", ["test", "mean", "max", "gates"], ("mean", "max")),
        ("files", ["file", "mean", "tests", "gates"], ("mean",)),
        ("groups", ["group", "mean", "tests", "gates"], ("mean",)),
    ]
    if any(t[k] for k, _, _ in specs_):
        for key, head, fl in specs_:
            if not t[key]:
                continue
            out += _grid(
                head,
                [[secs(r[c]) if c in fl else str(r[c]) for c in head] for r in t[key]],
            ) + [""]
    else:
        out += ["No gate in the window reported tests.", ""]
    if t["trend"]:
        out += _grid(
            ["change", "gates", "median", "first"],
            [
                [r["change"], str(r["gates"]), core_text.duration_text(r["median_s"]), r["first"]]
                for r in t["trend"]
            ],
        )
    if t["budget"]:
        num = lambda v, f: "-" if v is None else format(v, f)  # noqa: E731
        out += [""] + _grid(
            ["change", "gate_s", "added_s", "noise_s", "est_s", "added_tests", "added_e2e", "like"],
            [
                [
                    r["change"],
                    num(r["gate_s"], ".1f"),
                    num(r["added_s"], "+.1f"),
                    num(r["noise_s"], ".1f"),
                    num(r["est_s"], "+.1f"),
                    num(r["added_tests"], "+d"),
                    num(r["added_e2e"], "+d"),
                    r["suffix"].strip(" ()") or "-",
                ]
                for r in t["budget"]
            ],
        )
    print("\n".join(out).rstrip())
    if a.csv is None:
        return
    try:
        a.csv.mkdir(parents=True, exist_ok=True)
        for key, head, _ in specs_:
            if t[key]:
                _write_csv(a.csv, key, head, [[r[c] for c in head] for r in t[key]])
        if t["trend"]:
            _write_csv(
                a.csv,
                "trend",
                ["change", "gates", "median_s", "first"],
                [[r["change"], r["gates"], r["median_s"], r["first"]] for r in t["trend"]],
            )
        if t["budget"]:
            _write_csv(
                a.csv,
                "budget",
                ["change", "gate_s", "added_s", "noise_s", "est_s", "added_tests", "added_e2e"],
                [
                    [
                        r["change"],
                        *[
                            _opt(r[k])
                            for k in (
                                "gate_s",
                                "added_s",
                                "noise_s",
                                "est_s",
                                "added_tests",
                                "added_e2e",
                            )
                        ],
                    ]
                    for r in t["budget"]
                ],
            )
    except OSError as e:
        print(f"Cannot write {one_line(str(a.csv), 4096)}: {one_line(str(e), 200)}")
        raise SystemExit(1) from None


def _metrics_debt(a, lines) -> None:
    rows = journal.debt_rows(lines)
    num = lambda v: "-" if v is None else str(v)  # noqa: E731
    print(
        "\n".join(
            _grid(
                _DEBT_HEAD,
                [
                    [
                        r["repo"],
                        r["detector"],
                        str(r["filed"]),
                        str(r["reused"]),
                        num(r["measured"]),
                        num(r["target"]),
                        num(r["ticket"]),
                    ]
                    for r in rows
                ],
            )
        )
    )
    if a.csv is None:
        return
    try:
        a.csv.mkdir(parents=True, exist_ok=True)
        _write_csv(
            a.csv,
            "debt",
            _DEBT_HEAD,
            [[r[c] for c in _DEBT_HEAD] for r in rows],
        )
    except OSError as e:
        print(f"Cannot write {one_line(str(a.csv), 4096)}: {one_line(str(e), 200)}")
        raise SystemExit(1) from None


def cmd_metrics(a):
    host = getattr(a, "host", None)
    if host is not None and (
        host != journal.UNKNOWN_HOST and journal._HOST_RE.fullmatch(host) is None
    ):
        print(
            f"orch metrics: --host takes a host id or 'unknown', not {one_line(host, 80)!r}",
            file=sys.stderr,
        )
        return 2
    jp = journal.path()
    if not jp.exists():
        print(f"No run journal yet ({one_line(str(jp), 4096)}).")
        if not journal.enabled():
            print("The run journal is off ([general] journal = false).")
        return
    lines = history = journal.read(jp)
    if a.since is not None:
        kept = []
        for e in lines:
            t = parse_time(e.get("start"))
            if t is not None and t.astimezone().date() >= a.since:
                kept.append(e)
        lines = kept
    if host is not None:
        lines = journal.host_filter(lines, host)
        history = journal.host_filter(history, host)
        if not lines:
            print(f"no journal lines for host {host}")
            return 0
    s = load_state()
    cache: dict = {}
    groups: dict = {}

    def change(e):
        repo, tid = e.get("repo"), e.get("ticket")
        if not isinstance(repo, str) or not isinstance(tid, str):
            return None
        if (repo, tid) not in groups:
            groups[(repo, tid)] = specs.change_display(
                repo, adapters_specs.change_group(repo, tid, cache, s), s
            )
        return groups[(repo, tid)]

    def field(k):
        return lambda e: e.get(k) if isinstance(e.get(k), str) else None

    def day(e):
        t = parse_time(e.get("start"))
        return None if t is None else f"{t.astimezone():%Y-%m-%d}"

    if a.tests:
        _metrics_tests(a, lines, change, history)
        return
    if getattr(a, "debt", False):
        _metrics_debt(a, lines)
        return
    tables = [
        ("change", journal.summarize(lines, change, gates=True)),
        ("ticket", journal.summarize(lines, field("ticket"), gates=True)),
        ("role", journal.summarize(lines, field("role"), gates=False)),
        ("tool", journal.summarize(lines, field("tool"), gates=False)),
        ("day", journal.summarize(lines, day, gates=True)),
    ]
    scope = journal.scope_rows(lines)
    phases = journal.phase_rows(lines)
    out: list[str] = []
    for title, rows in tables:
        out += _metrics_table(title, rows) + [""]
    if scope:
        out += _scope_table(scope) + [""]
    if phases:
        out += _phase_table(phases) + [""]
    reviews = reviewresult.review_rows(lines)
    if reviews:
        out += _review_table(reviews) + [""]
    hosts = journal.host_rows(lines)
    if hosts:
        out += _host_table(hosts) + [""]
    agents = [e for e in lines if e.get("type") == "agent"]
    m = len(agents)
    n = sum(1 for e in agents if isinstance(e.get("usage"), dict))
    gate_s = sum(r["gate_s"] for r in tables[0][1])
    agent_s = sum(r["agent_s"] for r in tables[0][1])
    costs = [r["cost_usd"] for r in tables[0][1] if r["cost_usd"] is not None]
    out.append(
        f"Total: {m} runs, agent {core_text.duration_text(agent_s)}, "
        f"gate {core_text.duration_text(gate_s)}, cost ${sum(costs):.2f} "
        f"({n}/{m} runs with usage)"
    )
    print("\n".join(out))
    if a.csv is not None:
        try:
            a.csv.mkdir(parents=True, exist_ok=True)
            for title, rows in tables:
                _write_metrics_csv(a.csv, title, rows)
            if scope:
                _write_csv(
                    a.csv,
                    "scope",
                    [
                        "scope",
                        "host",
                        "gate_workers",
                        "nice",
                        "gates",
                        "reused",
                        "gate_s",
                        "median_s",
                    ],
                    [
                        [
                            r["scope"],
                            _opt(r["host"]),
                            _opt(r["gate_workers"]),
                            _opt(r["nice"]),
                            r["gates"],
                            r["reused"],
                            r["gate_s"],
                            _opt(r["median_s"]),
                        ]
                        for r in scope
                    ],
                )
            if phases:
                _write_csv(
                    a.csv,
                    "phases",
                    ["repo", "stage", "scope", "phase", "gates", "median_s", "total_s"],
                    [
                        [
                            r["repo"],
                            r["stage"],
                            r["scope"],
                            r["phase"],
                            r["gates"],
                            _opt(r["median_s"]),
                            _opt(r["total_s"]),
                        ]
                        for r in phases
                    ],
                )
            if hosts:
                _write_csv(
                    a.csv,
                    "hosts",
                    ["host", "cpu_model", "mem_mb", "cpus", "first", "last", "runs", "gates"],
                    [
                        [
                            r["host"],
                            *[_opt(r[k]) for k in ("cpu_model", "mem_mb", "cpus")],
                            *[one_line(_opt(r[k]), 300) for k in ("first", "last")],
                            r["runs"],
                            r["gates"],
                        ]
                        for r in hosts
                    ],
                )
        except OSError as e:
            print(f"Cannot write {one_line(str(a.csv), 4096)}: {one_line(str(e), 200)}")
            raise SystemExit(1) from None
