from __future__ import annotations

import subprocess

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import approval
from beads_orch.core import approval as core_approval
from beads_orch.platform import config
from beads_orch.platform.config import Config
from beads_orch.store.tickets import tickets as ticket_repo

TOML = """
[workspace]
system_repo = "s"
prompts_dir = "p"
[repos.s]
path = "s"
level = "system"
base_branch = "main"
[repos.r]
path = "r"
base_branch = "develop"
{extra}
[roles]
"""


def _cfg(tmp_path, monkeypatch, extra):
    (tmp_path / "orch.toml").write_text(TOML.format(extra=extra))
    (tmp_path / "p").mkdir(exist_ok=True)
    c = Config().load(tmp_path / "orch.toml")
    for mod in (config, approval):
        monkeypatch.setattr(mod, "C", c)


@pytest.fixture
def policy_cfg(tmp_path, monkeypatch):
    _cfg(
        tmp_path,
        monkeypatch,
        'require_approval = "policy"\n[repos.r.approval]\n'
        'labels = ["security-sensitive", "needs-security"]',
    )


def _state():
    return {"tickets": {}, "index": {}}


def _stored(s):
    return s["tickets"][config.key("r", "t1")]


@pytest.mark.parametrize(
    "entry",
    [
        None,
        "x",
        {},
        {"policy_labels_seen": "a"},
        {"policy_labels_seen": ["a", 1]},
        {"policy_labels_seen": {"a": True}},
    ],
)
def test_seen_invalid_reads_empty(entry):
    assert core_approval._seen(entry) == frozenset()


def test_seen_valid():
    assert core_approval._seen({"policy_labels_seen": ["a", "b"]}) == {"a", "b"}


@pytest.mark.parametrize("value", ["false", "true"])
def test_note_seen_other_modes_touch_nothing(tmp_path, monkeypatch, value):
    _cfg(tmp_path, monkeypatch, f"require_approval = {value}")
    s = {}
    assert approval.note_seen(s, "r", "t1", ["security-sensitive"]) is False
    assert s == {}


def test_note_seen_unconfigured_name(policy_cfg):
    s = _state()
    assert approval.note_seen(s, "r", "t1", ["x"]) is False
    assert s["tickets"] == {}


def test_note_seen_records_once(policy_cfg):
    s = _state()
    assert approval.note_seen(s, "r", "t1", ["security-sensitive", "x"]) is True
    assert _stored(s)["policy_labels_seen"] == ["security-sensitive"]
    assert approval.note_seen(s, "r", "t1", ["security-sensitive"]) is False


def test_note_seen_union_keeps_stored(policy_cfg):
    s = _state()
    approval.note_seen(s, "r", "t1", ["needs-security"])
    assert approval.note_seen(s, "r", "t1", ["security-sensitive"]) is True
    assert _stored(s)["policy_labels_seen"] == ["needs-security", "security-sensitive"]
    assert approval.note_seen(s, "r", "t1", ["security-sensitive"]) is False
    assert _stored(s)["policy_labels_seen"] == ["needs-security", "security-sensitive"]


@pytest.mark.parametrize("bad", ["security-sensitive", ["a", 1]])
def test_note_seen_replaces_invalid_value(policy_cfg, bad):
    s = _state()
    repo = ticket_repo(s)
    repo.put(repo.ticket("r", "t1").evolve(extra={"policy_labels_seen": bad}))
    assert approval.note_seen(s, "r", "t1", ["security-sensitive"]) is True
    assert _stored(s)["policy_labels_seen"] == ["security-sensitive"]


def test_note_seen_runs_no_subprocess(policy_cfg, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("process started")

    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(beads, "bd", boom)
    assert approval.note_seen(_state(), "r", "t1", ["security-sensitive"]) is True


def test_note_seen_keeps_a_held_entry(policy_cfg):
    s = _state()
    ticket_repo(s).ticket("r", "t1")
    st = _stored(s)
    assert approval.note_seen(s, "r", "t1", ["security-sensitive"]) is True
    st["attempts"] += 1
    st["history"].append("run")
    assert st is s["tickets"][config.key("r", "t1")]
    rec = ticket_repo(s).get("r", "t1")
    assert rec is not None and rec.attempts == 1 and list(rec.history) == ["run"]
