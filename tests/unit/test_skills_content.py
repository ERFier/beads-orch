from __future__ import annotations

import re

from beads_orch.adapters import skills


def _text(name: str = "orch-onboard") -> str:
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


def test_req477_decisions_imported_no_decisions_file():
    text = _text()
    for needle in ("orch decisions import", "--dry-run", "orch init --detect --json"):
        assert needle in text
    assert "decisions_file" not in text


def test_req477_human_decisions_named():
    text = _text()
    section = text.split("## Ask the human", 1)[1].lower()
    for word in ("approval", "autonomy", "budget", "office hours", "permissions"):
        assert word in section
    spans = [(m.start(), m.group(0)) for m in re.finditer(r"`orch [^`]+`", text)]
    doctor = [pos for pos, span in spans if span == "`orch doctor`"]
    assert doctor and all(pos <= max(doctor) for pos, _ in spans)


def test_req477_orch_spans_parse():
    import shlex

    from beads_orch.app.cli import parser as cli_parser

    parser = cli_parser.build_parser()
    spans = re.findall(r"`(orch [^`]+)`", _text())
    assert spans
    for span in spans:
        argv = shlex.split(span)[1:]
        try:
            parser.parse_args(argv)
        except SystemExit as exc:
            raise AssertionError(f"does not parse: {span}") from exc
