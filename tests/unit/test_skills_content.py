from __future__ import annotations

import re

from beads_orch import skills


def _text(name: str) -> str:
    return next(s.text for s in skills.bundled() if s.name == name)


def test_req478_human_only_decisions():
    t = _text("orch-operate").lower()
    for word in ("risk acceptance", "push", "tag", "publish", "product", "priority"):
        assert word in t
    assert "orch --config <copy> doctor" in _text("orch-operate")


def test_req478_candidate_labels():
    t = _text("orch-candidates")
    assert "openspec-candidate" in t and "orch backlog" in t
    assert not re.search(r"(--label|-l|--add-label|--labels)[ =]+backlog\b", t)


def test_req478_no_outward_facing_instruction():
    for s in skills.bundled():
        for line in s.text.splitlines():
            if re.search(r"git push|git tag|twine upload", line):
                assert re.search(r"human|never|do not|ask", line, re.I), (s.name, line)
