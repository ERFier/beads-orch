"""Hostile registry and source input for the path registry service (REQ-739, REQ-740)."""

from __future__ import annotations

from pathlib import Path

import pytest

from beads_orch.services import singlepaths as sp

HEAD = 'roots = ["src"]\n'


def op_text(
    name: str = "x",
    *,
    calls: str = '["os.replace"]',
    methods: str | None = None,
    literals: str | None = None,
    owners: str = '["a"]',
    why: str = '"w"',
) -> str:
    out = f'[[operation]]\nname = "{name}"\ncalls = {calls}\nowners = {owners}\nwhy = {why}\n'
    if methods is not None:
        out += f"methods = {methods}\n"
    if literals is not None:
        out += f"literals = {literals}\n"
    return out


def strs(items: list[str]) -> str:
    return "[" + ", ".join(f'"{i}"' for i in items) + "]"


def allows(n: int) -> str:
    return "".join(f'[[allow]]\noperation = "x"\ncaller = "m{i}"\nreason = "r"\n' for i in range(n))


# ---- bounds: at the limit parses, one over fails naming the key ----------------------------

LIMIT_CASES = [
    pytest.param(
        lambda n: f"roots = {strs([f'd{i}' for i in range(n)])}\n" + op_text(),
        20,
        "roots",
        id="roots",
    ),
    pytest.param(
        lambda n: HEAD + "".join(op_text(f"op-{i}") for i in range(n)),
        200,
        "operation",
        id="operations",
    ),
    pytest.param(
        lambda n: HEAD + op_text(calls=strs([f"os.f{i}" for i in range(n)])),
        20,
        r"operation\[0\]\.calls",
        id="matchers",
    ),
    pytest.param(
        lambda n: HEAD + op_text(owners=strs([f"o{i}" for i in range(n)])),
        50,
        r"operation\[0\]\.owners",
        id="owners",
    ),
    pytest.param(lambda n: HEAD + op_text() + allows(n), 2000, "allow", id="allows"),
    pytest.param(
        lambda n: HEAD + op_text(why=f'"{"w" * n}"'), 300, r"operation\[0\]\.why", id="why"
    ),
    pytest.param(
        lambda n: HEAD + op_text(literals=strs(["l" * n]), calls="[]"),
        300,
        r"operation\[0\]\.literals\[0\]",
        id="literal",
    ),
    pytest.param(
        lambda n: (
            HEAD + op_text() + f'[[allow]]\noperation = "x"\ncaller = "m"\nreason = "{"r" * n}"\n'
        ),
        300,
        r"allow\[0\]\.reason",
        id="reason",
    ),
    pytest.param(
        lambda n: f'roots = ["{"d" * n}"]\n' + op_text(), 300, r"roots\[0\]", id="root-string"
    ),
]


@pytest.mark.parametrize(("build", "limit", "key"), LIMIT_CASES)
def test_req739_bound_at_limit_parses_one_over_fails(build, limit, key):
    sp.parse(build(limit))
    with pytest.raises(ValueError, match=key):
        sp.parse(build(limit + 1))


def test_req739_matchers_in_total_bounded():
    text = HEAD + op_text(
        calls=strs([f"os.f{i}" for i in range(10)]),
        methods=strs([f"m{i}" for i in range(10)]),
        literals='["l"]',
    )
    with pytest.raises(ValueError, match=r"operation\[0\].*matchers in total"):
        sp.parse(text)


# ---- hostile values ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "root",
    ["../x", "a/../b", "/abs", "a\\\\b", "a\\u0000b", "-rf", ":x", " src", "src "],
)
def test_req739_hostile_root(root):
    with pytest.raises(ValueError, match=r"roots\[0\]"):
        sp.parse(f'roots = ["{root}"]\n' + op_text())


@pytest.mark.parametrize("owner", ["a b", "a..b", "1a", "a/b", "-x", "a;b", "", "a.", "a\\nb"])
def test_req739_owner_not_a_dotted_identifier(owner):
    with pytest.raises(ValueError, match=r"operation\[0\]\.owners\[0\]"):
        sp.parse(HEAD + op_text(owners=f'["{owner}"]'))


@pytest.mark.parametrize("caller", ["a b", "a..b", "1a", "../a", "-x", "a\\nb"])
def test_req739_caller_not_a_dotted_identifier(caller):
    text = HEAD + op_text() + f'[[allow]]\noperation = "x"\ncaller = "{caller}"\nreason = "r"\n'
    with pytest.raises(ValueError, match=r"allow\[0\]\.caller"):
        sp.parse(text)


