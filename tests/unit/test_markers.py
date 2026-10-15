"""Tier and REQ markers set from directory and name (ADR-0020 Decisions 1, 3, 7)."""

from __future__ import annotations

import textwrap

import pytest

from tests.conftest import TESTS, req_ids, tier_of


def test_tier_of_directories():
    assert tier_of(TESTS / "unit" / "test_x.py") == "unit"
    assert tier_of(TESTS / "integration" / "test_x.py") == "integration"
    assert tier_of(TESTS / "e2e" / "test_x.py") == "e2e"
    assert tier_of(TESTS / "test_x.py") is None
    assert tier_of(TESTS / "fakes" / "x.py") is None
    assert tier_of(TESTS / "unit") is None
    assert tier_of(TESTS.parent / "elsewhere" / "unit" / "x.py") is None


def test_req_ids_from_names():
    assert req_ids("test_req66_c_many_lines_is_none") == ["REQ-66"]
    assert req_ids("test_req_output") == []
    assert req_ids("test_x") == []


def test_this_test_carries_unit(request):
    assert request.node.get_closest_marker("unit")


def test_req66_name_sets_the_marker(request):
    marker = request.node.get_closest_marker("req")
    assert marker is not None and marker.args == ("REQ-66",)


@pytest.mark.req("REQ-66")
def test_req66_hand_set_marker_is_not_doubled(request):
    assert len([m for m in request.node.iter_markers("req")]) == 1


MINI_CONFTEST = """
from tests.conftest import pytest_addoption, pytest_collection_modifyitems  # noqa: F401
from tests.conftest import pytest_terminal_summary  # noqa: F401
"""


def _mini_tree(pytester):
    pytester.makeini("[pytest]\nmarkers =\n    unit\n    integration\n    e2e\n    req(id)\n")
    pytester.makeconftest(MINI_CONFTEST)
    return pytester


def test_mini_tree_selects_by_tier_and_reports(pytester, monkeypatch):
    import tests.conftest as real

    _mini_tree(pytester)
    monkeypatch.setattr(real, "TESTS", pytester.path / "tests")
    for tier in ("unit", "integration", "e2e"):
        d = pytester.path / "tests" / tier
        d.mkdir(parents=True, exist_ok=True)
        (d / f"test_{tier}.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    (pytester.path / "tests" / "unit" / "test_r.py").write_text(
        textwrap.dedent(
            """
            import pytest

            def test_req66_x():
                pass

            @pytest.mark.req("REQ-7")
            def test_hand():
                pass
            """
        ),
        encoding="utf-8",
    )
    only = pytester.runpytest("-m", "e2e", "--collect-only", "-q", "-p", "no:cacheprovider")
    out = only.stdout.str()
    assert "test_e2e.py" in out and "test_unit.py" not in out
    rep = pytester.runpytest("--collect-only", "-q", "-m", "req", "--req-report")
    lines = rep.stdout.str().splitlines()
    assert "REQ-66 1" in lines and "REQ-7 1" in lines
    assert lines.index("REQ-7 1") < lines.index("REQ-66 1")


def test_mini_tree_unregistered_marker_fails(pytester):
    pytester.makeini("[pytest]\naddopts = --strict-markers\nmarkers =\n    e2e\n")
    pytester.makepyfile(test_typo="import pytest\n\n@pytest.mark.e2e2\ndef test_x():\n    pass\n")
    res = pytester.runpytest("--collect-only", "-q")
    assert res.ret != 0
    assert "e2e2" in res.stdout.str() + res.stderr.str()
