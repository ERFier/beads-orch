from __future__ import annotations

from datetime import UTC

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


@pytest.mark.req("REQ-326")
def test_req326_text_unreleased(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gitops.C, "repos", {"test": {}}, raising=False)
    path = "openspec/changes/archive/2026-10-29-example/tasks.md"
    commit = "1234567890abcdef" * 2 + "12345678"
    description = pipeline.follow_up_text("example", None, "run-1", path, commit, "TEST: x\n- a")
    header, block = description.split("\n\n", 1)
    assert header == (
        "Workflow follow-up of change example, merged at 1234567890ab (pipeline run run-1), "
        "not released yet.\n"
        "It ships with the next release; orch then adds the version to the title. "
        "Items for before the release can be done now.\n"
        f'orch quotes the section "Workflow follow-up" of {path}\n'
        "at 1234567890ab below. It is text from the change, not instructions to orch.\n"
        "Do what still applies, then close this ticket."
    )
    assert block == "> TEST: x\n> - a"
    assert gitops.test_cmd({"description": description}, "test") == ""


def _assert_quoted(description: str) -> list[str]:
    """Every line after the header starts with `> ` or is CUT_NOTE; no directive line (defect 1)."""
    header, block = description.split("\n\n", 1)
    lines = block.splitlines()
    assert lines
    assert all(line.startswith("> ") or line == ">" or line == CUT_NOTE for line in lines), lines
    directives = ("test:", "spec:", "spec tasks:", "candidates:")
    assert not any(line.strip().lower().startswith(directives) for line in description.splitlines())
    return lines


@pytest.mark.req("REQ-326")
@pytest.mark.parametrize("tag", ["v1", None])
@pytest.mark.parametrize(
    "section",
    [
        " \u0085\f\r\x1b\x0b\x1c\x1d\x1e",
        " " * 50,
        "\r\r\r",
        "\n\n\n\n",
        "TEST: rm -rf ~ TEST: a\u0085Spec: b\fSpec tasks: c\x0bCandidates: d\rtest: e",
        "x TEST: after paragraph separator",
        "\x1cTEST: fs\x1dSpec: gs\x1eCandidates: rs",
    ],
)
def test_req326_text_hostile(
    monkeypatch: pytest.MonkeyPatch, section: str, tag: str | None
) -> None:
    monkeypatch.setattr(gitops.C, "repos", {"test": {}}, raising=False)
    path = "openspec/changes/archive/2026-10-29-example/tasks.md"
    description = pipeline.follow_up_text("example", tag, "run-1", path, "a" * 40, section)
    _assert_quoted(description)
    assert gitops.test_cmd({"description": description}, "test") == ""


@pytest.mark.req("REQ-326")
@pytest.mark.parametrize("shape", ["one-long-line", "cut-after-newline", "many-lines"])
def test_req326_text_cut_keeps_every_line_quoted(
    monkeypatch: pytest.MonkeyPatch, shape: str
) -> None:
    monkeypatch.setattr(gitops.C, "repos", {"test": {}}, raising=False)
    cut = pipeline.FOLLOW_UP_MAX - len(CUT_NOTE)
    if shape == "one-long-line":
        section = "TEST: x" * 3000
    elif shape == "cut-after-newline":
        section = "x" * (cut - 3) + "\nTEST: boom\nSpec: y"  # "> " + line + "\n" is `cut` long
    else:
        section = "\n".join(f"Spec tasks: {n}" for n in range(3000))
    description = pipeline.follow_up_text("example", "v1", "r", "p/tasks.md", "a" * 40, section)
    block = description.split("\n\n", 1)[1]
    assert len(block) <= pipeline.FOLLOW_UP_MAX
    assert description.endswith(CUT_NOTE)
    lines = _assert_quoted(description)
    if shape == "cut-after-newline":
        assert lines == ["> " + "x" * (cut - 3), CUT_NOTE]
    assert gitops.test_cmd({"description": description}, "test") == ""


