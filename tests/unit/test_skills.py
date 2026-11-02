from __future__ import annotations

from pathlib import Path

from beads_orch import skills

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
