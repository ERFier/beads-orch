"""The single-path registry service (ADR-0173, REQ-739, REQ-740)."""

from __future__ import annotations

import pytest

from beads_orch.services import singlepaths as sp

REG = """
roots = ["src"]
[[operation]]
name = "atomic-replace"
calls = ["os.replace"]
owners = ["pkg.platform"]
why = "one atomic write"
[[operation]]
name = "bd-create"
calls = ["pkg.adapters.beads.bd_create"]
owners = ["pkg.adapters.beads"]
why = "one place creates tickets"
[[operation]]
name = "branch-move"
methods = ["merge_into"]
owners = ["pkg.adapters.git"]
why = "one guarded merge"
[[operation]]
name = "git-ref"
literals = ["update-ref"]
owners = ["pkg.adapters.git"]
why = "one place moves refs"
"""


def reg(extra: str = "") -> sp.Registry:
    return sp.parse(REG + extra)


def test_req739_unknown_key():
    with pytest.raises(ValueError, match=r"allow\[0\]\.ticket"):
        reg('[[allow]]\noperation = "x"\ncaller = "a"\nreason = "r"\nticket = "t"\n')


def test_req739_operation_without_a_matcher():
    text = 'roots = ["src"]\n[[operation]]\nname = "x"\nowners = ["a"]\nwhy = "w"\n'
    with pytest.raises(ValueError, match=r"operation\[0\]"):
        sp.parse(text)


def test_req739_pair_twice():
    allow = '[[allow]]\noperation = "bd-create"\ncaller = "pkg.app.x"\nreason = "r"\n'
    with pytest.raises(ValueError, match=r"bd-create.*pkg\.app\.x.*twice"):
        reg(allow * 2)


def test_req739_operation_name_twice():
    with pytest.raises(ValueError, match="'git-ref' twice"):
        reg('[[operation]]\nname = "git-ref"\nmethods = ["a"]\nowners = ["a"]\nwhy = "w"\n')


def _op(**kw: str) -> str:
    base = {"name": '"x"', "calls": '["a.b"]', "owners": '["a"]', "why": '"w"'}
    base.update(kw)
    return "[[operation]]\n" + "".join(f"{k} = {v}\n" for k, v in base.items())


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ('roots = "src"\n', "roots"),
        ('roots = ["../x"]\n', "roots[0]"),
        ('roots = ["-x"]\n', "roots[0]"),
        ("roots = [" + ",".join(f'"r{i}"' for i in range(21)) + "]\n", "roots"),
        ('roots = ["src"]\n' + _op() * 201, "operation"),
        ('roots = ["src"]\n' + _op(why='"' + "x" * 301 + '"'), "operation[0].why"),
        ('roots = ["src"]\n' + _op(why='"""a\nb"""'), "operation[0].why"),
        ('roots = ["src"]\n' + _op(owners="[]"), "operation[0].owners"),
        ('roots = ["src"]\n' + _op(name='"Bad_Name"'), "operation[0].name"),
        ("roots = [\n", "TOML"),
    ],
)
def test_req739_wrong_values_name_the_key(text: str, key: str):
    with pytest.raises(ValueError, match=key.replace("[", r"\[").replace("]", r"\]")):
        sp.parse(text)


def test_req739_matcher_bound_is_per_operation():
    ten = "[" + ",".join(f'"a{i}"' for i in range(9)) + "]"
    ok = _op(calls=ten.replace("a", "a.b"), methods=ten, literals='["x","y"]')
    assert len(sp.parse('roots = ["src"]\n' + ok).operations) == 1
    bad = _op(calls=ten.replace("a", "a.b"), methods=ten, literals='["x","y","z"]')
    with pytest.raises(ValueError, match=r"operation\[0\].*matchers"):
        sp.parse('roots = ["src"]\n' + bad)


def test_req739_empty_reason_and_undeclared_operation_parse():
    extra = '[[allow]]\noperation = "nope"\ncaller = "pkg.a"\nreason = ""\n'
    assert reg(extra).allows == (sp.Allow("nope", "pkg.a", ""),)
