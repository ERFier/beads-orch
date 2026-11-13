"""Boundary budget service: data types and parse (ADR-0170, REQ-733)."""

from __future__ import annotations

import pytest

from beads_orch.services import boundaries as b


def entry(**over: str) -> str:
    keys = {"module": '"a.b"', "owner": '"a.c"', "names": '["_x"]', "reason": '"r"'}
    keys.update(over)
    return 'roots = ["src"]\n[[allow]]\n' + "".join(f"{k} = {v}\n" for k, v in keys.items())


ENTRY = entry()


def test_parse_reads_a_budget():
    assert b.parse(ENTRY) == b.Budget(("src",), (b.Allow("a.b", "a.c", ("_x",), "r"),))


def test_req733_unknown_key():
    with pytest.raises(ValueError, match=r"allow\[0\]\.ticket"):
        b.parse(ENTRY + 'ticket = "t-1"\n')


@pytest.mark.parametrize("name", ["plan", "__version__", "__x"])
def test_req733_public_name_in_an_entry(name):
    with pytest.raises(ValueError, match=r"allow\[0\]\.names"):
        b.parse(entry(names=f'["{name}"]'))


def test_req733_pair_twice():
    text = ENTRY + ENTRY.split("\n", 1)[1]
    with pytest.raises(ValueError, match=r"allow\[1\].*a\.b.*a\.c"):
        b.parse(text)


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ('roots = "src"\n', "roots"),
        ("roots = []\n", "roots"),
        ('roots = ["../x"]\n', "roots"),
        ('roots = ["-x"]\n', "roots"),
        ("roots = [" + ", ".join(f'"r{i}"' for i in range(21)) + "]\n", "roots"),
        ('roots = ["' + "a" * 301 + '"]\n', "roots"),
        (entry(reason='"""a\nb"""'), r"allow\[0\]\.reason"),
        (entry(module='"a..b"'), r"allow\[0\]\.module"),
        (entry(names="[]"), r"allow\[0\]\.names"),
        ('roots = ["src"]\nextra = 1\n', "extra"),
        ("roots = [", "TOML"),
    ],
)
def test_req733_wrong_values(text, key):
    with pytest.raises(ValueError, match=key):
        b.parse(text)


def test_req733_empty_reason_parses():
    assert b.parse(entry(reason='""')).allows[0].reason == ""


@pytest.mark.parametrize(
    ("path", "module"),
    [
        ("src/a/b/c.py", "a.b.c"),
        ("src/a/__init__.py", "a"),
        ("lib/x.py", None),
        ("src/a/b.txt", None),
        ("src/a/1b.py", None),
    ],
)
def test_module_of(path, module):
    assert b.module_of(path, ["src"]) == module


@pytest.mark.parametrize("root", ["src", "./src", "src/.", "src/", "a/../src"])
def test_module_of_equivalent_root_spellings(root):
    assert b.module_of("src/pkg/a.py", [root]) == "pkg.a"


def test_index_maps_paths_marks_packages_and_prefers_the_package():
    files = {
        "src/pkg/__init__.py": "P",
        "src/pkg/a.py": "A",
        "src/a.py": "M",
        "src/a/__init__.py": "PK",
        "lib/x.py": "X",
    }
    modules, packages = b.index(files, ["src"])
    assert modules == {"pkg": "P", "pkg.a": "A", "a": "PK"}
    assert packages == {"pkg", "a"}


def test_req734_leaf_package_through_index():
    sources, packages = b.index(
        {"src/pkg/__init__.py": "", "src/pkg/leaf/__init__.py": "from .. import _x\n"}, ["src"]
    )
    assert b.crossings(sources, packages).crossings == {b.Crossing("pkg.leaf", "pkg", "_x")}
    own, packages = b.index(
        {"src/pkg/__init__.py": "", "src/pkg/leaf/__init__.py": "from . import _y\n"}, ["src"]
    )
    assert b.crossings(own, packages).crossings == frozenset()


def test_req734_relative_import_of_a_private_name():
    found = b.crossings(
        {"pkg.app.x": "from ..core.y import _helper\n", "pkg.core.y": "def _helper(): ...\n"}
    )
    assert found.crossings == {b.Crossing("pkg.app.x", "pkg.core.y", "_helper")}


@pytest.mark.parametrize(
    "src",
    [
        "from ..core import y as core_y\ncore_y._helper()\n",
        "from ..core import y\ny._helper()\n",
        "import pkg.core.y as yy\nyy._helper()\n",
    ],
)
def test_req734_attribute_through_a_module_alias(src):
    found = b.crossings({"pkg.app.x": src, "pkg.core.y": "", "pkg.core": "", "pkg": ""})
    assert found.crossings == {b.Crossing("pkg.app.x", "pkg.core.y", "_helper")}


@pytest.mark.parametrize(
    "src",
    [
        "def _helper(): ...\n_helper()\n",
        "from pkg.core.y import __version__\n",
        "from _thread import _local\nimport os\nos._exit\n",
        "import pkg.core.y\npkg.core.y._x\n",
        "import pkg.core.y as y\ngetattr(y, '_x')\n'y._x'\n",
    ],
)
def test_req734_not_a_crossing(src):
    found = b.crossings({"pkg.app.x": src, "pkg.core.y": "_x = 1\n", "pkg.core": "", "pkg": ""})
    assert found.crossings == frozenset()


def test_req734_package_init_is_its_own_module_and_duplicates_count_once():
    found = b.crossings(
        {
            "pkg": "",
            "pkg.m": "from pkg import _x\nfrom pkg import _x\n\ndef f():\n    from pkg import _x\n",
        }
    )
    assert found.crossings == {b.Crossing("pkg.m", "pkg", "_x")}
    assert b.count(found) == 1


def test_req734_unparsable_source_is_skipped():
    found = b.crossings({"a.bad": "def (:\n", "a.ok": "from a.m import _p\n", "a.m": ""})
    assert found.skipped == ("a.bad",)
    assert found.crossings == {b.Crossing("a.ok", "a.m", "_p")}


def test_req734_new_stale_and_reason():
    budget = b.parse(entry(names='["_a", "_b"]'))
    used = [b.Crossing("a.b", "a.c", "_a"), b.Crossing("a.b", "a.c", "_c")]
    got = b.check(used, budget)
    assert [(v.kind, v.name) for v in got] == [("new", "_c"), ("stale", "_b")]
    for v in got:
        assert "a.b" in v.message and "a.c" in v.message and str(v.name) in v.message
    empty = b.parse(entry(reason='""'))
    assert [v.kind for v in b.check([b.Crossing("a.b", "a.c", "_x")], empty)] == ["reason"]


def test_check_reports_a_duplicate_allowed_name_once():
    budget = b.parse(entry(names='["_x", "_x"]'))
    assert [(v.kind, v.name) for v in b.check([], budget)] == [("stale", "_x")]


def test_by_owner_orders_most_crossed_first():
    found = b.Found(
        frozenset(
            [b.Crossing("m1", "z", "_a"), b.Crossing("m2", "y", "_a"), b.Crossing("m2", "y", "_b")]
        ),
        (),
    )
    assert b.by_owner(found) == [
        ("y", 2, [("m2", "_a"), ("m2", "_b")]),
        ("z", 1, [("m1", "_a")]),
    ]
