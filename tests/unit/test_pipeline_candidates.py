from __future__ import annotations

import pytest

from beads_orch import pipeline


@pytest.mark.req("REQ-157")
def test_candidates_line_yields_both_ids():
    text = "Candidates: beads-orch-a1, beads-orch-b2\n"
    assert pipeline.parse_candidates_line(text) == (["beads-orch-a1", "beads-orch-b2"], [])


@pytest.mark.req("REQ-157")
def test_free_text_is_never_scanned():
    text = "Out of scope: beads-orch-b3d.\n\nCandidates: beads-orch-a1\n"
    assert pipeline.parse_candidates_line(text) == (["beads-orch-a1"], [])


@pytest.mark.req("REQ-157")
def test_malformed_ids_are_dropped():
    ids, dropped = pipeline.parse_candidates_line("Candidates: --all, -h, a;b, x")
    assert ids == ["x"]
    assert dropped == ["--all", "-h", "a;b"]


@pytest.mark.req("REQ-157")
def test_only_first_line_counts():
    text = "Candidates: a1\nCandidates: b2\n"
    assert pipeline.parse_candidates_line(text) == (["a1"], [])


@pytest.mark.req("REQ-157")
def test_at_most_fifty_ids_and_duplicates_once():
    line = "Candidates: " + " ".join(f"t{i}" for i in range(60)) + " t0 t1"
    ids, dropped = pipeline.parse_candidates_line(line)
    assert ids == [f"t{i}" for i in range(50)]
    assert dropped == [f"t{i}" for i in range(50, 60)]


@pytest.mark.req("REQ-157")
def test_long_dropped_part_is_cut():
    ids, dropped = pipeline.parse_candidates_line("Candidates: " + "a;" * 100)
    assert ids == []
    assert dropped == ["a;" * 40]


@pytest.mark.req("REQ-157")
def test_no_line_is_empty():
    assert pipeline.parse_candidates_line("nothing here\n") == ([], [])


@pytest.mark.req("REQ-157")
def test_empty_line_does_not_capture_next_line():
    text = "Candidates:\nOut of scope: beads-orch-b3d\n"
    assert pipeline.parse_candidates_line(text) == ([], [])


@pytest.mark.req("REQ-157")
def test_whitespace_only_value_does_not_capture_prose():
    text = "Candidates:   \n\nbeads-orch-b3d is out of scope\n"
    assert pipeline.parse_candidates_line(text) == ([], [])
