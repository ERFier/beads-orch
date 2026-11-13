"""Boundary budget parsing and crossing detection on hostile input (ADR-0170, REQ-733, REQ-734)."""

from __future__ import annotations

import ast
import sys

import pytest

from beads_orch.services import boundaries as b


def entry(**over: str) -> str:
    keys = {"module": '"a.b"', "owner": '"a.c"', "names": '["_x"]', "reason": '"r"'}
    keys.update(over)
    return 'roots = ["src"]\n[[allow]]\n' + "".join(f"{k} = {v}\n" for k, v in keys.items())


def _many_entries(n: int) -> str:
    return 'roots = ["src"]\n' + "".join(
        f'[[allow]]\nmodule = "m{i}"\nowner = "o"\nnames = ["_x"]\nreason = "r"\n' for i in range(n)
    )


# --- REQ-733: bounds ---------------------------------------------------------------------


def test_req733_bounds_are_inclusive():
    assert len(b.parse(_many_entries(5000)).allows) == 5000
    names = "[" + ", ".join(f'"_n{i}"' for i in range(200)) + "]"
    assert len(b.parse(entry(names=names)).allows[0].names) == 200
    assert b.parse(entry(reason='"' + "a" * 300 + '"')).allows[0].reason == "a" * 300
    assert len(b.parse("roots = [" + ", ".join(f'"r{i}"' for i in range(20)) + "]\n").roots) == 20


@pytest.mark.parametrize(
    ("text", "key"),
    [
        (_many_entries(5001), "allow"),
        (entry(names="[" + ", ".join(f'"_n{i}"' for i in range(201)) + "]"), r"names"),
        (entry(reason='"' + "a" * 301 + '"'), r"reason"),
        (entry(module='"' + "a" * 301 + '"'), r"module"),
        (entry(names='["_' + "a" * 300 + '"]'), r"names\[0\]"),
    ],
    ids=["entries", "names", "reason", "module", "name-length"],
)
def test_req733_over_bound(text, key):
    with pytest.raises(ValueError, match=key):
        b.parse(text)


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("roots = true\n", "roots"),
        ("roots = 5\n", "roots"),
        ("roots = [1]\n", r"roots\[0\]"),
        ("roots = [true]\n", r"roots\[0\]"),
        ('roots = [["a"]]\n', r"roots\[0\]"),
        ("roots = [{a = 1}]\n", r"roots\[0\]"),
        ('roots = ["src"]\nallow = true\n', "allow"),
        ('roots = ["src"]\nallow = ["x"]\n', r"allow\[0\]"),
        ('roots = ["src"]\nallow = [1]\n', r"allow\[0\]"),
        (entry(names="true"), r"names"),
        (entry(names="[true]"), r"names\[0\]"),
        (entry(names="[1]"), r"names\[0\]"),
        (entry(names='"_x"'), r"names"),
        (entry(module="1"), r"module"),
        (entry(owner="false"), r"owner"),
        (entry(reason="1"), r"reason"),
        (entry(reason="[]"), r"reason"),
        ('roots = ["src"]\n[allow]\nmodule = "a"\n', "allow"),
    ],
)
def test_req733_wrong_types(text, key):
    with pytest.raises(ValueError, match=key):
        b.parse(text)


@pytest.mark.parametrize(
    "root",
    [
        '"a\\u0000b"',
        '"a\\\\b"',
        '":(glob)x"',
        '"/abs"',
        '"a/../b"',
        '" src"',
        '"src "',
    ],
)
def test_req733_hostile_roots(root):
    with pytest.raises(ValueError, match=r"roots\[0\]"):
        b.parse(f"roots = [{root}]\n")


_DEEP = pytest.mark.xfail(
    strict=True,
    raises=RecursionError,
    reason="tomllib RecursionError escapes parse: beads-orch-4l2hj",
)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("roots = " + "[" * 5000 + "]" * 5000 + "\n", marks=_DEEP),
        'roots = ["a"]\n' + "[" * 3000 + "x" + "]" * 3000 + " = 1\n",
        pytest.param(
            'roots = ["a"]\nallow = ' + "{a=" * 2000 + "1" + "}" * 2000 + "\n", marks=_DEEP
        ),
        "roots = [\x00]\n",
        'roots = ["a"]\n\x00',
        "\ud800",
    ],
    ids=[
        "deep-array",
        "deep-table-header",
        "deep-inline-table",
        "nul-bare",
        "nul-tail",
        "lone-surrogate",
    ],
)
def test_req733_hostile_toml_is_value_error(text):
    with pytest.raises(ValueError):
        b.parse(text)


@pytest.mark.parametrize("name", ["_", "_x", "_1", "_X_y"])
def test_req733_private_names_accepted(name):
    assert b.parse(entry(names=f'["{name}"]')).allows[0].names == (name,)


@pytest.mark.parametrize(
    "name", ["__", "___", "__x__", "x", "_é", "_x y", "_x-y", "_ü", "_\\u0661", ""]
)
def test_req733_names_rejected(name):
    with pytest.raises(ValueError, match=r"names\[?"):
        b.parse(entry(names=f'["{name}"]'))


# --- REQ-734: sources are parsed, never run ----------------------------------------------


