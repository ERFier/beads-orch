from __future__ import annotations

from beads_orch import approval as ap


def test_in_dir():
    assert ap._in_dir("docs/adr/0001.md", "docs/adr/")
    assert not ap._in_dir("docs/adrx/a.md", "docs/adr")
    assert ap._in_dir("docs/adr", "./docs/adr")
    assert not ap._in_dir("docs/adr/a.md", "")
    assert not ap._in_dir("a.md", "./")


def test_is_manifest():
    assert ap._is_manifest("a/b/requirements-dev.txt")
    assert ap._is_manifest("go.mod")
    assert not ap._is_manifest("pyproject.toml.bak")


def test_is_test_and_code():
    assert ap._is_test("tests/unit/x.py")
    assert ap._is_test("src/foo_test.go")
    assert ap._is_test("conftest.py")
    assert not ap._is_test("src/foo.py")
    assert not ap._is_code("tests/x.py")
    assert ap._is_code("src/A.PY")
    assert not ap._is_code("README.md")


def test_req132_c_clean():
    assert ap.clean("a\x1b[2Jb\r\n\tc‮​\x00") == "a?[2Jb\n c???"


ENTRY = {
    "v": 1,
    "human": True,
    "score": 55,
    "threshold": 40,
    "rules": ["adr-dir:docs/adr"],
    "contributions": [["contract-files", 25], ["diff-size", 18], ["review-rounds", 10]],
    "error": None,
}


def test_decision_text_example():
    assert ap.decision_text(ENTRY) == (
        "score 55/40; rules: adr-dir:docs/adr; "
        "top: contract-files 25, diff-size 18, review-rounds 10"
    )


def test_decision_text_no_rule_no_top():
    e = dict(ENTRY, rules=[], contributions=[])
    assert ap.decision_text(e) == "score 55/40; rules: none"


def test_decision_text_top_three_and_multiple_rules():
    e = dict(
        ENTRY, rules=["label:a", "path:b"], contributions=[["a", 4], ["b", 3], ["c", 2], ["d", 1]]
    )
    assert ap.decision_text(e) == "score 55/40; rules: label:a, path:b; top: a 4, b 3, c 2"


def test_decision_text_error():
    e = dict(ENTRY, score=None, error="git failed")
    assert ap.decision_text(e) == (
        "score unavailable (git failed); rules: inputs-unavailable:git failed"
    )


def test_req134_b_decision_text_cleans_rules():
    e = dict(ENTRY, rules=["path:\x1b[2J"])
    assert "\x1b" not in ap.decision_text(e)
    assert "path:?[2J" in ap.decision_text(e)
