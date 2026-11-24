"""A base rewritten under the counted merges (ADR-0175 Decision 3, REQ-749, REQ-750).

`git reset --hard` of develop leaves counted merges that no tip contains; the next base gate
drops them with the count. The base gate itself moves no ref (REQ-169 (g)).
"""

from __future__ import annotations

import pytest

from beads_orch.app import basegate
from beads_orch.store.state import load_state
from tests.integration.test_basegate import bg, count, refs, standalone_merges
from tests.integration.test_gate_scope import env, g, ran

pytestmark = pytest.mark.component("change")

__all__ = ["bg", "env"]  # the fixtures, imported by name


def rewrite_develop(e, to: str) -> list[str]:
    """Reset develop to `to` as a human would; return the other refs afterwards."""
    g(e.repo, "checkout", "-q", "develop")
    g(e.repo, "reset", "--hard", "-q", to)
    g(e.repo, "checkout", "-q", "human")
    return others(e)


def others(e) -> list[str]:
    return [x for x in refs(e).splitlines() if not x.split()[0] == "refs/heads/develop"]


def rewritten(e) -> list[str]:
    before = g(e.repo, "rev-parse", "develop")
    standalone_merges(e)
    assert count(e) == 2
    return rewrite_develop(e, before)


@pytest.mark.req("REQ-749")
@pytest.mark.req("REQ-169")
def test_req749_a_rewritten_base_runs_the_base_gate_once(bg):
    rest = rewritten(bg)
    basegate.run_due()
    basegate.run_due()
    assert ran(bg).count("full") == 1
    assert count(bg) == 0 and bg.bugs == []
    assert [x for x in bg.logs if "dropped" in x] == [
        "base:db: dropped 2 counted merges no longer on develop"
    ]
    assert others(bg) == rest


@pytest.mark.req("REQ-749")
@pytest.mark.req("REQ-169")
def test_req749_a_failed_base_gate_also_drops_unreachable_merges(bg):
    bg.cmds["test_command"] = "echo 'FAILED tests/unit/test_a.py::test_x - boom'; exit 1"
    rest = rewritten(bg)
    basegate.run_due()
    assert len(bg.bugs) == 1 and count(bg) == 0
    basegate.run_due()
    assert len(bg.bugs) == 1 and ran(bg).count("standalone") == 2
    assert others(bg) == rest


@pytest.mark.req("REQ-749")
@pytest.mark.req("REQ-169")
def test_req749_an_env_failure_still_drops_unreachable_merges(bg):
    rest = rewritten(bg)
    bg.cmds["gate_setup"] = "false"
    basegate.run_due()
    assert bg.bugs == [] and count(bg) == 0
    assert any("(env)" in x for x in bg.logs) and any("dropped 2" in x for x in bg.logs)
    assert others(bg) == rest


@pytest.mark.req("REQ-749")
def test_req749_a_malformed_section_is_cleared_by_one_base_gate(bg):
    def damage(doc):
        doc["base_gate"] = {"db": {"count": 3, "since": ["a", "b", "c"], "commits": ["x" * 40]}}

    basegate._atomic(damage)
    before = refs(bg)
    basegate.run_due()
    assert count(bg) == 0 and load_state()["base_gate"]["db"]["since"] == []
    assert ran(bg).count("full") == 1
    assert [x for x in refs(bg).splitlines() if "develop" not in x] == [
        x for x in before.splitlines() if "develop" not in x
    ]


@pytest.mark.req("REQ-750")
def test_req750_an_is_ancestor_error_is_logged_and_the_count_kept(bg, monkeypatch):
    rewritten(bg)  # the counted merges are unreachable: only the drop asks the base ref
    cls = type(basegate.vcs("db"))
    real = cls.is_ancestor

    def flaky(self, old, new):
        if new.startswith("refs/heads/"):
            raise RuntimeError("git gone")
        return real(self, old, new)

    monkeypatch.setattr(cls, "is_ancestor", flaky)
    before = refs(bg)
    basegate.run_due()  # does not raise
    assert any("unreachable merges not dropped" in x for x in bg.logs)
    assert not any("base gate error" in x for x in bg.logs)
    assert count(bg) == 2 and before == refs(bg)
