from __future__ import annotations

import re

from beads_orch import skills


def _text() -> str:
    return next(s.text for s in skills.bundled() if s.name == "orch-onboard")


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

    from beads_orch import cli

    parser = cli.build_parser()
    spans = re.findall(r"`(orch [^`]+)`", _text())
    assert spans
    for span in spans:
        argv = shlex.split(span)[1:]
        try:
            parser.parse_args(argv)
        except SystemExit as exc:
            raise AssertionError(f"does not parse: {span}") from exc