def test_req734_sources_are_not_run(tmp_path):
    sentinel = tmp_path / "ran"
    evil = {
        "p.a": f"open({str(sentinel)!r}, 'w').close()\nfrom p.b import _x\n",
        "p.b": "_x = 1\n",
        "p.c": f"import os\nos.remove({str(sentinel)!r})\nraise SystemExit(1)\n",
        "p.d": "while True:\n    pass\n",
        "p.e": "import p.b as q\nq._y\nraise SystemExit\n",
    }
    found = b.crossings(evil)
    assert sentinel.exists() is False
    assert found.skipped == ()
    assert {(c.module, c.owner, c.name) for c in found.crossings} == {
        ("p.a", "p.b", "_x"),
        ("p.e", "p.b", "_y"),
    }
    assert "p.a" not in sys.modules and "p.b" not in sys.modules


def test_req734_unparsable_sources_are_skipped():
    deep = "(" * 100000 + "1" + ")" * 100000
    chain = "x = " + " + ".join(["1"] * 200000) + "\n"
    sources = {
        "p.nul": "x = 1\x00\nfrom p.ok import _x\n",
        "p.syntax": "def (:\n",
        "p.deep": deep,
        "p.chain": chain,
        "p.deepattr": "a" + ".b" * 100000,
        "p.ok": "from p.owner import _y\n",
        "p.owner": "_y = 1\n",
    }
    found = b.crossings(sources)
    assert set(found.skipped) == {"p.nul", "p.syntax", "p.deep", "p.chain", "p.deepattr"}
    assert "p.ok" not in found.skipped
    assert b.Crossing("p.ok", "p.owner", "_y") in found.crossings
    assert list(found.skipped) == sorted(found.skipped)


@pytest.mark.xfail(
    strict=True,
    raises=MemoryError,
    reason="MemoryError from ast.parse escapes crossings: beads-orch-66h59",
)
def test_req734_memoryerror_source_is_skipped(monkeypatch):
    real = ast.parse

    def fake(source, *a, **kw):
        if source == "x = 1\n":
            raise MemoryError
        return real(source, *a, **kw)

    monkeypatch.setattr(ast, "parse", fake)
    found = b.crossings(
        {"p.big": "x = 1\n", "p.ok": "from p.owner import _y\n", "p.owner": "_y = 1\n"}
    )
    assert found.skipped == ("p.big",)
    assert b.Crossing("p.ok", "p.owner", "_y") in found.crossings


def test_req734_lone_surrogate_source_is_skipped():
    found = b.crossings({"p.a": "x = '\ud800'\nfrom p.b import _x\n", "p.b": "_x = 1\n"})
    assert found.skipped == ("p.a",)


# --- REQ-734: names and imports ----------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "crosses"),
    [
        ("_", True),
        ("_x", True),
        ("__x", False),
        ("__x__", False),
        ("__all__", False),
        ("x", False),
        ("_é", False),
        ("é", False),
    ],
)
def test_req734_name_rule(name, crosses):
    found = b.crossings({"p.a": f"from p.b import {name}\n", "p.b": "pass\n"})
    assert found.skipped == ()
    assert (found.crossings == {b.Crossing("p.a", "p.b", name)}) is crosses
    assert bool(found.crossings) is crosses


@pytest.mark.parametrize(
    "src",
    [
        "from .... import _x\n",
        pytest.param(
            "from ....z import _x\n",
            marks=pytest.mark.xfail(
                strict=True,
                reason="beads-orch-t0llp: beyond-root import resolves to top-level module z",
            ),
        ),
        "from .. import _x\n",
        "from ...... import _x as y\n",
        "from . import _x\n",
    ],
)
def test_req734_relative_import_beyond_root(src):
    found = b.crossings({"p.a": src, "p.b": "_x = 1\n", "z": "_x = 1\n"})
    assert found.crossings == frozenset()
    assert found.skipped == ()


def test_req734_relative_import_beyond_root_in_a_top_module():
    found = b.crossings({"a": "from .. import _x\nfrom ... import _y\n", "b": "_x = 1\n"})
    assert found.crossings == frozenset()


def test_req734_hostile_import_shapes_do_not_crash():
    src = (
        "from p.b import *\n"
        "from p.b import (_a as _b, _c)\n"
        "import p.b\n"
        "import p.b as q, p.c as q\n"
        "q._z\n"
        "p.b._w\n"
        "getattr(q, '_v')\n"
    )
    found = b.crossings({"p.a": src, "p.b": "", "p.c": ""})
    assert found.skipped == ()
    names = {c.name for c in found.crossings}
    assert {"_a", "_c", "_z"} <= names
    assert "_v" not in names


# --- REQ-734: check is deterministic and names its subjects ------------------------------


def test_req734_check_is_sorted_and_names_module_owner_and_name():
    crossed = [
        b.Crossing("m.z", "o.b", "_b"),
        b.Crossing("m.a", "o.z", "_q"),
        b.Crossing("m.a", "o.a", "_c"),
        b.Crossing("m.a", "o.a", "_a"),
    ]
    budget = b.Budget(
        ("src",),
        (
            b.Allow("m.y", "o.y", ("_s2", "_s1"), "r"),
            b.Allow("m.a", "o.a", ("_a", "_gone"), ""),
        ),
    )
    first = b.check(crossed, budget)
    assert first == b.check(list(reversed(crossed)), budget)
    assert first == b.check(set(crossed), budget)
    keys = [(v.module, v.owner, v.kind, v.name or "") for v in first]
    assert keys == sorted(keys)
    assert {v.kind for v in first} == {"new", "stale", "reason"}
    for v in first:
        assert v.module in v.message and v.owner in v.message
        if v.name is not None:
            assert v.name in v.message