@pytest.mark.parametrize("name", ["Upper", "has space", "under_score", "", "a/b", "x\\ny"])
def test_req739_operation_name_hostile(name):
    with pytest.raises(ValueError, match=r"operation\[0\]\.name"):
        sp.parse(HEAD + op_text(name))


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("roots = [1]\n" + op_text(), r"roots\[0\]"),
        ("roots = [true]\n" + op_text(), r"roots\[0\]"),
        ('roots = [{a = "b"}]\n' + op_text(), r"roots\[0\]"),
        ('roots = [["a"]]\n' + op_text(), r"roots\[0\]"),
        ('roots = "src"\n' + op_text(), "roots"),
        (HEAD + op_text(calls="[1]"), r"calls\[0\]"),
        (HEAD + op_text(calls="[true]"), r"calls\[0\]"),
        (HEAD + op_text(calls='[{a = "b"}]'), r"calls\[0\]"),
        (HEAD + op_text(owners="[false]"), r"owners\[0\]"),
        (HEAD + op_text(owners='"a"'), r"owners"),
        (HEAD + op_text(why="true"), r"why"),
        (HEAD + op_text(why="{a = 1}"), r"why"),
        (HEAD + op_text(name="x").replace('name = "x"', "name = true"), r"name"),
        (HEAD + op_text(methods='[["a"]]'), r"methods\[0\]"),
        (HEAD + op_text(literals="[1]"), r"literals\[0\]"),
        (HEAD + "[operation]\nname = 'x'\n", "operation"),
        (HEAD + "[allow]\noperation = 'x'\n", "allow"),
        (HEAD + "operation = [1]\n", r"operation\[0\]"),
        (HEAD + "allow = [1]\n", r"allow\[0\]"),
        (
            HEAD + op_text() + '[[allow]]\noperation = true\ncaller = "a"\nreason = "r"\n',
            r"allow\[0\]\.operation",
        ),
        (
            HEAD + op_text() + '[[allow]]\noperation = "x"\ncaller = {a = 1}\nreason = "r"\n',
            r"allow\[0\]\.caller",
        ),
        (
            HEAD + op_text() + '[[allow]]\noperation = "x"\ncaller = "a"\nreason = 5\n',
            r"allow\[0\]\.reason",
        ),
        (HEAD + op_text() + "[extra]\na = 1\n", "extra"),
        (HEAD + op_text(owners="[]"), r"owners"),
    ],
)
def test_req739_hostile_value_type(text, key):
    with pytest.raises(ValueError, match=key):
        sp.parse(text)


@pytest.mark.parametrize(
    "text", ["roots = [", "= 1", 'roots = ["a"\n', "\x00", 'roots = ["a\x00"]']
)
def test_req739_invalid_toml(text):
    with pytest.raises(ValueError, match="TOML|roots"):
        sp.parse(text)


def test_req739_multiline_why_refused():
    with pytest.raises(ValueError, match=r"operation\[0\]\.why"):
        sp.parse(HEAD + op_text(why='"a\\nb"'))


# ---- sources are parsed, never imported or run ---------------------------------------------

REG = sp.parse(HEAD + op_text())


def test_req740_source_is_never_imported_or_run(tmp_path: Path):
    sentinel = tmp_path / "sentinel"
    src = (
        "import os\n"
        f"open({str(sentinel)!r}, 'w').write('ran')\n"
        "os.replace('a', 'b')\n"
        "raise SystemExit(3)\n"
    )
    found = sp.sites({"pkg.evil": src}, REG)
    assert [(s.operation, s.module) for s in found.sites] == [("x", "pkg.evil")]
    assert not sentinel.exists()
    assert not list(tmp_path.rglob("*.pyc"))
    assert not list(Path.cwd().glob("**/pkg/evil*"))


# ---- AST edge cases ------------------------------------------------------------------------


def test_req740_null_byte_source_is_skipped():
    found = sp.sites(
        {"a": "import os\x00\nos.replace(1, 2)\n", "b": "import os\nos.replace(1, 2)\n"}, REG
    )
    assert found.skipped == ("a",)
    assert [s.module for s in found.sites] == ["b"]


@pytest.mark.parametrize("src", ["def (:\n", "import os\nos.replace(", "\tx\n  y\n"])
def test_req740_syntax_error_is_skipped(src):
    assert sp.sites({"a": src}, REG).skipped == ("a",)


def test_req740_deeply_nested_source_is_skipped_or_parsed():
    src = "import os\nx = " + "(" * 5000 + "1" + ")" * 5000 + "\nos.replace(1, 2)\n"
    found = sp.sites({"a": src}, REG)
    assert found.skipped in (("a",), ())


@pytest.mark.xfail(
    strict=True,
    raises=(RecursionError, MemoryError),
    reason="beads-orch-ogyrg: RecursionError/MemoryError escape sites() instead of skipping",
)
@pytest.mark.parametrize(
    "expr",
    ["1" + "+1" * 100000, "a" + ".b" * 100000, "f" + "()" * 100000, "-" * 100000 + "1"],
    ids=["binop", "attribute", "call", "unary"],
)
def test_req740_deeply_nested_source_is_skipped(expr):
    found = sp.sites({"a": f"import os\nx = {expr}\n"}, REG)
    assert found.skipped == ("a",)


def test_req740_conditional_import_in_function_still_resolves():
    src = "def f():\n    if True:\n        from os import replace\n    replace(1, 2)\n"
    found = sp.sites({"a": src}, REG)
    assert [(s.operation, s.lines) for s in found.sites] == [("x", (4,))]


def test_req740_shadowed_name_still_counts_today():
    src = "from os import replace\nreplace = 1\nreplace(1, 2)\n"
    found = sp.sites({"a": src}, REG)
    assert [(s.operation, s.lines) for s in found.sites] == [("x", (3,))]
