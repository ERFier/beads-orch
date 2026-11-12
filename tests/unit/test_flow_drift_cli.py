"""orch flow drift: grouping, filtering, exit codes, read-only guarantee (ADR-0139)."""

from __future__ import annotations

import json
import sys

import pytest

from beads_orch.app.cli import main
from beads_orch.platform import journal, util
from beads_orch.platform.config import Config

TOML = """
[workspace]
root = "."
system_repo = "a"
[tools.fake]
cmd = ["agent", "-p", "{prompt}"]
coauthor = "Fake <fake@example.invalid>"
[repos.a]
path = "a"
level = "system"
base_branch = "main"
[repos.b]
path = "b"
base_branch = "develop"
[roles.worker]
level = "repo"
kind = "work"
tool = "fake"
prompt = "worker.md"
review_role = ""
"""


@pytest.fixture
def ws(tmp_path, monkeypatch):
    (tmp_path / "orch.toml").write_text(TOML)
    c = Config().load(tmp_path / "orch.toml")
    for mod in list(sys.modules.values()):
        if getattr(mod, "__name__", "").startswith("beads_orch") and hasattr(mod, "C"):
            monkeypatch.setattr(mod, "C", c, raising=False)
    c.data.mkdir(parents=True, exist_ok=True)
    return c


def drift(repo="a", unit="a-1", to="merged", outcome="done", expected="review"):
    journal.append_flow_drift(
        repo=repo, unit=unit, kind="other-target", frm="implement", outcome=outcome, to=to,
        expected=expected,
    )  # fmt: skip


def run(capsys, ws, *args):
    try:
        rc = main.main(["--config", str(ws.path), "flow", "drift", *args])
    except SystemExit as e:
        rc = e.code
    out = capsys.readouterr()
    return rc or 0, out.out, out.err


def test_req652_no_drift(ws, capsys):
    rc, out, _ = run(capsys, ws)
    assert rc == 0 and out.strip() == "flow drift: no drift recorded"


def test_req652_grouped_report(ws, capsys):
    for i in range(3):
        drift(unit=f"a-{i}")
    drift(unit="a-9", to="closed")
    rc, out, _ = run(capsys, ws)
    rows = out.strip().splitlines()
    assert rc == 1 and len(rows) == 2
    assert rows[0].startswith("3x other-target ticket implement --done--> merged")
    assert "(flowdef: review)" in rows[0] and "a-2" in rows[0]
    assert rows[1].startswith("1x")


def test_req652_json(ws, capsys):
    drift()
    rc, out, _ = run(capsys, ws, "--format", "json")
    doc = json.loads(out)
    assert rc == 1 and doc["schema"] == "orch-flow-drift" and doc["v"] == 1
    assert isinstance(doc["drifts"], list) and doc["drifts"][0]["count"] == 1
    assert doc["drifts"][0]["last_unit"] == "a-1"


def test_req652_other_repo_filtered(ws, capsys):
    drift(repo="a", to="merged")
    drift(repo="b", to="closed")
    rc, out, _ = run(capsys, ws, "--repo", "a")
    assert rc == 1 and "merged" in out and "closed" not in out


def test_req652_unknown_repo(ws, capsys):
    rc, out, err = run(capsys, ws, "--repo", "nope")
    assert rc == 2 and out == "" and err.strip() == "flow drift: unknown repo 'nope'"


def test_journal_off(ws, capsys):
    ws.path.write_text("[general]\njournal = false\n" + TOML)
    rc, out, _ = run(capsys, ws)
    assert rc == 0 and "journal is off" in out


def test_unit_key_is_escaped(ws, capsys):
    drift(unit="a-1\x1b[31mred")
    rc, out, _ = run(capsys, ws)
    assert rc == 1 and "\x1b" not in out


def test_held_lock_does_not_block(ws, capsys, monkeypatch):
    drift()
    (ws.data / "orch.lock").write_text("12345")

    def boom(*args, **kwargs):
        raise AssertionError("flow drift must start no process")

    monkeypatch.setattr(util, "sh", boom)
    rc, out, _ = run(capsys, ws)
    assert rc == 1 and "a-1" in out


@pytest.mark.parametrize("kind", ["no-rule", "no-edge", "out-of-step"])
def test_req652_reads_refusals_and_older_shadow_lines(ws, capsys, kind):
    journal.append_flow_drift(
        repo="a", unit="ticket:a:a-1", kind=kind, frm="review", outcome="gate-red", to="review",
        expected=None,
    )  # fmt: skip
    rc, out, _ = run(capsys, ws)
    assert rc == 1 and out.startswith(f"1x {kind} ticket review --gate-red--> review")
    assert "(flowdef: none)" in out


@pytest.mark.parametrize(
    ("unit", "kind"),
    [
        ("change:a:openspec/changes/x", "change"),
        ("bug-batch:a:b-1", "bug-batch"),
        ("mini-change:a:t-1", "mini-change"),
        ("archive:a:openspec/changes/x", "archive"),
        ("review:a:r-1", "review"),
        ("a-1", "ticket"),
    ],
)
def test_req652_change_level_unit_kind(ws, capsys, unit, kind):
    journal.append_flow_drift(
        repo="a", unit=unit, kind="no-rule", frm="plan", outcome="archived", to="plan",
        expected=None,
    )  # fmt: skip
    rc, out, _ = run(capsys, ws, "--format", "json")
    assert rc == 1 and json.loads(out)["drifts"][0]["unit_kind"] == kind
