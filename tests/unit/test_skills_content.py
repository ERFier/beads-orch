from __future__ import annotations

import re

from beads_orch import skills


def _text(name: str) -> str:
    return next(s.text for s in skills.bundled() if s.name == name)


def test_req478_human_only_decisions():
    raw = _text("orch-operate")
    # the answer rule: only from ticket, ADRs, decision records
    rule = next(p for p in raw.split("\n\n") if p.lower().startswith("you may answer"))
    assert re.search(r"\bonly\b", rule.lower())
    for source in ("ticket", "adrs", "decision records"):
        assert source in rule.lower()
    # the human-only rule: the paragraph naming the human and the list after it
    m = re.search(r"Send these to the human[^\n]*\n\n((?:- [^\n]*\n?)+)", raw)
    assert m, "human-only list missing"
    human = m.group(1).lower()
    for word in ("risk acceptance", "push", "tag", "publish", "product", "priority"):
        assert word in human
    assert "orch --config <copy> doctor" in raw


def test_req478_candidate_labels():
    t = _text("orch-candidates")
    assert "openspec-candidate" in t and "orch backlog" in t
    assert not re.search(r"(--label|-l|--add-label|--labels)[ =]+backlog\b", t)


def test_req478_no_outward_facing_instruction():
    for s in skills.bundled():
        for line in s.text.splitlines():
            if re.search(r"git push|git tag|twine upload", line):
                assert re.search(r"human|never|do not|ask", line, re.I), (s.name, line)
