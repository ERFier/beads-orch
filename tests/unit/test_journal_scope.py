"""Unit tests for the gate line `scope` and `tests` fields (ADR-0028 Decision 5)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from beads_orch.app import gitops
from beads_orch.platform import journal
from beads_orch.platform.config import C

T0 = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def jd(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    return tmp_path


def _gate(**over):
    kw = dict(
        ticket="t-1", repo="r", stage="merge", rerun_of=None, command="pytest", start=T0,
        end=T0, duration_s=1.0, outcome="passed", flaky=False, scope="integration",
    )  # fmt: skip
    kw.update(over)
    assert journal.append_gate(**kw) is True
    return journal.read()[-1]


def test_scope_written_without_tests(jd):
    line = _gate()
    assert line["scope"] == "integration" and "tests" not in line


def test_tests_dict_written(jd):
    assert _gate(tests={"count": 1})["tests"] == {"count": 1}


@pytest.mark.parametrize("bad", ["x", ["a"], 3])
def test_tests_non_dict_dropped(jd, bad):
    assert "tests" not in _gate(tests=bad)


def test_scope_is_cut(jd):
    assert len(_gate(scope="s" * 300)["scope"]) == 200


def test_scopes_reexported():
    assert gitops.SCOPES is journal.SCOPES == (
        "attempt", "integration", "standalone", "full",
    )  # fmt: skip


@pytest.mark.parametrize(
    ("line", "want"),
    [
        ({"scope": "integration"}, "integration"),
        ({"scope": "admin", "stage": "merge"}, "full"),
        ({"scope": 3, "stage": "attempt"}, "attempt"),
        ({"stage": "release"}, "full"),
        ({"stage": "merge"}, "full"),
        ({"stage": "base"}, "full"),
        ({"stage": "base", "scope": "standalone"}, "standalone"),
        ({"stage": "rerun", "rerun_of": "attempt"}, "attempt"),
        ({"stage": "rerun", "rerun_of": "merge"}, "full"),
        ({"stage": "rerun"}, "full"),
        ({"stage": "x"}, None),
        ({}, None),
    ],
)
def test_gate_scope(line, want):
    assert journal.gate_scope(line) == want


@pytest.mark.req("REQ-173")
@pytest.mark.parametrize(
    ("line", "want"),
    [
        ({"scope": "admin", "stage": "merge"}, "full"),
        ({"scope": "admin", "stage": "attempt"}, "attempt"),
        ({"scope": "admin"}, None),
        ({"scope": 3, "stage": "release"}, "full"),
        ({"scope": 3}, None),
        ({"stage": "attempt"}, "attempt"),
        ({"stage": "merge"}, "full"),
        ({}, None),
    ],
)
def test_req173_a_gate_scope_accepts_only_known_scopes(line, want):
    assert journal.gate_scope(line) == want
