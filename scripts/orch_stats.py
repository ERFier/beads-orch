#!/usr/bin/env python3
"""Statistics of orch agent runs: duration, retries, tokens, cost and test time.

Developer tool, not part of the package. Read-only sources:

- `<data_dir>/logs/<db>__<ticket>__<tool>__<start epoch>.log`: one file per agent run; its
  modification time is the end of the run. `…__<start epoch>__rerun.log` (orch 0.8.0) is the
  free continuation or repair run that followed the latest earlier run of the same ticket and tool.
- `<data_dir>/runs.jsonl`: authoritative agent usage and gate durations when available.
- Claude Code transcripts in `~/.claude/projects/*orch-worktrees*|*orch-snapshot*/*.jsonl`,
  matched to a run by start time. Tokens and cost come from the last `cost-state` row.
- Codex transcripts in `~/.codex/sessions/**/*.jsonl` (last `token_count` event).
- `bd list --all --json` for kinds, epics, titles and which ticket a review reviews.

Test time is the wall time of `pytest`/`ruff` shell calls the agents made themselves; orch's
own gate is included when recorded in the run journal. Cost is Claude Code's list-price estimate.
Runs whose transcripts live on another host (the same logs, collected there with `--out`) are
filled in with `--import-runs <that runs.csv>`.

orch's own console output is not stored by orch. A saved copy (`orch run 2>&1 | tee -a FILE`, or
`tmux capture-pane -p -S - -t <pane> > FILE`) passed with `--orch-log FILE` adds per-epic counts
of merges, flaky and skipped gates, send-backs and requested changes. Its lines carry no date, so
the counts are attributed by ticket id only; pass each saved copy once.

Usage: python scripts/orch_stats.py [--repo .] [--data-dir .orchestra] [--import-runs CSV]
                                    [--orch-log FILE] [--out DIR] [--markdown]
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
import subprocess
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

TEST_CMD = re.compile(r"\b(pytest|ruff)\b")
NO_REPLY = "no-reply"  # Claude Code writes "<synthetic>" messages when the model never answered
REVIEW_OF = re.compile(r"Review of (\S+) on branch")
ORCH_LINE = re.compile(r"^\[orch \d\d:\d\d:\d\d\] (\S+): (.*)$")
ORCH_EVENTS = (  # column, start of the message after "<ticket>: "
    ("merges", "merged into "),
    ("gate_flaky", "gate flaky"),
    ("gate_skipped", "gate skipped"),
    ("sent_back", "sent back"),
    ("changes_requested", "review requests changes"),
    ("questions", "waiting for an answer"),
    ("defects_reported", "defects reported"),
)


def ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def day(t: float) -> str:
    return datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%d")


def jsonl(path: Path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        while True:
            line = fh.readline(2**20 + 1)
            if not line:
                break
            if len(line) > 2**20:
                while line and not line.endswith("\n"):
                    line = fh.readline(2**20 + 1)
                continue
            if len(line.encode("utf-8")) > 2**20:
                continue
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if isinstance(row, dict):
                yield row


# ------------------------------------------------------------------ sources


def read_runs(logs: Path) -> list[dict]:
    runs = []
    for f in logs.glob("*.log"):
        parts = f.stem.split("__")
        rerun = len(parts) == 5 and parts[4] == "rerun"
        if len(parts) != 4 + rerun or not parts[3].isdigit():
            continue
        db, tid, tool, start = parts[:4]
        runs.append(
            dict(
                db=db,
                ticket=tid,
                tool=tool,
                start=int(start),
                rerun=int(rerun),
                end=f.stat().st_mtime,
                model="",
                cost_usd=0.0,
                input=0,
                cache_read=0,
                cache_write=0,
                output=0,
                test_s=0.0,
                test_calls=0,
                transcript="",
            )
        )
    for r in runs:
        r["minutes"] = (r["end"] - r["start"]) / 60
    return sorted(runs, key=lambda r: r["start"])


def _one_line(value: object, limit: int = 200) -> str:
    if not isinstance(value, str):
        return ""
    return "".join(c if c.isprintable() else "?" for c in value)[:limit]


def journal_number(value: object) -> int | float:
    if type(value) is int and value >= 0:
        return value
    if type(value) is float and math.isfinite(value) and value >= 0:
        return value
    return 0


def journal_time(value: object) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        timestamp = ts(value)
        datetime.fromtimestamp(timestamp, UTC)
        return timestamp
    except (ValueError, OverflowError, OSError):
        return None


def add_journal(runs: list[dict], path: Path) -> list[dict]:
    """Replace reconstructed logs by journal rows, retaining older runs."""
    gates = []
    if not path.is_file():
        return gates
    by_log = {
        f"{r['db']}__{r['ticket']}__{r['tool']}__{r['start']}"
        + ("__rerun" if r["rerun"] else "")
        + ".log": r
        for r in runs
    }
    for entry in jsonl(path):
        if type(entry.get("v")) is not int or entry["v"] != 1:
            continue
        if entry.get("type") not in ("agent", "gate"):
            continue
        start = journal_time(entry.get("start"))
        if start is None:
            continue
        if entry["type"] == "gate":
            gates.append(entry)
            continue
        log = entry.get("log")
        previous = by_log.pop(Path(log).name, None) if isinstance(log, str) else None
        if previous is not None:
            runs.remove(previous)
        end = journal_time(entry.get("end"))
        if not isinstance(log, str) or not log or end is None:
            end = start
        r = dict(
            db=_one_line(entry.get("repo")),
            ticket=_one_line(entry.get("ticket")),
            tool=_one_line(entry.get("tool")),
            start=start,
            rerun=int(entry.get("rerun") is True),
            end=end,
            model=_one_line(entry.get("model")),
            cost_usd=0.0,
            input=0,
            cache_read=0,
            cache_write=0,
            output=0,
            test_s=0.0,
            test_calls=0,
            transcript="",
            minutes=(end - start) / 60,
        )
        usage = entry.get("usage")
        if isinstance(usage, dict):
            r["_journal_usage"] = True
            for col, key in (
                ("input", "input"),
                ("cache_read", "cached_input"),
                ("cache_write", "cache_write"),
                ("output", "output"),
            ):
                value = usage.get(key)
                r[col] = value if type(value) is int and value >= 0 else 0
            r["cost_usd"] = journal_number(usage.get("cost_usd"))
            names = usage.get("models")
            if isinstance(names, list):
                r["model"] = model_names(*(_one_line(n) for n in names))
            r["transcript"] = _one_line(entry.get("transcript"), 4096) or "journal"
        runs.append(r)
    runs.sort(key=lambda r: r["start"])
    return gates


def add_gates(runs: list[dict], gates: list[dict]) -> None:
    """Attribute gates to the latest preceding run of their ticket, replacing estimates."""
    by_ticket = defaultdict(list)
    for r in runs:
        by_ticket[r["db"], r["ticket"]].append(r)
    cleared = set()
    for gate in gates:
        key = (_one_line(gate.get("repo")), _one_line(gate.get("ticket")))
        candidates = by_ticket[key]
        if not candidates:
            continue
        start = journal_time(gate.get("start"))
        r = max(
            (r for r in candidates if r["start"] <= start),
            key=lambda r: r["start"],
            default=candidates[0],
        )
        if id(r) not in cleared:
            r["test_s"], r["test_calls"] = 0.0, 0
            cleared.add(id(r))
        if gate.get("outcome") != "reused":
            r["test_s"] += journal_number(gate.get("duration_s"))
            r["test_calls"] += 1


def run_at(runs: list[dict], t: float, family: str) -> dict | None:
    for r in runs:
        if r["tool"].startswith(family) and r["start"] - 5 <= t <= r["end"] + 5:
            return r
    return None


def claude_session(path: Path) -> dict:
    first, cost, usage, pending = None, None, {}, {}
    test_s, test_calls = 0.0, 0
    for r in jsonl(path):
        t = r.get("timestamp")
        if t and first is None:
            first = ts(t)
        if r.get("type") == "cost-state":
            cost = r
        msg = r.get("message") or {}
        if r.get("type") == "assistant":
            if msg.get("id") and msg.get("usage"):  # streamed rows repeat a message id
                usage[msg["id"]] = (msg.get("model", ""), msg["usage"])
            for c in msg.get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") == "Bash":
                    cmd = (c.get("input") or {}).get("command", "")
                    pending[c["id"]] = (ts(t), bool(TEST_CMD.search(cmd)))
        elif r.get("type") == "user" and isinstance(msg.get("content"), list):
            for c in msg["content"]:
                if not isinstance(c, dict) or c.get("type") != "tool_result":
                    continue
                start, is_test = pending.pop(c.get("tool_use_id"), (None, False))
                if start is not None and is_test:
                    test_s += ts(t) - start
                    test_calls += 1
    models: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0])
    usd = 0.0
    if cost and cost.get("modelUsage"):
        for m, u in cost["modelUsage"].items():
            models[m] = [
                u.get("inputTokens", 0),
                u.get("cacheReadInputTokens", 0),
                u.get("cacheCreationInputTokens", 0),
                u.get("outputTokens", 0),
            ]
        usd = cost.get("totalCostUSD", 0.0)
    else:
        for m, u in usage.values():
            a = models[m]
            a[0] += u.get("input_tokens", 0)
            a[1] += u.get("cache_read_input_tokens", 0)
            a[2] += u.get("cache_creation_input_tokens", 0)
            a[3] += u.get("output_tokens", 0)
    return dict(first=first, models=models, usd=usd, test_s=test_s, test_calls=test_calls)


def add_claude(runs: list[dict], projects: Path) -> None:
    if not projects.is_dir():
        return
    for d in projects.iterdir():
        if "orch-worktrees" not in d.name and "orch-snapshot" not in d.name:
            continue
        for f in d.glob("*.jsonl"):
            s = claude_session(f)
            r = run_at(runs, s["first"] or 0, "claude")
            if not r or r.get("_journal_usage"):
                continue
            for i, cr, cw, o in s["models"].values():
                r["input"] += i
                r["cache_read"] += cr
                r["cache_write"] += cw
                r["output"] += o
            r["model"] = model_names(r["model"], *s["models"])
            r["cost_usd"] += s["usd"]
            r["test_s"] += s["test_s"]
            r["test_calls"] += s["test_calls"]
            r["transcript"] = "claude"


def model_names(*names: str) -> str:
    real = {n for m in names for n in m.split("+")} - {"", "<synthetic>", NO_REPLY}
    return "+".join(sorted(real)) or NO_REPLY


def import_runs(runs: list[dict], path: Path) -> None:
    """Fill runs that have no transcript here from a runs.csv written elsewhere (same logs)."""
    key = lambda r: (r["db"], r["ticket"], r["tool"], float(r["start"]), str(r.get("rerun") or 0))  # noqa: E731
    by_key = {key(r): r for r in runs}
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            r = by_key.get(key(row))
            if r is None or r.get("_journal_usage") or r["transcript"] or not row["transcript"]:
                continue
            for f in ("input", "cache_read", "cache_write", "output", "test_calls"):
                r[f] = int(row[f])
            r["cost_usd"], r["test_s"] = float(row["cost_usd"]), float(row["test_s"])
            r["model"] = model_names(row["model"])
            r["transcript"] = row["transcript"]


def add_codex(runs: list[dict], sessions: Path) -> None:
    for f in sessions.glob("**/*.jsonl"):
        first, total, model, pending = None, None, "", {}
        test_s, test_calls = 0.0, 0
        for r in jsonl(f):
            p = r.get("payload") or {}
            if first is None and r.get("timestamp"):
                first = ts(r["timestamp"])
            if p.get("type") == "token_count" and p.get("info"):
                total = p["info"].get("total_token_usage")
            if r.get("type") == "turn_context":
                model = p.get("model", model)
            if p.get("type") == "function_call":
                is_test = bool(TEST_CMD.search(p.get("arguments", "")))
                pending[p.get("call_id")] = (ts(r["timestamp"]), is_test)
            if p.get("type") == "function_call_output" and p.get("call_id") in pending:
                start, is_test = pending.pop(p["call_id"])
                if is_test:
                    test_s += ts(r["timestamp"]) - start
                    test_calls += 1
        run = run_at(runs, first or 0, "codex")
        if run and total and not run.get("_journal_usage"):
            cached = total.get("cached_input_tokens", 0)
            run["input"] += total.get("input_tokens", 0) - cached
            run["cache_read"] += cached
            run["output"] += total.get("output_tokens", 0)
            run["model"] = model or "codex"
            run["test_s"] += test_s
            run["test_calls"] += test_calls
            run["transcript"] = "codex"


def link_reruns(runs: list[dict]) -> None:
    """A resumed session's transcript was matched to the first run; mark its rerun as covered."""
    for r in runs:
        if not r["rerun"] or r["transcript"]:
            continue
        same = (r["db"], r["ticket"], r["tool"])
        earlier = [
            x
            for x in runs
            if not x["rerun"]
            and (x["db"], x["ticket"], x["tool"]) == same
            and x["start"] < r["start"]
        ]
        f = max(earlier, key=lambda x: x["start"], default=None)
        if f and f["transcript"]:
            r["transcript"] = f["transcript"] + " (resumed)"
            r["model"] = f["model"]


