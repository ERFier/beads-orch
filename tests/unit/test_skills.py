from __future__ import annotations

from pathlib import Path

from beads_orch.adapters import skills

NAMES = ["orch-candidates", "orch-configure", "orch-onboard", "orch-operate", "orch-troubleshoot"]


def _skill_file(root: Path, folder: str, name: str, desc: str = "A skill.") -> Path:
    f = root / folder / "SKILL.md"
    f.parent.mkdir(parents=True)
    f.write_text(f"---\nname: {name}\ndescription: {desc}\n---\n\nbody\n", encoding="utf-8")
    return f


def test_req474_bundled_skills_listed():
    found, messages = skills.resolved()
    assert [s.name for s in found] == NAMES
    assert messages == []
    assert {s.source for s in found} == {"bundled"}


def test_req474_front_matter_matches_folder():
    for s in skills.bundled():
        fm = skills.front_matter(s.text)
        assert fm["name"] == s.name
        assert fm["description"] and "\n" not in fm["description"]


def test_req476_override_and_addition(tmp_path):
    op = _skill_file(tmp_path, "orch-operate", "orch-operate", "Ours.")
    team = _skill_file(tmp_path, "team-rules", "team-rules")
    found, messages = skills.resolved(tmp_path)
    by = {s.name: s for s in found}
    assert len(found) == 6 and messages == []
    assert by["orch-operate"].source == str(op) and by["orch-operate"].description == "Ours."
    assert by["team-rules"].source == str(team)
    assert sum(s.source == "bundled" for s in found) == 4


def test_req476_name_mismatch(tmp_path):
    _skill_file(tmp_path, "foo", "bar")
    found, messages = skills.resolved(tmp_path)
    assert [s.name for s in found] == NAMES
    assert len(messages) == 1 and "foo" in messages[0] and "bar" in messages[0]


def _raw(root: Path, folder: str, text: str) -> Path:
    f = root / folder / "SKILL.md"
    f.parent.mkdir(parents=True)
    f.write_text(text, encoding="utf-8")
    return f


def test_req476_unsafe_names_skipped(tmp_path):
    _skill_file(tmp_path, ".hidden", ".hidden")
    _skill_file(tmp_path, "a\\b", "a\\b")
    _skill_file(tmp_path, "good", "../escape")
    found, messages = skills.resolved(tmp_path)
    assert [s.name for s in found] == NAMES
    assert len(messages) == 3


def test_req476_slash_in_front_matter_name_skipped(tmp_path):
    _skill_file(tmp_path, "foo", "foo/bar")
    found, messages = skills.resolved(tmp_path)
    assert [s.name for s in found] == NAMES
    assert len(messages) == 1 and "foo" in messages[0]


def test_req476_non_regular_override_skipped(tmp_path):
    import os

    fifo = tmp_path / "fifo" / "SKILL.md"
    fifo.parent.mkdir()
    os.mkfifo(fifo)
    (tmp_path / "dir" / "SKILL.md").mkdir(parents=True)
    found, messages = skills.resolved(tmp_path)
    assert [s.name for s in found] == NAMES
    assert len(messages) == 2 and any("fifo" in m for m in messages)


def test_req476_oversized_override_skipped(tmp_path):
    big = "---\nname: big\ndescription: d\n---\n" + "x" * skills.MAX_SKILL_BYTES
    _raw(tmp_path, "big", big)
    found, messages = skills.resolved(tmp_path)
    assert [s.name for s in found] == NAMES
    assert len(messages) == 1 and "big" in messages[0]


def test_req476_malformed_front_matter_skipped(tmp_path):
    _raw(tmp_path, "multi", "---\nname: multi\ndescription:\n  line one\n  line two\n---\nbody\n")
    _raw(tmp_path, "open", "---\nname: open\ndescription: d\nbody\n")
    found, messages = skills.resolved(tmp_path)
    assert [s.name for s in found] == NAMES
    assert len(messages) == 2
    assert any("multi" in m for m in messages) and any("open" in m for m in messages)
