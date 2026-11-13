"""Review prompts exclude implementer state that varies between rounds."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.app import agents
from beads_orch.app.kinds import review
from beads_orch.core import budget as core_budget
from beads_orch.platform import config
from beads_orch.platform.config import C
from tests.conftest import CONFIG, roles_toml


@pytest.fixture
def make_review_prompt(tmp_path, monkeypatch):
    ws = tmp_path / "sys"
    ws.mkdir()
    (ws / "orch.toml").write_text(
        CONFIG.replace("{plugin_files}", "[]") + roles_toml(), encoding="utf-8"
    )
    C.__init__()
    C.load(ws / "orch.toml")
    monkeypatch.setattr(
        agents, "question_repo", lambda: SimpleNamespace(questions=lambda *a: iter(()))
    )
    monkeypatch.setattr(agents, "decisions_text", lambda db, ticket=None: "")
    monkeypatch.setattr(agents, "memories_text", lambda db: "")

    impl = {"id": "x-1", "title": "Fix the parser", "description": "Goal: fix it."}

    def build(name, state, security=False):
        return review.review_prompt(
            {"prompt": name},
            "csaf-toolkit",
            (),
            "x-1",
            impl,
            state,
            rid="x-1.r",
            branch="feature/x-1",
            base="develop",
            path=tmp_path,
            security=security,
        )

    return build


@pytest.mark.parametrize("name", ["reviewer.md", "security-review.md"])
def test_req210_review_prompt_has_no_implementer_history(make_review_prompt, name):
    last = {"command": "pytest", "commit": "abc1234def", "passed": True, "rerun": True}
    fresh = make_review_prompt(name, {"last_gate": last})
    later = make_review_prompt(
        name,
        {
            "last_gate": last,
            "findings": "- a.py:3: missing assert → add it",
            "history": ["Sent back: base conflict"],
            "review_rounds": 0,
            "sendbacks": 1,
            "attempts": 3,
        },
    )

    assert later == fresh  # round 1: nothing of the implementer's state
    assert "Sent back: base conflict" not in later
    assert "## Findings you must address" not in later
    assert "## Earlier failed attempts" not in later
    assert "passed on rerun after a failure on abc1234" in later
    assert "# Ticket x-1: Fix the parser" in later


@pytest.mark.parametrize(
    ("name", "source"),
    [
        ("security-review.md", None),
        ("reviewer.md", None),
        ("my-sec.md", "security-review.md"),  # a custom prompt file: the role decides, not the name
        ("x.md", "reviewer.md"),
    ],
)
def test_req210_security_review_prompt_is_the_same_in_every_round(
    make_review_prompt, tmp_path, name, source
):
    if source:
        bundled = Path(review.__file__).parents[2] / "prompts" / source
        (tmp_path / name).write_text(bundled.read_text("utf-8"), encoding="utf-8")
        C.prompts_dir = tmp_path
    fresh = make_review_prompt(name, {}, security=True)
    later = make_review_prompt(
        name,
        {
            "findings": "- a.py:3: missing assert → add it",
            "review_findings": "- a.py:3: missing assert → add it",
            "findings_commit": "abc1234def",
            "review_rounds": 2,
        },
        security=True,
    )
    assert later == fresh and "missing assert" not in later
    assert "## Findings of the previous review round" not in later


def test_a_code_review_named_like_a_security_review_still_gets_the_earlier_findings(
    make_review_prompt, tmp_path
):
    bundled = Path(review.__file__).parents[2] / "prompts" / "reviewer.md"
    name = tmp_path / "security-review-lite.md"
    name.write_text(bundled.read_text("utf-8"), encoding="utf-8")
    state = {"review_findings": "- a.py:3: missing assert", "review_rounds": 1}
    C.prompts_dir = tmp_path
    p = make_review_prompt(name.name, state, security=False)
    assert "## Findings of the previous review round" in p and "missing assert" in p


def test_round_two_prompt_has_the_earlier_findings_as_escaped_data(make_review_prompt, tmp_path):
    state = {
        "review_findings": "- a.py:3: use ``` carefully\n- b.py:1: bad \x1b[31m text → fix",
        "history": ["Sent back: base conflict"],
        "review_rounds": 1,
        "findings_commit": "abc1234def",
    }
    p = make_review_prompt("reviewer.md", state)
    assert "commit `abc1234def`" in p and "git diff abc1234def..HEAD" in p

    assert "## Findings of the previous review round" in p
    assert '"late": true' in p
    assert "\x1b" not in p and "bad ?[31m text" in p
    assert "\n````text\n- a.py:3: use ``` carefully\n" in p  # fence longer than any inner run
    assert p.count("````") == 2
    assert "Sent back: base conflict" not in p and "## Earlier failed attempts" not in p

    huge = "- f: x ``` y\n" * 100_000
    assert len(huge) > 1_000_000
    parts = review.review_prompt_parts(
        {"prompt": "reviewer.md"}, "csaf-toolkit", (), "x-1",
        {"id": "x-1", "title": "T", "description": "d"}, {**state, "review_findings": huge},
        rid="x-1.r", branch="b", base="develop", path=tmp_path,
    )  # fmt: skip
    part = next(p for p in parts if p.source.startswith("earlier review findings"))
    kept, change = core_budget.cut(part, config.PROMPT_CAP_DEFAULTS["findings"], "not available")
    assert change is not None
    assert core_budget.estimate(kept.text) <= config.PROMPT_CAP_DEFAULTS["findings"]
    assert "[cut by orch: findings" in kept.text and kept.text.endswith("\n````\n")
    after = kept.text + "## Next section\nplain prompt text\n"
    assert core_budget._fence_after(after.splitlines()) is None  # the data fence is closed
    assert "\n````text\n" in kept.text


def test_a_cut_of_oversized_earlier_findings_keeps_commit_instructions_and_closed_fence(
    make_review_prompt, tmp_path
):
    state = {
        "review_rounds": 1,
        "review_findings": "- f.py:1: problem ``` x\n" * 20_000,
        "findings_commit": "abc1234def",
    }
    make_review_prompt("reviewer.md", state)  # sets up the config
    parts = review.review_prompt_parts(
        {"prompt": "reviewer.md"}, "csaf-toolkit", (), "x-1",
        {"id": "x-1", "title": "T", "description": "d"}, state,
        rid="x-1.r", branch="b", base="develop", path=tmp_path,
    )  # fmt: skip
    caps = dict(config.PROMPT_CAP_DEFAULTS)
    fitted = core_budget.fit(parts, 20_000, caps, "x-1")
    text = "".join(p.text for p in fitted.parts)
    assert "[cut by orch: findings" in text
    assert "commit `abc1234def`" in text and "git diff abc1234def..HEAD" in text
    assert 'gets `"late": true` in the result' in text
    assert core_budget._fence_after(text.splitlines()) is None  # the data fence is closed
    assert not fitted.over and core_budget.estimate(text) <= 20_000


def test_a_huge_backtick_run_in_the_findings_cannot_make_the_prompt_unrunnable(
    make_review_prompt, tmp_path
):
    state = {"review_findings": "- a.py: " + "`" * 200_000 + "\n", "review_rounds": 1}
    make_review_prompt("reviewer.md", state)  # sets up the config
    parts = review.review_prompt_parts(
        {"prompt": "reviewer.md"}, "csaf-toolkit", (), "x-1",
        {"id": "x-1", "title": "T", "description": "d"}, state,
        rid="x-1.r", branch="b", base="develop", path=tmp_path,
    )  # fmt: skip
    fitted = core_budget.fit(parts, 100_000, dict(config.PROMPT_CAP_DEFAULTS), "x-1")
    assert not fitted.over and fitted.core_tokens < 100_000
    assert "`" * 10 not in "".join(p.text for p in fitted.parts)


def test_req226_merge_resolution_section_is_appended_and_equal_in_every_round(
    make_review_prompt, monkeypatch
):
    section = "## Merge resolution\n\nConflicted: a.py\nBeyond the conflict: none\n"
    plain = make_review_prompt("reviewer.md", {})
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.ticket_context_parts",
        lambda *a, **k: [agents.Part("t", "ticket", "CTX")],
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.ticket_context_parts",
        lambda *a, **k: [agents.Part("t", "ticket", "CTX")],
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.ticket_context_parts",
        lambda *a, **k: [agents.Part("t", "ticket", "CTX")],
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.answer.ticket_context_parts",
        lambda *a, **k: [agents.Part("t", "ticket", "CTX")],
    )
    with_none = make_review_prompt("reviewer.md", {})

    def build(state):
        return review.review_prompt(
            {"prompt": "reviewer.md"},
            "csaf-toolkit",
            (),
            "x-1",
            {"id": "x-1"},
            state,
            rid="x-1.r",
            branch="b",
            base="develop",
            path=".",
            merge_resolution=section,
        )

    assert build({}) == build({"findings": "- x", "review_rounds": 0, "attempts": 3})
    assert build({}).endswith("CTX\n\n" + section)
    assert with_none.endswith("CTX") and "## Merge resolution" not in plain


def test_earlier_findings_text_is_bounded_before_it_is_processed():
    from beads_orch.core import reviewresult

    state = {"review_rounds": 1, "review_findings": "- f.py:1: x\n" * 200_000}
    out = review.earlier_findings_text(state)
    assert len(out) < reviewresult.MAX_EARLIER_CHARS + 2_000
    assert "[cut by orch: earlier findings too long]" in out
