"""Guards for the rank-steps change: no old rank-prompt leftovers, every REQ named."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OLD_NAMES = ("RANK_PROMPT_MAX", "INPUT_MAX", "trim_input")
REQ_IDS = (541, 542, 543, 544, 545, 546, 547, 500, 501)


def _files(base: Path, skip: tuple[Path, ...] = ()) -> list[Path]:
    found = []
    for p in base.rglob("*"):
        if (
            not p.is_file()
            or "__pycache__" in p.parts
            or p.suffix in {".pyc", ""}
            and p.stat().st_size > 5_000_000
        ):
            continue
        if p in skip or any(s in p.parents for s in skip):
            continue
        found.append(p)
    return found


def test_no_old_rank_prompt_reference_is_left():
    here = Path(__file__).resolve()
    hits = []
    targets = (
        _files(ROOT / "src")
        + _files(ROOT / "tests")
        + _files(ROOT / "docs", (ROOT / "docs" / "adr",))
    )
    for p in targets:
        if (
            p.resolve() == here
            or p.suffix in {".pyc", ".so"}
            or "bin" in p.parts
            and "fakes" in p.parts
        ):
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        hits += [f"{p.relative_to(ROOT)}: {n}" for n in OLD_NAMES if n in text]
    assert hits == []


def test_every_rank_steps_requirement_has_a_named_test():
    here = Path(__file__).resolve()
    text = "\n".join(
        p.read_text(encoding="utf-8")
        for p in (ROOT / "tests").rglob("test_*.py")
        if p.resolve() != here
    )
    missing = [
        n for n in REQ_IDS if not re.search(rf"^\s*(?:async\s+)?def test_req{n}_", text, re.M)
    ]
    assert missing == []
