"""work_prompt_parts / meta_prompt_parts: the sent prompt is the old concatenation (REQ-332)."""

from __future__ import annotations

from pathlib import Path

import pytest

from beads_orch import agents, config, kinds, specs
from beads_orch.config import Config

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
[roles]
"""


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    (tmp_path / "orch.toml").write_text(TOML)
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "role.md").write_text("Role $TICKET in $REPO")
    c = Config().load(tmp_path / "orch.toml")
    for mod in (agents, config, kinds):
        monkeypatch.setattr(mod, "C", c, raising=False)
    monkeypatch.setattr(agents, "q_all", lambda: [])
    monkeypatch.setattr(agents, "decisions_text", lambda db, ticket=None: "a decision")
    monkeypatch.setattr(agents, "memories_text", lambda db: "")
    monkeypatch.setattr(specs, "prompt_section", lambda ref, s, db, root=None: "## Spec input\nX\n")
    return c


@pytest.mark.parametrize(
    ("kind", "ref", "kept"),
    [
        ("work", None, False),
        ("work", None, True),
        ("plan", None, False),
        ("plan", specs.Ref("r", "openspec/changes/x"), False),
        ("replan", None, True),
    ],
)
def test_req332_kind_prompt_unchanged(cfg, monkeypatch, tmp_path, kind, ref, kept):
    monkeypatch.setattr(
        kinds,
        "replanned_refs",
        lambda db, tid: [("refs/orch/replanned/r-1", "a" * 40)] if kept else [],
    )
    i = {"id": "r-1.2", "title": "T", "description": "D", "notes": "N"}
    st = {"findings": "F", "history": ["H"]}
    rc = {"prompt": "role.md"}
    snap = tmp_path / "snap"
    kw = {"TICKET": "r-1.2", "RESULT_PATH": "/x/.orch-result.json"}
    if kind == "work":
        got = kinds.work_prompt_parts(db := "r", i, st, rc, refs=(), snap=snap, **kw)
        old = (
            agents.render(rc, db, (), snap, **kw)
            + "\n\n"
            + agents.ticket_context(db, i, st)
            + kinds._earlier_attempt(db, "r-1.2")
        )
        assert [p.kind for p in got].count("earlier-attempt") == kept
    else:
        ref_kept = "refs/orch/replanned/r-1.2" if kind == "replan" else None
        got = kinds.meta_prompt_parts(
            db := "r", i, st, rc, {}, kind, snap=snap, ref=ref, kept=ref_kept, **kw
        )
        old = agents.render(rc, db, snap=snap, **kw)
        if ref:
            old += "\n" + specs.prompt_section(ref, {}, db, snap)
        old += "\n\n" + agents.ticket_context(db, i, st, change_tickets=(kind == "replan"))
        if ref_kept:
            old += (
                "\n\n## Earlier attempt of this ticket\n"
                "The branch of this ticket is deleted when this replan finishes, so a "
                "sub-ticket's branch does not contain its commits. They are kept at "
                f"`{ref_kept}` (a git ref in the repo, not a branch). Never plan a sub-ticket "
                "as 'extend the existing ...' without saying so: write into its description "
                f"'the earlier attempt is at {ref_kept}; take what this ticket names from it' "
                "and name the files or commits to take."
            )
        assert [p.kind for p in got].count("spec") == bool(ref)
        assert [p.kind for p in got].count("earlier-attempt") == bool(ref_kept)
    assert "".join(p.text for p in got) == old
    assert isinstance(tmp_path, Path)


@pytest.mark.parametrize("source", ["field", "description"])
def test_req419_field_shown(cfg, source):
    quoted = "Quoted: `TEST: x` is only an example.\n"
    if source == "field":
        i = {
            "id": "r-1",
            "title": "T",
            "description": "D\n" + quoted,
            "metadata": {"test": "pytest tests/unit/test_a.py"},
        }
    else:
        i = {"id": "r-1", "title": "T", "description": "D\nTEST: pytest tests/unit/test_a.py\n"}
    text = agents.ticket_context("r", i, {})
    assert "\n\n## Gate command\nTEST: pytest tests/unit/test_a.py" in text
    assert i["description"] in text


def test_req419_no_gate_command(cfg):
    i = {"id": "r-1", "title": "T", "description": "D", "notes": "N"}
    assert "## Gate command" not in agents.ticket_context("r", i, {})
