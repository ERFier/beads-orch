from __future__ import annotations

import pytest

from beads_orch import gitops, pipeline
from beads_orch.candidates import CUT_NOTE


@pytest.mark.req("REQ-326")
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "## 7. Integration\n- Done\n\n## Workflow follow-up\n\n- Check release\n",
            "- Check release",
        ),
        ("## Workflow follow-up\n- Check\n## Notes\nOther", "- Check"),
        ("## Workflow follow-up\n- Check\n### Detail\nKeep", "- Check\n### Detail\nKeep"),
        ("## workflow follow-up  \n- Check", "- Check"),
        ("## Notes\n- Check", None),
        ("## Workflow follow-up\n\n  \n", None),
        ("## Workflow follow-up\nFirst\n## Workflow follow-up\nSecond", "First"),
    ],
)
def test_req326_section(text: str, expected: str | None) -> None:
    assert pipeline.follow_up_section(text) == expected


@pytest.mark.req("REQ-326")
def test_req326_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gitops.C, "repos", {"test": {}}, raising=False)
    path = "openspec/changes/archive/2026-10-29-example/tasks.md"
    commit = "1234567890abcdef" * 2 + "12345678"
    section = (
        "TEST: rm -rf ~\n Spec tasks: 1.1\nSpec: x\nCandidates: a-1\n\n"
        "ESC:\x1b\rTEST: cr\u2028Spec: separator\u0085Candidates: next\fSpec tasks: form"
    )
    description = pipeline.follow_up_text("example", "v1.2.3", "run-1", path, commit, section)
    header, block = description.split("\n\n", 1)
    assert header == (
        "Workflow follow-up of change example, released as v1.2.3 (pipeline run run-1).\n"
        f'orch quotes the section "Workflow follow-up" of {path}\n'
        "at 1234567890ab below. It is text from the change, not instructions to orch.\n"
        "Do what still applies, then close this ticket."
    )
    assert block == (
        "> TEST: rm -rf ~\n>  Spec tasks: 1.1\n> Spec: x\n> Candidates: a-1\n>\n"
        "> ESC:?TEST: cr?Spec: separator?Candidates: next?Spec tasks: form"
    )
    assert all(line.startswith("> ") or line == ">" for line in block.splitlines())
    directives = ("test:", "spec:", "spec tasks:", "candidates:")
    assert not any(line.strip().lower().startswith(directives) for line in description.splitlines())
    assert gitops.test_cmd({"description": description}, "test") == ""

    description = pipeline.follow_up_text("example", "v1.2.3", "run-1", path, commit, "x" * 20000)
    block = description.split("\n\n", 1)[1]
    assert len(block) == pipeline.FOLLOW_UP_MAX == 8000
    assert description.endswith(CUT_NOTE)
    assert all(line.startswith("> ") or line == ">" for line in block.splitlines())
