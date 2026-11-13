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


def _sites(*found: tuple[str, str]) -> sp.Sites:
    return sp.Sites(tuple(sp.Site(op, module, (1,)) for op, module in found), ())


def _kinds(violations: list[sp.Violation]) -> set[tuple[str, str, str | None]]:
    return {(v.kind, v.operation, v.module) for v in violations}


def test_req740_new_and_stale_entries():
    registry = reg('[[allow]]\noperation = "atomic-replace"\ncaller = "pkg.app.x"\nreason = "r"\n')
    found = _sites(("atomic-replace", "pkg.app.y"))
    kinds = _kinds(sp.check(found, registry))
    assert ("new", "atomic-replace", "pkg.app.y") in kinds
    assert ("stale", "atomic-replace", "pkg.app.x") in kinds


def test_req740_guard_renamed_away_is_unmatched():
    found = _sites(("atomic-replace", "pkg.platform"), ("bd-create", "pkg.adapters.beads"))
    assert ("unmatched", "branch-move", None) in _kinds(sp.check(found, reg()))


@pytest.mark.parametrize("module", ["pkg.platform", "pkg.platform.fs"])
def test_owner_or_owner_submodule_site_is_no_second_path(module: str):
    found = _sites(("atomic-replace", module))
    assert sp.second_paths(found, reg()) == 0
    assert not any(v.kind == "new" for v in sp.check(found, reg()))


def test_allowed_site_counts_as_second_path_but_is_not_new():
    registry = reg('[[allow]]\noperation = "atomic-replace"\ncaller = "pkg.app.x"\nreason = "r"\n')
    found = _sites(("atomic-replace", "pkg.app.x"))
    assert sp.second_paths(found, registry) == 1
    assert not any(v.kind == "new" for v in sp.check(found, registry))


def test_unknown_allow_with_empty_reason_reports_unknown_and_reason():
    registry = reg('[[allow]]\noperation = "nope"\ncaller = "pkg.a"\nreason = ""\n')
    kinds = _kinds(sp.check(_sites(("atomic-replace", "pkg.platform")), registry))
    assert ("unknown", "nope", "pkg.a") in kinds
    assert ("reason", "nope", "pkg.a") in kinds


def test_by_operation_lists_sorted_second_path_modules_only():
    found = _sites(
        ("atomic-replace", "pkg.app.y"),
        ("atomic-replace", "pkg.app.x"),
        ("atomic-replace", "pkg.platform"),
        ("bd-create", "pkg.app.z"),
        ("bd-create", "pkg.adapters.beads"),
    )
    assert sp.by_operation(found, reg()) == [
        ("atomic-replace", ["pkg.app.x", "pkg.app.y"]),
        ("bd-create", ["pkg.app.z"]),
    ]


def _found(module: str, src: str, **kw: object) -> list[tuple[str, tuple[int, ...]]]:
    found = sp.sites({module: src}, reg(), **kw)  # type: ignore[arg-type]
    return [(s.operation, s.lines) for s in found.sites]


def test_req740_call_through_an_import_alias():
    found = sp.sites({"pkg.app.x": "import os as o\no.replace(a, b)\n"}, reg())
    assert [(s.operation, s.module) for s in found.sites] == [("atomic-replace", "pkg.app.x")]
    assert sp.second_paths(found, reg()) == 1


def test_req740_owner_submodule_and_command_word():
    found = sp.sites({"pkg.adapters.git.ops": 'git("update-ref", ref)\n'}, reg())
    assert [s.operation for s in found.sites] == ["git-ref"]
    assert sp.second_paths(found, reg()) == 0


@pytest.mark.parametrize(
    ("module", "src", "expected"),
    [
        ("pkg.a", "from os import replace\nreplace(a, b)\n", "atomic-replace"),
        ("pkg.a", "from pkg.adapters.beads import bd_create\nbd_create(x)\n", "bd-create"),
        ("pkg.app.a", "from ..adapters.beads import bd_create\nbd_create(x)\n", "bd-create"),
        ("pkg.a", "x.merge_into(b)\n", "branch-move"),
        ("pkg.a", 'x = ["update-ref", y]\n', "git-ref"),
        ("pkg.a", 'x = ("update-ref", y)\n', "git-ref"),
    ],
)
def test_req740_matchers(module: str, src: str, expected: str):
    assert [op for op, _ in _found(module, src)] == [expected]


def test_req740_package_initializer_without_children():
    src = "from .adapters.beads import bd_create\nbd_create(x)\n"
    assert _found("pkg", src, packages=["pkg"]) == [("bd-create", (2,))]
    assert _found("pkg", src) == []


@pytest.mark.parametrize(
    "src",
    [
        "from os import *\nreplace(a, b)\n",
        'import os\ngetattr(os, "replace")(a, b)\n',
        'f = {"update-ref": 1}\n',
        'f(key="update-ref")\n',
        "f = os.replace\nf(a, b)\n",
    ],
)
def test_req740_not_matched(src: str):
    assert _found("pkg.a", src) == []


def test_req740_same_call_twice_counts_once():
    found = sp.sites({"pkg.a": "import os\nos.replace(a, b)\nos.replace(c, d)\n"}, reg())
    assert len(found.sites) == 1
    assert found.sites[0].lines == (2, 3)


def test_req740_unparsable_source_is_skipped_others_found():
    found = sp.sites({"pkg.z": "def (:\n", "pkg.a": "import os\nos.replace(a, b)\n"}, reg())
    assert found.skipped == ("pkg.z",)
    assert [s.module for s in found.sites] == ["pkg.a"]


@pytest.mark.parametrize(
    "src",
    [
        "import os\ndef f(x: os.replace(a, b)): pass\n",
        "import os\n[x for os in os.replace(a, b)]\n",
        "import os\nos = None\nos.replace(a, b)\n",
        "def f():\n    import os\ndef g():\n    os.replace(a, b)\n",
        "os.replace(a, b)\nimport os\n",
    ],
)
def test_req740_imports_are_flow_insensitive(src: str):
    assert [op for op, _ in _found("pkg.a", src)] == ["atomic-replace"]
