"""One `orch run --once` against the fake bd: pass cache and bd gc calls (REQ-567, REQ-563, REQ-565)."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

pytestmark = pytest.mark.component("tracker")

DB = "csaf-toolkit"


def run_once(ws, tmp_path, monkeypatch, extra_toml=""):
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    if extra_toml:
        path = ws.sys / "orch.toml"
        path.write_text(path.read_text(encoding="utf-8") + extra_toml, encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "run", "--once"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r.returncode == 0, r.stdout + r.stderr
    if not log.exists():
        return []
    return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x]


def test_req567_no_repeated_read_between_writes(workspace, tmp_path, monkeypatch):
    ws = workspace()
    calls = run_once(ws, tmp_path, monkeypatch)
    seen: dict[str, set[tuple[str, ...]]] = {}
    startup: dict[str, int] = {}
    reads = 0
    for c in calls:
        argv, beads_dir = tuple(c["argv"]), c["beads_dir"]
        if argv == ("list", "--limit", "0") and startup.get(beads_dir, 0) < 2:
            startup[beads_dir] = startup.get(beads_dir, 0) + 1  # the two scans before the pass
        elif argv[0] in ("show", "list", "ready"):
            reads += 1
            assert argv not in seen.setdefault(beads_dir, set()), argv
            seen[beads_dir].add(argv)
        elif "--help" not in argv:
            seen.pop(beads_dir, None)
    assert reads


def test_req563_not_configured(workspace, tmp_path, monkeypatch):
    ws = workspace()
    calls = run_once(ws, tmp_path, monkeypatch)
    assert calls and all(c["argv"][0] != "gc" for c in calls)


def test_req565_argv(workspace, tmp_path, monkeypatch):
    ws = workspace()
    calls = run_once(ws, tmp_path, monkeypatch, f"\n[repos.{DB}.bd_gc]\nevery_h = 24\n")
    assert [c["argv"] for c in calls if c["argv"][0] == "gc"] == [["gc", "--skip-decay", "--force"]]
