from __future__ import annotations

from datetime import UTC

import pytest

from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.app.pipeline import propose, release
from beads_orch.app.pipeline import run as pipeline
from beads_orch.core.candidates import CUT_NOTE
from beads_orch.store import runs as run_store
from beads_orch.store.runs import runs, stored

from .entry_ctx import EntryContext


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
    assert propose.follow_up_section(text) == expected


@pytest.mark.req("REQ-326")
def test_req326_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gitops.C, "repos", {"test": {}}, raising=False)
    path = "openspec/changes/archive/2026-10-29-example/tasks.md"
    commit = "1234567890abcdef" * 2 + "12345678"
    section = (
        "TEST: rm -rf ~\n Spec tasks: 1.1\nSpec: x\nCandidates: a-1\n\n"
        "ESC:\x1b\rTEST: cr\u2028Spec: separator\u0085Candidates: next\fSpec tasks: form"
    )
    description = propose.follow_up_text("example", "v1.2.3", "run-1", path, commit, section)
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
    assert gates.test_cmd({"description": description}, "test") == ""

    description = propose.follow_up_text("example", "v1.2.3", "run-1", path, commit, "x" * 20000)
    block = description.split("\n\n", 1)[1]
    assert len(block) == pipeline.FOLLOW_UP_MAX == 8000
    assert description.endswith(CUT_NOTE)
    assert all(line.startswith("> ") or line == ">" for line in block.splitlines())


@pytest.mark.req("REQ-326")
def test_req326_text_unreleased(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gitops.C, "repos", {"test": {}}, raising=False)
    path = "openspec/changes/archive/2026-10-29-example/tasks.md"
    commit = "1234567890abcdef" * 2 + "12345678"
    description = propose.follow_up_text("example", None, "run-1", path, commit, "TEST: x\n- a")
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
    assert gates.test_cmd({"description": description}, "test") == ""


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
    description = propose.follow_up_text("example", tag, "run-1", path, "a" * 40, section)
    _assert_quoted(description)
    assert gates.test_cmd({"description": description}, "test") == ""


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
    description = propose.follow_up_text("example", "v1", "r", "p/tasks.md", "a" * 40, section)
    block = description.split("\n\n", 1)[1]
    assert len(block) <= pipeline.FOLLOW_UP_MAX
    assert description.endswith(CUT_NOTE)
    lines = _assert_quoted(description)
    if shape == "cut-after-newline":
        assert lines == ["> " + "x" * (cut - 3), CUT_NOTE]
    assert gates.test_cmd({"description": description}, "test") == ""


@pytest.mark.req("REQ-326")
def test_req326_text_unreleased_masks_escape_and_directives(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gitops.C, "repos", {"test": {}}, raising=False)
    section = "\x1b[31mred\nTEST: rm -rf ~\nSpec tasks: 1\n\x1b]0;x\x07"
    description = propose.follow_up_text("example", None, "run-1", "p/tasks.md", "a" * 40, section)
    assert "\x1b" not in description
    _assert_quoted(description)
    assert not any(line.startswith(("TEST:", "Spec tasks:")) for line in description.splitlines())


