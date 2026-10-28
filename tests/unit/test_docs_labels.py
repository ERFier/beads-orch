"""The page check rejects missing entries and stale rows (ADR-0058)."""

from __future__ import annotations

import ast
import sys
import textwrap

import pytest

from tests.docs_labels import (
    LABEL_COLUMNS,
    Scan,
    check_page,
    is_generator,
    local_bindings,
    module_bindings,
)


def test_req308_stale_row() -> None:
    scan = Scan(labels={"kept": "standin:2"})
    row = "| `{}` | m | {} | none | yes | yes |\n"
    head = (
        "## Labels\n\n| " + " | ".join(LABEL_COLUMNS) + " |\n| " + " | ".join(["---"] * 6) + " |\n"
    )
    base = head + row.format("kept", "orch (standin)")
    assert check_page(scan, base) == []
    assert check_page(scan, base + row.format("parked", "human")) == []
    both = check_page(scan, head + row.format("kept`, `other", "orch (standin)"))
    assert both == ["label table row `other` is not found in the code"]
    pair = Scan(
        labels={"a": "standin:2", "b": "standin:2"},
        deps={"blocks": "standin:3", "related": "standin:4"},
    )
    deps = (
        "\n## Dependency types\n\n| Type | Meaning |\n| --- | --- |\n| `blocks`, `related` | m |\n"
    )
    assert check_page(pair, head + row.format("a`, `b", "orch") + deps) == []
    assert check_page(pair, head + row.format("a`, `b", "orch")) == [
        "standin:3: dependency type blocks has no row in the dependency table",
        "standin:4: dependency type related has no row in the dependency table",
    ]
    assert check_page(scan, base + row.format("config-only", "config (config), human")) == []
    stale = check_page(scan, base + row.format("retired", "orch (standin)"))
    assert stale == ["label table row `retired` is not found in the code"]
    for set_by in ("", "and", "human ORCH"):
        assert check_page(scan, base + row.format("retired", set_by)) == stale
    prefix_scan = Scan(labels={"role:": "standin:2"})
    concrete = head + row.format("role:implementer", "orch (standin)")
    assert check_page(prefix_scan, concrete) == [
        "standin:2: label role: has no row in the label table"
    ]
    assert check_page(prefix_scan, head + row.format("role:<name>", "orch (standin)")) == []
    known_scan = Scan(labels={"question": "cli:2", "probe": "cli:2", "role:": "cli:2"})
    known = check_page(known_scan, head + row.format("question", "orch (cli)"))
    assert "cli:2: label probe has no row in the label table" in known
    missing = check_page(scan, head)
    assert missing == ["standin:2: label kept has no row in the label table"]