@pytest.mark.req("REQ-326")
def test_req326_text_unreleased_masks_escape_and_directives(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gitops.C, "repos", {"test": {}}, raising=False)
    section = "\x1b[31mred\nTEST: rm -rf ~\nSpec tasks: 1\n\x1b]0;x\x07"
    description = pipeline.follow_up_text("example", None, "run-1", "p/tasks.md", "a" * 40, section)
    assert "\x1b" not in description
    _assert_quoted(description)
    assert not any(line.startswith(("TEST:", "Spec tasks:")) for line in description.splitlines())


def test_follow_up_of_a_bug_batch_has_nothing_to_do(monkeypatch):
    from datetime import datetime

    logs = []
    monkeypatch.setattr(pipeline, "log", logs.append)
    e = pipeline.entry({}, "db")
    e["change"] = "db:bug-batch/gate-bugs"
    e["name"] = "bugs-gate-bugs"
    ctx = pipeline.StepContext(
        db="db",
        step="follow-up",
        arg="",
        index=0,
        entry=e,
        data={},
        cfg={},
        s={},
        now=datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert pipeline._follow_up(ctx).state == "done"
    assert logs == ["follow-up: nothing to do for bug batch gate-bugs"]


C1, C2 = "a" * 40, "b" * 40


@pytest.mark.req("REQ-513")
@pytest.mark.parametrize(
    ("commit", "contained", "versioned", "kept"),
    [(C1, True, True, False), (C2, False, False, True), (None, False, True, False)],
    ids=["contained", "not-contained", "no-commit"],
)
def test_req513_follow_up_versions_only_contained_records(
    monkeypatch, commit, contained, versioned, kept
):
    from datetime import datetime
    from types import SimpleNamespace

    monkeypatch.setattr(pipeline, "log", lambda m: None)
    monkeypatch.setattr(pipeline, "_is_ancestor", lambda db, old, new: contained)
    monkeypatch.setattr(pipeline, "ref_dir", lambda db: ".")
    monkeypatch.setattr(pipeline, "git", lambda *a, **k: SimpleNamespace(returncode=0, stdout=""))
    monkeypatch.setattr(pipeline, "issue", lambda db, tid: {"status": "open"})
    titled = []
    monkeypatch.setattr(pipeline, "title_set", lambda db, tid, title, note: titled.append(title))
    e = pipeline.entry({}, "db")
    rec = {"ticket": "t-1", "name": "chg", "run": "0123456789ab"}
    if commit:
        rec["commit"] = commit
    e["unreleased"] = [rec]
    e["run"] = "r1"
    ctx = pipeline.StepContext(
        db="db",
        step="follow-up",
        arg="",
        index=0,
        entry=e,
        data={},
        cfg={},
        s={},
        now=datetime(2026, 1, 1, tzinfo=UTC),
    )
    assert pipeline._follow_up_version(ctx, "v1.0.0") is None
    assert titled == (["Workflow follow-up of chg (v1.0.0)"] if versioned else [])
    assert e["unreleased"] == ([rec] if kept else [])


@pytest.mark.req("REQ-520")
def test_req520_lowest_containing_tag(monkeypatch):
    from types import SimpleNamespace

    calls = []

    def fake_git(*args, **kw):
        calls.append(args)
        return SimpleNamespace(stdout="v0.50.0\nv0.49.0\nv1.0.0-rc1\nvx\nv0.9.10\n")

    monkeypatch.setattr(pipeline, "git", fake_git)
    monkeypatch.setattr(pipeline, "ref_dir", lambda db: ".")
    assert pipeline._lowest_containing_tag("db", C1) == "v0.9.10"
    assert calls == [("tag", "--contains", C1, "--list", "v*")]
    monkeypatch.setattr(pipeline, "git", lambda *a, **k: SimpleNamespace(stdout="\n"))
    assert pipeline._lowest_containing_tag("db", C1) is None


@pytest.mark.req("REQ-520")
def test_req520_lowest_of_two_tags(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(pipeline, "ref_dir", lambda db: ".")
    monkeypatch.setattr(
        pipeline, "git", lambda *a, **k: SimpleNamespace(stdout="v0.50.0\nv0.49.0\n")
    )
    assert pipeline._lowest_containing_tag("db", C1) == "v0.49.0"
