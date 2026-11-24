"""The admission key of a rule-chosen gate covers its attempt check (beads-orch-sm5bo.5).

History recorded under a rule key with attempt check A is not used for the same rule command
under check B: the admission stage differs and the pool need is the full gate's (a slot).
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.adapters import gatebackends
from beads_orch.app import gitops, pool
from beads_orch.core.admission import rule_work
from beads_orch.platform import estimates, journal, util

RULES = ("docs",)
SELECTOR = "mkdocs build"
FULL = {"peak_rss_mb": 3000, "cpu_s": 40, "duration_s": 8}


def _line(**kw):
    return {"v": 1, "type": "gate", "repo": "app", "stage": "attempt", "duration_s": 8, **kw}


@pytest.fixture
def seen(tmp_path, monkeypatch):
    """Admission stages handed to `_admit_gate` and the pool need each one gets."""
    path = tmp_path / "runs.jsonl"
    # tiny history of check A under its rule key, plus one full attempt gate
    key_a = rule_work("attempt", RULES, f"ruff check . && {SELECTOR}")
    lines = [
        _line(**FULL),
        _line(rules=list(RULES), admission=key_a, peak_rss_mb=100, cpu_s=2),
    ]
    path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    monkeypatch.setattr(journal, "path", lambda: path)
    monkeypatch.setattr(pool, "_estimates", estimates.Estimates(path))
    monkeypatch.setattr(pool, "_admission", object())
    monkeypatch.setattr(gitops.C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(gitops.C, "repos", {"app": {}}, raising=False)
    monkeypatch.setattr(gitops.C, "general", {"timeout_s": 60}, raising=False)
    monkeypatch.setattr(gate_adapter, "stage_backends", lambda db, stage: ["shell"])
    monkeypatch.setattr(
        util, "sh", lambda cmd, **kw: SimpleNamespace(returncode=0, stdout="", stderr="")
    )
    got: list[tuple[str, object]] = []

    def admit(stage, db, ticket):
        got.append((stage, pool.pool_need(stage, db, "", gate=True, ticket=ticket)))
        from contextlib import nullcontext

        return nullcontext()

    monkeypatch.setattr(gatebackends, "_admit_gate", admit)
    return got, key_a


def _backend_path(tmp_path, check):
    request = gatebackends.Request(
        repo="app", worktree=str(tmp_path), tree="", commit="", stage="attempt",
        selector=SELECTOR, check=check, setup="", changed=None, report_dir="", env={},
        timeout_s=60.0, resources={}, run_dir=str(tmp_path), options={}, rules=RULES,
    )  # fmt: skip
    gatebackends._run_once(
        "app", "shell", gatebackends.ShellBackend({}), request, None,
        ticket="app-1", rerun=False, more=False, shown=SELECTOR,
    )  # fmt: skip


def _shell_path(tmp_path, check):
    cmd = f"{check} && {SELECTOR}" if check else SELECTOR
    gate_adapter.execute(
        "app", cmd, tmp_path, None, check=check, command=SELECTOR, stage="attempt",
        ticket="app-1", rerun=False, rules=RULES,
    )  # fmt: skip


@pytest.mark.parametrize("path", [_backend_path, _shell_path], ids=["backend", "shell"])
def test_admission_key_changes_with_the_attempt_check(tmp_path, seen, path):
    got, key_a = seen
    path(tmp_path, "ruff check .")  # the recorded history's check: its own, small estimate
    path(tmp_path, "ruff check . --select E")  # same rule command, another attempt check
    (stage_a, need_a), (stage_b, need_b) = got[0], got[-1]
    assert stage_a == key_a and need_a.light is True and need_a.cores < 1.0
    assert stage_b != key_a and stage_b.startswith("attempt:rule:")
    full = pool.pool_need("attempt", "app", "", gate=True)
    assert need_b.light is False
    assert need_b.cores == full.cores and need_b.mem_mb == full.mem_mb
