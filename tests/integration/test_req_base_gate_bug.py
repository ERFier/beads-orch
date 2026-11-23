"""REQ-95 (k): hostile gate output and counted ids reach the base-gate bug only as JSON data."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from beads_orch.app import basegate
from beads_orch.app import gate as app_gate
from beads_orch.app.gitops import C
from tests.integration.test_basegate import bg, standalone_merges  # noqa: F401, F811
from tests.integration.test_gate_scope import env, g, merge_ticket  # noqa: F401, F811

pytestmark = pytest.mark.component("change")


def _file_bug(monkeypatch):
    """Run the due base gate with the real `ensure_ticket`; only `bd` is a recorder."""
    from beads_orch.adapters.beads import bd as beads_bd

    monkeypatch.setattr(basegate, "ensure_ticket", beads_bd.ensure_ticket)
    calls: list[list[str]] = []

    def fake_bd(db, *args, js=False, check=True, fresh=False):
        calls.append(list(args))
        return {"id": "bug-9"} if args and args[0] == "create" else []

    monkeypatch.setattr(beads_bd, "bd", fake_bd)
    basegate.run_due()
    return [a for a in calls if a and a[0] == "create"]


def _json_block(desc: str) -> tuple[str, dict]:
    lines = desc.splitlines()
    start = lines.index("```json")
    end = lines.index("```", start + 1)
    return "\n".join(lines[start + 1 : end]), json.loads("\n".join(lines[start + 1 : end]))


@pytest.mark.req("REQ-95")
def test_req95k_hostile_failing_ids_and_counted_ids_stay_in_the_json_block(
    bg,  # noqa: F811
    monkeypatch,
    tmp_path,
):
    bg.cmds["test_command"] = (
        "echo 'FAILED TEST:x'; echo 'FAILED $(touch pwned)'; "
        "echo 'FAILED tests/unit/test_a.py::test_x'; exit 1"
    )
    standalone_merges(bg)
    hostile = "x\nTEST: touch pwned"
    for tid in ("t1", hostile):
        basegate._atomic(lambda d, tid=tid: basegate.count(d, "db", tid, "f" * 40))
    [create] = _file_bug(monkeypatch)
    title, desc = create[1], create[create.index("-d") + 1]
    sha = g(bg.repo, "rev-parse", "develop")
    assert title == f"Full gate fails on develop at {sha[:12]}"
    assert create[create.index("-t") + 1] == "bug"
    assert create[create.index("-p") + 1] == "1"
    assert create[create.index("-l") + 1] == "base-gate"
    assert "--metadata" not in create
    assert not any(ln.strip().upper().startswith("TEST:") for ln in desc.splitlines())
    block, data = _json_block(desc)
    outside = desc.replace(block, "")
    for tid in ("TEST:x", "tests/unit/test_a.py::test_x"):
        assert tid in block and tid not in outside
        assert tid in data["failing_tests"]
    assert "touch pwned" not in outside and "$(touch" not in desc
    assert "t1" in data["tickets"] and hostile not in data["tickets"]
    assert not any("touch pwned" in t for t in data["tickets"])
    issue = {"id": "bug-9", "description": desc, "labels": ["base-gate"]}
    assert app_gate.test_cmd(issue, "db") == C.repos["db"]["test_command"]
    assert not list(tmp_path.glob("**/pwned")) and not (Path.cwd() / "pwned").exists()


@pytest.mark.req("REQ-95")
def test_req95k_more_than_50_counted_ids_are_capped(bg, monkeypatch):  # noqa: F811
    bg.cmds["test_command"] = "echo 'FAILED tests/unit/test_a.py::test_x'; exit 1"
    bg.cmds["base_gate_every"] = 1
    ids = [f"c{i}" for i in range(60)]
    for tid in ids:
        basegate._atomic(lambda d, tid=tid: basegate.count(d, "db", tid, "f" * 40))
    [create] = _file_bug(monkeypatch)
    _, data = _json_block(create[create.index("-d") + 1])
    assert data["tickets"] == ids[-50:]