# (body of f, source of each assigned value, source of each mutated value, opaque)
LOCAL_CASES: list[tuple[str, list[str], list[str], bool]] = [
    ("labels = [1]", ["[1]"], [], False),
    ("labels: list[int] = [1]", ["[1]"], [], False),
    ("labels, other = [1], 2", ["[1]"], [], False),
    (
        "labels = []\nlabels += [1]\nlabels.append(2)\nlabels.append([3])\nlabels.extend(x)",
        ["[]"],
        ["[1]", "[2]", "[[3]]", "x"],
        False,
    ),
    ("labels.append(2)", [], ["[2]"], False),
    ("pass", [], [], False),
    ("labels = [1]\nfor x in y: pass", ["[1]"], [], False),
    ("[x for labels in y]", [], [], False),
    ("def g():\n    labels = [1]", [], [], False),
    ("def g(labels):\n    labels.append('new')", [], [], False),
    ("for labels in y: pass", [], [], True),
    ("with a as labels: pass", [], [], True),
    ("(labels := [1])", [], [], True),
    ("[(labels := x) for x in y]", [], [], True),
    ("def g(x: (labels := [])): pass", [], [], True),
    ("[(lambda x=(labels := []): x) for y in z]", [], [], True),
    ("import labels", [], [], True),
    ("import a.labels", [], [], False),
    ("import a.b as labels", [], [], True),
    ("from other import labels", [], [], True),
    ("from other import x as labels", [], [], True),
    ("def labels(): pass", [], [], True),
    ("class labels: pass", [], [], True),
    ("try:\n    pass\nexcept E as labels:\n    pass", [], [], True),
    ("match x:\n    case labels: pass", [], [], True),
    ("match x:\n    case [*labels]: pass", [], [], True),
    ("match x:\n    case {**labels}: pass", [], [], True),
    ("global labels", [], [], True),
    ("nonlocal labels", [], [], True),
    ("del labels", [], [], True),
    ("labels, other = x", [], [], True),
    ("*labels, other = x, y", [], [], True),
    ("labels: list[int]", [], [], True),
    ("[labels.append(x) for x in y]", [], [], True),
    ("labels -= [1]", [], [], True),
    ("labels *= 2", [], [], True),
    ("labels |= {1}", [], [], True),
    ("[labels.append(1) for labels in seq]", [], [], False),
    ("[[labels.append(1) for x in y] for labels in seq]", [], [], False),
    ("[[labels.append(1) for labels in y] for x in seq]", [], [], False),
    ("[[x for labels in y] for x in labels.append(1)]", [], ["[1]"], True),
    ("[x for labels in y if z]\nlabels.append(1)", [], ["[1]"], False),
]

PY312 = pytest.mark.skipif(sys.version_info < (3, 12), reason="type parameters need Python 3.12")


@pytest.mark.parametrize(
    ("header", "opaque"),
    [
        ("(labels)", True),
        ("(*labels)", True),
        ("(**labels)", True),
        ("(labels, /)", True),
        ("(*, labels)", True),
        pytest.param("[labels]()", True, marks=PY312),
        pytest.param("[**labels]()", True, marks=PY312),
        pytest.param("[*labels]()", True, marks=PY312),
    ],
)
def test_req308_bindings_parameter(header: str, opaque: bool) -> None:
    func = ast.parse(f"def f{header}:\n    pass\n").body[0]
    assert isinstance(func, ast.FunctionDef)
    assert local_bindings(func, "labels").opaque is opaque


@pytest.mark.parametrize(("body", "assigned", "mutated", "opaque"), LOCAL_CASES)
def test_req308_bindings(body: str, assigned: list[str], mutated: list[str], opaque: bool) -> None:
    src = "def f():\n" + textwrap.indent(body, "    ") + "\n"
    func = ast.parse(src).body[0]
    assert isinstance(func, ast.FunctionDef)
    got = local_bindings(func, "labels")
    assert ([ast.unparse(e) for e in got.assigned], [ast.unparse(e) for e in got.mutated]) == (
        assigned,
        mutated,
    )
    assert got.opaque is opaque


# (source, name, number of assigned values, opaque)
MODULE_CASES = [
    ("labels = [1]", "labels", 1, False),
    ("labels: list[str] = []", "labels", 1, False),
    ("labels = []\nlabels -= ['old']", "labels", 1, True),
    ("labels = [1]\nlabels = [2]", "labels", 2, False),
    ("labels: list[str] = []\nlabels: list[str] = ['new']", "labels", 2, True),
    ("def frozenset(x): pass", "frozenset", 0, True),
    ("labels = []\nlabels += ['new']", "labels", 1, True),
    ("labels += ['one']\nlabels += ['two']", "labels", 0, True),
    ("labels = [1]\nfrom other import *", "labels", 1, True),
    ("import labels", "labels", 0, True),
    ("labels = [1]\ndef f():\n    global labels\n    labels = []", "labels", 1, True),
]