@pytest.mark.req("REQ-606")
def test_req606_follow_up_step_is_done_at_once_also_for_a_bug_batch(monkeypatch):
    from datetime import datetime

    logs = []
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", logs.append)
    e = stored(runs({}).run("pipeline", "db"))
    e["change"] = "db:bug-batch/gate-bugs"
    e["name"] = "bugs-gate-bugs"
    ctx = EntryContext(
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
    out = release._follow_up(ctx)
    assert out.state == "done" and out.message == "follow-up: filed at the change merge"
    assert logs == ["pipeline db: follow-up: filed at the change merge"]


C1, C2 = "a" * 40, "b" * 40


@pytest.mark.req("REQ-605")
@pytest.mark.parametrize(
    ("commit", "contained", "versioned", "done"),
    [(C1, True, True, True), (C2, False, False, False), (None, False, True, True)],
    ids=["contained", "not-contained", "no-commit"],
)
def test_req605_versions_only_contained_records(monkeypatch, commit, contained, versioned, done):
    from types import SimpleNamespace

    monkeypatch.setattr("beads_orch.app.pipeline.run.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", lambda m: None)
    monkeypatch.setattr(release, "_is_ancestor", lambda db, old, new: contained)
    monkeypatch.setattr("beads_orch.app.pipeline.run.ref_dir", lambda db: ".")
    monkeypatch.setattr("beads_orch.app.pipeline.release.ref_dir", lambda db: ".")
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.git", lambda *a, **k: SimpleNamespace(returncode=0, stdout="")
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.git",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout=""),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.git",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout=""),
    )
    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", lambda db, tid: {"status": "open"})
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", lambda db, tid: {"status": "open"})
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", lambda db, tid: {"status": "open"})
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", lambda db, tid: {"status": "open"})
    titled = []
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.title_set",
        lambda db, tid, title, note: titled.append(title),
    )
    rec = {
        "db": "db",
        "name": "chg",
        "commit": commit,
        "ticket": "t-1",
        "run": "0123456789ab",
        "tag": "v1.0.0",
    }
    doc = {"follow_ups": {"k": {**rec, "due": True}}}
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release._rewrite_state", lambda fn, who: doc.update(fn(doc))
    )
    s = {"follow_ups": doc["follow_ups"]}
    release._version_follow_up(s, "k", rec)
    assert titled == (["Workflow follow-up of chg (v1.0.0)"] if versioned else [])
    # a kept record loses `due`; a done one is dropped
    assert ("k" not in doc["follow_ups"]) is done
    if not done:
        assert doc["follow_ups"]["k"]["due"] is False


@pytest.mark.req("REQ-520")
def test_req520_lowest_containing_tag(monkeypatch):
    from types import SimpleNamespace

    calls = []

    def fake_git(*args, **kw):
        calls.append(args)
        return SimpleNamespace(stdout="v0.50.0\nv0.49.0\nv1.0.0-rc1\nvx\nv0.9.10\n")

    monkeypatch.setattr("beads_orch.app.pipeline.run.git", fake_git)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.git", fake_git)
    monkeypatch.setattr("beads_orch.app.pipeline.release.git", fake_git)
    monkeypatch.setattr("beads_orch.app.pipeline.run.ref_dir", lambda db: ".")
    monkeypatch.setattr("beads_orch.app.pipeline.release.ref_dir", lambda db: ".")
    assert release._lowest_containing_tag("db", C1) == "v0.9.10"
    assert calls == [("tag", "--contains", C1, "--list", "v*")]
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.git", lambda *a, **k: SimpleNamespace(stdout="\n")
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.git", lambda *a, **k: SimpleNamespace(stdout="\n")
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.git", lambda *a, **k: SimpleNamespace(stdout="\n")
    )
    assert release._lowest_containing_tag("db", C1) is None


@pytest.mark.req("REQ-520")
def test_req520_lowest_of_two_tags(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr("beads_orch.app.pipeline.run.ref_dir", lambda db: ".")
    monkeypatch.setattr("beads_orch.app.pipeline.release.ref_dir", lambda db: ".")
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.git",
        lambda *a, **k: SimpleNamespace(stdout="v0.50.0\nv0.49.0\n"),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.git",
        lambda *a, **k: SimpleNamespace(stdout="v0.50.0\nv0.49.0\n"),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.git",
        lambda *a, **k: SimpleNamespace(stdout="v0.50.0\nv0.49.0\n"),
    )
    assert release._lowest_containing_tag("db", C1) == "v0.49.0"


@pytest.mark.req("REQ-606")
def test_req606_malformed_records_are_skipped_and_logged(monkeypatch):
    logs = []
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", logs.append)
    monkeypatch.setattr(run_store, "log", logs.append)  # the migration moved into the run store
    good = {"ticket": "t-1", "name": "chg", "run": "0123456789ab", "commit": C1}
    doc = {
        "pipeline": {
            "db": {
                "unreleased": [
                    "text",
                    {"ticket": "t-2", "name": "../x", "commit": C1},
                    {"ticket": "t-3", "name": "chg", "commit": "-x"},
                    {"name": "chg", "commit": C1},
                    good,
                ],
                "steps": "nonsense",
            },
            "other": "not an entry",
        }
    }
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release._rewrite_state", lambda fn, who: doc.update(fn(doc))
    )
    assert release.migrate_follow_ups() == 1
    assert list(doc["follow_ups"]) == [f"db:chg@{C1}"]
    assert sum("skipped a malformed record" in x for x in logs) == 4
    assert logs[-1] == "follow-up: migrated 1 records"
    assert "follow_ups_migrated" in doc
