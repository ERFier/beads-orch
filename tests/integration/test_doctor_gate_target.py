"""The `gate-target` doctor check through `doctor.run` with a loaded workspace (ADR-0028)."""

from __future__ import annotations

import subprocess
import sys

import pytest

from beads_orch.app import doctor, preflight
from beads_orch.app.doctor import make_context
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("gate")

WARN = "gate_target_s is set but [general] journal = false; the gate target has no data"


def _ctx(workspace, target=None, window=None, journal=None):
    ws = workspace()
    path = ws.sys / "orch.toml"
    text = path.read_text()
    if journal is not None:
        text = text.replace("[general]\n", f"[general]\njournal = {str(journal).lower()}\n", 1)
    extra = ""
    if target is not None:
        extra += f"gate_target_s = {target}\n"
    if window is not None:
        extra += f"gate_target_window = {window}\n"
    text = text.replace("[repos.csaf-toolkit]\n", "[repos.csaf-toolkit]\n" + extra, 1)
    path.write_text(text)
    C.load(path)
    return ws, make_context(C)


def _lines(ctx):
    return doctor.run(ctx, only=["gate-target"])


def _files(ws):
    return {p.relative_to(ws.sys.parent) for p in ws.sys.parent.rglob("*")}


@pytest.mark.req("REQ-176")
def test_req176_d_warns_when_journal_is_off(workspace):
    _, ctx = _ctx(workspace, target=300, journal=False)
    by = {x.label: x for x in _lines(ctx)}
    x = by["gate-target:csaf-toolkit"]
    assert (x.status, x.message) == ("warn", WARN)
    assert x.hint == (
        "set [general] journal = true or remove gate_target_s from [repos.csaf-toolkit]"
    )
    assert by["gate-target:csaf-pipeline"].message == "no gate target"
    assert all(x.status != "fail" for x in by.values())


def test_ok_with_window(workspace):
    _, ctx = _ctx(workspace, target=300, window=5, journal=True)
    (x,) = [x for x in _lines(ctx) if x.label == "gate-target:csaf-toolkit"]
    assert (x.status, x.message) == ("ok", "gate target 300 s over 5 gates")


def test_ok_with_default_window(workspace):
    _, ctx = _ctx(workspace, target=300, journal=True)
    (x,) = [x for x in _lines(ctx) if x.label == "gate-target:csaf-toolkit"]
    assert (x.status, x.message) == ("ok", "gate target 300 s over 10 gates")


def test_no_target_is_ok_and_writes_nothing(workspace):
    ws, ctx = _ctx(workspace)
    before = _files(ws)
    lines = _lines(ctx)
    assert lines and all((x.status, x.message) == ("ok", "no gate target") for x in lines)
    assert _files(ws) == before


def test_once_per_repo_in_order_without_gate_flag(workspace):
    _, ctx = _ctx(workspace)
    lines = doctor.run(ctx, only=["gate-target"], deep=False)
    assert [x.label for x in lines] == [f"gate-target:{d}" for d in ctx.repos]


@pytest.mark.req("REQ-176")
def test_req176_d_cli_exit_0_writes_nothing_and_preflight_ignores_it(workspace, monkeypatch):
    ws, ctx = _ctx(workspace, target=300, journal=False)
    before = _files(ws)
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "doctor", "--only", "gate-target"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "warn" in r.stdout and "gate_target_s" in r.stdout
    assert _files(ws) == before
    assert all(x.status in ("ok", "warn") for x in _lines(ctx))
    seen = []
    real = doctor.run
    monkeypatch.setattr(
        doctor,
        "run",
        lambda c, only=None, **kw: (seen.append(tuple(only or ())), real(c, only, **kw))[1],
    )
    preflight.check(C)
    preflight.shell_check(C)
    assert seen and all("gate-target" not in o for o in seen)
