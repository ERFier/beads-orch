"""Cross-family review tool choice (ADR-0027 Decision 5): choose_tool, pick_tool, _select_tool,
review_avoid_family."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from beads_orch import kinds
from beads_orch.config import C
from beads_orch.kinds import choose_tool, pick_tool, review_avoid_family

TOOLS = {
    "claude-sonnet": {"cmd": ["x"], "provider": "anthropic", "family": "claude"},
    "claude-opus": {"cmd": ["x"], "provider": "anthropic", "family": "claude"},
    "codex": {"cmd": ["x"], "provider": "openai", "family": "gpt"},
    "qwen": {"cmd": ["x"], "provider": "qwen"},
}
DB = "r"
ROLE = {"tools": ["claude-opus", "codex"], "cross_family": True}


@pytest.fixture(autouse=True)
def _tools(monkeypatch):
    monkeypatch.setattr(C, "tools", TOOLS, raising=False)
    monkeypatch.setattr(kinds, "provider_of", lambda name: TOOLS[name]["provider"])
    monkeypatch.setattr(kinds, "set_status", lambda *a, **k: None)


def _state(tool, tid="impl", paused=()):
    entry = {
        "until": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        "cls": "quota",
        "step": 0,
        "expired": False,
    }
    s = {"paused": {p: dict(entry) for p in paused}}
    if tool is not None:
        s["tickets"] = {kinds.key(DB, tid): {"session": {"tool": tool}}}
    return s


@pytest.mark.parametrize(
    ("impl", "expected"),
    [("claude-sonnet", "codex"), ("codex", "claude-opus")],
)
def test_review_prefers_other_family(impl, expected):
    s = _state(impl)
    fam = review_avoid_family(s, DB, ROLE, "impl")
    assert pick_tool(s, DB, "rev", ROLE, avoid_family=fam) == expected


def test_generic_tool_family_is_its_provider():
    rc = {"tools": ["qwen", "claude-opus"], "cross_family": True}
    s = _state("qwen")
    assert review_avoid_family(s, DB, rc, "impl") == "qwen"
    assert pick_tool(s, DB, "rev", rc, avoid_family="qwen") == "claude-opus"


def test_paused_other_family_falls_back_and_logs(capsys):
    s = _state("claude-sonnet", paused=("openai",))
    fam = review_avoid_family(s, DB, ROLE, "impl")
    assert kinds._select_tool(s, DB, "rev", "reviewer", ROLE, avoid_family=fam) == "claude-opus"
    assert "rev: no reviewer tool outside family claude available, using claude-opus" in (
        capsys.readouterr().out
    )


def test_no_log_when_other_family_chosen(capsys):
    s = _state("claude-sonnet")
    assert kinds._select_tool(s, DB, "rev", "reviewer", ROLE, avoid_family="claude") == "codex"
    assert "outside family" not in capsys.readouterr().out


def test_nothing_available_sets_open(capsys):
    s = _state("codex", paused=("openai", "anthropic"))
    assert kinds._select_tool(s, DB, "rev", "reviewer", ROLE, avoid_family="gpt") is None
    assert "rev: no available tool for role reviewer" in capsys.readouterr().out


@pytest.mark.parametrize("bad", [None, 7, "gone"])
def test_missing_implementer_tool_means_no_avoidance(bad):
    s = _state(bad)
    if bad is None:
        s = {}
    else:
        s["tickets"][kinds.key(DB, "impl")]["session"]["tool"] = bad
    before = repr(s)
    assert review_avoid_family(s, DB, ROLE, "impl") is None
    assert pick_tool(s, DB, "rev", ROLE) == "claude-opus"
    assert repr(s) == before


def test_own_last_tool_kept_whatever_family():
    s = _state("claude-sonnet")
    s["tickets"][kinds.key(DB, "rev")] = {"session": {"tool": "claude-opus"}}
    assert pick_tool(s, DB, "rev", ROLE, avoid_family="claude") == "claude-opus"


def test_own_last_tool_paused_switches_family():
    s = _state("codex", paused=("anthropic",))
    s["tickets"][kinds.key(DB, "rev")] = {"session": {"tool": "claude-opus"}}
    assert pick_tool(s, DB, "rev", ROLE, avoid_family="claude") == "codex"


def test_role_without_cross_family_is_plain_choose_tool():
    rc = {"tools": ["claude-opus", "codex"]}
    s = _state("claude-sonnet")
    assert review_avoid_family(s, DB, rc, "impl") is None
    assert review_avoid_family(s, DB, {**rc, "cross_family": "yes"}, "impl") is None
    paused = frozenset({"openai"})
    assert choose_tool(rc["tools"], paused, "codex") == choose_tool(
        rc["tools"], paused, "codex", avoid_family=None
    )
    assert pick_tool(s, DB, "rev", rc) == "claude-opus"


def test_unlisted_tool_skipped_when_avoiding():
    assert choose_tool(["ghost", "codex"], frozenset(), avoid_family="gpt") == "ghost"
    assert choose_tool(["ghost", "claude-opus"], frozenset(), avoid_family="gpt") == "claude-opus"