def read_orch_log(paths: list[Path]) -> dict[str, dict[str, int]]:
    """Counts of ORCH_EVENTS per ticket id from saved copies of orch's console output."""
    out: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for path in paths:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            m = ORCH_LINE.match(line.rstrip())
            if not m:
                continue
            for col, prefix in ORCH_EVENTS:
                if m.group(2).startswith(prefix):
                    out[m.group(1)][col] += 1
    return out


def read_issues(repo: Path) -> dict[str, dict]:
    out = subprocess.run(
        ["bd", "list", "--all", "--json", "--limit", "0"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    raw = json.loads(out or "[]")
    return {i["id"]: i for i in (raw.get("issues", []) if isinstance(raw, dict) else raw)}


# ------------------------------------------------------------------ aggregation


def kind_of(i: dict) -> str:
    roles = [lb[5:] for lb in i.get("labels") or [] if lb.startswith("role:")]
    role = roles[0] if roles else ""
    for word, kind in (("review", "review"), ("plan", "plan"), ("archive", "archive")):
        if word in role:
            return kind
    if role.endswith("arch"):
        return "arch"
    if i.get("issue_type") == "epic":
        return "epic"
    return "impl" if role else "other"


def epic_of(tid: str) -> str:
    return tid.split(".")[0] if "." in tid else tid


def tickets_of(runs: list[dict], issues: dict[str, dict]) -> list[dict]:
    reviewed = {}
    for i in issues.values():
        m = REVIEW_OF.search(i.get("description") or "")
        if m and kind_of(i) == "review":
            reviewed[i["id"]] = m.group(1)
    by_ticket = defaultdict(list)
    for r in runs:
        i = issues.get(r["ticket"])
        r["kind"] = kind_of(i) if i else "?"
        r["owner"] = reviewed.get(r["ticket"], r["ticket"])  # reviews count for the reviewed one
        r["epic"] = epic_of(r["owner"])
        r["day"] = day(r["start"])
        by_ticket[r["owner"]].append(r)
    tickets = []
    for tid, rs in by_ticket.items():
        i = issues.get(tid, {})
        own = [r for r in rs if r["ticket"] == tid and not r["rerun"]]
        revs = [r for r in rs if r["ticket"] != tid and not r["rerun"]]
        tickets.append(
            dict(
                ticket=tid,
                epic=epic_of(tid),
                kind=kind_of(i) if i else "?",
                title=(i.get("title") or "")[:70],
                status=i.get("status", "?"),
                first_run=day(min(r["start"] for r in rs)),
                runs=len(own),
                review_runs=len(revs),
                continuations=sum(r["rerun"] for r in rs),
                retries=max(len(own) - 1, 0),
                tools=" ".join(sorted({r["tool"] for r in own})),
                agent_min=round(sum(r["minutes"] for r in rs), 1),
                review_min=round(sum(r["minutes"] for r in rs if r["ticket"] != tid), 1),
                test_min=round(sum(r["test_s"] for r in rs) / 60, 1),
                cost_usd=round(sum(r["cost_usd"] for r in rs), 2),
                output_tok=sum(r["output"] for r in rs),
                input_tok=sum(r["input"] + r["cache_read"] + r["cache_write"] for r in rs),
                has_tokens=all(r["transcript"] for r in rs),
            )
        )
    return sorted(tickets, key=lambda t: t["first_run"])


def summary(tickets: list[dict], runs: list[dict]) -> dict:
    work = [t for t in tickets if t["kind"] in ("impl", "arch")]
    with_tok = [r for r in runs if r["transcript"]]
    minutes = [t["agent_min"] for t in work]
    costed = [r for r in runs if r["cost_usd"]]
    tested = sum(r["test_s"] for r in with_tok) / max(1, sum(r["minutes"] * 60 for r in with_tok))
    first_time = sum(1 for t in work if t["runs"] == 1 and t["review_runs"] <= 1)
    return dict(
        work_tickets=len(work),
        runs=len(runs),
        continuations=sum(r["rerun"] for r in runs),
        retries=sum(t["retries"] for t in work),
        first_time_right=f"{first_time}/{len(work)}",
        runs_per_ticket=round(sum(t["runs"] for t in work) / len(work), 2) if work else "",
        reviews_per_ticket=round(sum(t["review_runs"] for t in work) / len(work), 2)
        if work
        else "",
        agent_h=round(sum(r["minutes"] for r in runs) / 60, 1),
        median_min_per_ticket=round(statistics.median(minutes), 1) if minutes else "",
        test_share=f"{100 * tested:.0f}%" if with_tok else "",
        no_reply=sum(1 for r in runs if r["model"] == NO_REPLY),
        cost_usd=round(sum(r["cost_usd"] for r in costed), 2) if costed else "",
        output_mtok=round(sum(r["output"] for r in runs) / 1e6, 2),
        token_coverage=f"{len(with_tok)}/{len(runs)}",
    )


def busy_hours(runs: list[dict]) -> float:
    """Hours in which at least one of the runs was active (overlaps counted once)."""
    total, cur_b, cur_e = 0.0, None, None
    for b, e in sorted((r["start"], r["end"]) for r in runs):
        if cur_e is None or b > cur_e:
            total += (cur_e - cur_b) if cur_e is not None else 0.0
            cur_b, cur_e = b, e
        else:
            cur_e = max(cur_e, e)
    total += (cur_e - cur_b) if cur_e is not None else 0.0
    return total / 3600


def epics_of(
    tickets: list[dict],
    runs: list[dict],
    issues: dict[str, dict],
    events: dict[str, dict[str, int]] | None = None,
) -> list[dict]:
    reviewed = {r["ticket"]: r["owner"] for r in runs}
    per_epic: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for tid, counts in (events or {}).items():
        for col, n in counts.items():
            per_epic[epic_of(reviewed.get(tid, tid))][col] += n
    rows = []
    for e in sorted(
        {r["epic"] for r in runs}, key=lambda e: min(r["start"] for r in runs if r["epic"] == e)
    ):
        rr = [r for r in runs if r["epic"] == e]
        tt = [t for t in tickets if t["epic"] == e]
        span = (max(r["end"] for r in rr) - min(r["start"] for r in rr)) / 3600
        title = (issues.get(e, {}).get("title") or tt[0]["title"])[:55]
        row = dict(
            epic=e,
            title=title,
            start=day(min(r["start"] for r in rr)),
            wall_h=round(span, 1),
            between_runs_h=round(span - busy_hours(rr), 1),
        ) | summary(tt, rr)
        if events is not None:
            row |= {col: per_epic[e].get(col, 0) for col, _ in ORCH_EVENTS}
        rows.append(row)
    return rows


def days_of(tickets: list[dict], runs: list[dict]) -> list[dict]:
    return [
        dict(day=d)
        | summary([t for t in tickets if t["first_run"] == d], [r for r in runs if r["day"] == d])
        for d in sorted({r["day"] for r in runs})
    ]


def models_of(runs: list[dict]) -> list[dict]:
    acc: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for r in runs:
        if not r["transcript"]:
            continue
        m = acc[f"{r['tool']} ({r['model'] or '?'})"]
        m["runs"] += 1
        m["minutes"] += r["minutes"]
        m["cost"] += r["cost_usd"]
        m["output"] += r["output"]
        m["input"] += r["input"] + r["cache_read"] + r["cache_write"]
        m["cache_read"] += r["cache_read"]
        m["test_s"] += r["test_s"]
    return [
        dict(
            tool_model=k,
            runs=int(v["runs"]),
            avg_min=round(v["minutes"] / v["runs"], 1),
            cost_per_run=round(v["cost"] / v["runs"], 2) if v["cost"] else "",
            output_ktok_per_run=round(v["output"] / v["runs"] / 1e3, 1),
            input_mtok_per_run=round(v["input"] / v["runs"] / 1e6, 2),
            cache_hit=f"{100 * v['cache_read'] / max(1, v['input']):.0f}%",
            test_min_per_run=round(v["test_s"] / v["runs"] / 60, 1),
        )
        for k, v in sorted(acc.items())
    ]


def kinds_of(runs: list[dict]) -> list[dict]:
    rows = []
    for k in ("impl", "review", "plan", "arch", "archive"):
        rr = [r for r in runs if r["kind"] == k and r["transcript"]]
        if rr:
            rows.append(
                dict(
                    kind=k,
                    runs=len(rr),
                    avg_min=round(statistics.mean(r["minutes"] for r in rr), 1),
                    test_min_per_run=round(statistics.mean(r["test_s"] for r in rr) / 60, 1),
                    cost_per_run=round(statistics.mean(r["cost_usd"] for r in costed), 2)
                    if (costed := [r for r in rr if r["cost_usd"]])
                    else "",
                )
            )
    return rows


# ------------------------------------------------------------------ output


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def md_table(rows: list[dict], cols: list[str] | None = None) -> str:
    if not rows:
        return ""
    cols = cols or list(rows[0])
    cell = lambda v: str(v).replace("|", "\\|")  # noqa: E731
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(cell(r[c]) for c in cols) + " |" for r in rows]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", type=Path, default=Path.cwd(), help="repo with the Beads database")
    ap.add_argument("--data-dir", type=Path, help="orch data dir (default: <repo>/.orchestra)")
    ap.add_argument("--out", type=Path, help="write runs/tickets/epics/days/models CSV files here")
    ap.add_argument("--markdown", action="store_true", help="print the tables as Markdown")
    ap.add_argument(
        "--import-runs",
        type=Path,
        action="append",
        default=[],
        help="runs.csv from another host; fills runs whose transcript is only there",
    )
    ap.add_argument(
        "--orch-log",
        type=Path,
        action="append",
        default=[],
        help="saved copy of orch's console output; adds merge, gate and send-back counts",
    )
    ap.add_argument("--min-tickets", type=int, default=2, help="epics listed in Markdown")
    a = ap.parse_args()

    data = a.data_dir or a.repo / ".orchestra"
    runs = read_runs(data / "logs")
    gates = add_journal(runs, data / "runs.jsonl")
    add_claude(runs, Path.home() / ".claude" / "projects")
    add_codex(runs, Path.home() / ".codex" / "sessions")
    for path in a.import_runs:
        import_runs(runs, path)
    add_gates(runs, gates)
    link_reruns(runs)
    issues = read_issues(a.repo)
    tickets = tickets_of(runs, issues)
    events = read_orch_log(a.orch_log) if a.orch_log else None
    epics, days = epics_of(tickets, runs, issues, events), days_of(tickets, runs)
    models, kinds = models_of(runs), kinds_of(runs)

    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        rounded = [
            {
                k: round(v, 2) if isinstance(v, float) else v
                for k, v in r.items()
                if not k.startswith("_")
            }
            for r in runs
        ]
        for name, rows in (
            ("runs", rounded),
            ("tickets", tickets),
            ("epics", epics),
            ("days", days),
            ("models", models),
            ("kinds", kinds),
        ):
            write_csv(a.out / f"{name}.csv", rows)
    if a.markdown:
        big = [e for e in epics if e["work_tickets"] >= a.min_tickets]
        worst = sorted(tickets, key=lambda t: (-t["runs"], -t["review_runs"]))[:10]
        print("### By epic\n\n" + md_table(big) + "\n")
        print("### By day of first run\n\n" + md_table(days) + "\n")
        print("### By tool and model\n\n" + md_table(models) + "\n")
        print("### By run kind\n\n" + md_table(kinds) + "\n")
        cols = ["ticket", "runs", "review_runs", "continuations", "agent_min", "tools", "title"]
        print("### Most runs per ticket\n\n" + md_table(worst, cols))
    else:
        print(
            json.dumps(
                dict(
                    runs=len(runs),
                    tickets=len(tickets),
                    epics=len(epics),
                    runs_with_tokens=sum(1 for r in runs if r["transcript"]),
                )
            )
        )


if __name__ == "__main__":
    main()