@pytest.mark.parametrize(("src", "name", "assigned", "opaque"), MODULE_CASES)
def test_req308_bindings_module(src: str, name: str, assigned: int, opaque: bool) -> None:
    got = module_bindings(ast.parse(src), name)
    assert (len(got.assigned), got.opaque) == (assigned, opaque)


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("yield 1", True),
        ("yield from x", True),
        ("return 1", False),
        ("async def g():\n    yield 1", False),
        ("await x", False),
    ],
)
def test_req308_bindings_generator(body: str, expected: bool) -> None:
    src = "async def f():\n" + textwrap.indent(body, "    ") + "\n"
    func = ast.parse(src).body[0]
    assert isinstance(func, ast.AsyncFunctionDef)
    assert is_generator(func) is expected


# -=, *= and |= are already in LOCAL_CASES
FAIL_CLOSED_AUGOPS = ["/=", "//=", "%=", "**=", "<<=", ">>=", "&=", "^=", "@="]

# (scope, source, (assigned, mutated, opaque)); for scope "gen" the expected value is is_generator
FAIL_CLOSED_CASES = [
    *[("local", f"labels {op} x", ([], [], True)) for op in FAIL_CLOSED_AUGOPS],
    ("local", "labels += x", ([], ["x"], False)),
    ("local", "labels.append(1, 2)", ([], [], False)),
    ("local", "labels.append(x=1)", ([], [], False)),
    ("local", "labels.append(*y)", ([], [], False)),
    ("local", "labels.extend(*y)", ([], [], False)),
    ("local", "labels.extend(x=y)", ([], [], False)),
    ("local", "labels.insert(0, 1)", ([], [], False)),
    ("local", "labels.__iadd__([1])", ([], [], False)),
    ("local", "labels.x = 1", ([], [], False)),
    ("local", "@(labels := d)\ndef g(): pass", ([], [], True)),
    ("local", "def g(a=(labels := 1)): pass", ([], [], True)),
    ("local", "class C((labels := B)): pass", ([], [], True)),
    ("local", "lambda a=(labels := 1): a", ([], [], True)),
    ("local", "[x for x in y if (labels := x)]", ([], [], True)),
    ("local", "[[x for x in y if (labels := x)] for z in w]", ([], [], True)),
    ("local", "async for labels in y: pass", ([], [], True)),
    ("local", "async with a as labels: pass", ([], [], True)),
    ("local", "(a, (labels, b)) = x", ([], [], True)),
    ("local", "(a, (labels, b)) = (1, ([2], 3))", (["[2]"], [], False)),
    ("local", "def g():\n    for labels in y: pass", ([], [], False)),
    ("local", "try:\n    pass\nexcept* E as labels:\n    pass", ([], [], True)),
    ("local", "match x:\n    case C(x=labels): pass", ([], [], True)),
    ("module", "for labels in y: pass", ([], [], True)),
    ("module", "with a as labels: pass", ([], [], True)),
    ("module", "labels = [1]\nlabels.append(2)", (["[1]"], ["[2]"], False)),
    ("module", "from m import *", ([], [], True)),
    ("gen", "lambda: (yield 1)", False),
    ("gen", "(x for x in (yield))", True),
    ("gen", "[(yield x) for x in y]", False),
    ("gen", "([(yield x) for x in y] for z in w)", False),
    ("gen", "async def g():\n    await x\n    yield 1", False),
]


@pytest.mark.parametrize(("scope", "body", "expected"), FAIL_CLOSED_CASES)
def test_req308_bindings_fail_closed(scope: str, body: str, expected: object) -> None:
    if scope == "module":
        got = module_bindings(ast.parse(body), "labels")
    else:
        func = ast.parse("async def f():\n" + textwrap.indent(body, "    ") + "\n").body[0]
        assert isinstance(func, ast.AsyncFunctionDef)
        if scope == "gen":
            assert is_generator(func) is expected
            return
        got = local_bindings(func, "labels")
    assert (
        [ast.unparse(e) for e in got.assigned],
        [ast.unparse(e) for e in got.mutated],
        got.opaque,
    ) == expected
