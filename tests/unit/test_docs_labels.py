"""The page check rejects missing entries and stale rows (ADR-0058)."""

from __future__ import annotations

import ast
import re
import sys
import textwrap
from pathlib import Path

import pytest

from tests.docs_labels import (
    LABEL_COLUMNS,
    KnownSites,
    Scan,
    check_page,
    is_generator,
    local_bindings,
    module_bindings,
    parse_tables,
    scan_dir,
    scan_text,
    spans,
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


CLI_SITES: KnownSites = {
    ("cli", "cmd_ask"): (
        ("role:", "answer:human", "answer:system"),
        "the label of the answerer comes from a dict and, for a triage role, an f-string",
    ),
}

STAND_INS = [
    pytest.param(
        "def f(db, t):\n    label_add(db, t, 'parked')\n",
        {"parked": "standin:2"},
        {},
        [],
        id="constant-with-file-and-line",
    ),
    pytest.param(
        "def f(db, t, r):\n    label_add(db, t, f'role:{r}')\n",
        {"role:": "standin:2"},
        {},
        [],
        id="f-string-prefix",
    ),
    pytest.param(
        "def f(db, c):\n    lbls = ['a']\n    lbls.append(f'change:{c}')\n"
        "    return bd_create(db, 't', 'd', lbls)\n",
        {"a": "standin:4", "change:": "standin:4"},
        {},
        [],
        id="local-list-with-append",
    ),
    pytest.param(
        "def f(db):\n    return bd_create(db, 't', 'd', other.labels())\n",
        {},
        {},
        ["standin:2: cannot resolve labels of bd_create"],
        id="call-of-another-module",
    ),
    pytest.param(
        "def f(db, a, b, c):\n    dep_add(a, b, c)\n    dep_add(a, b, c, 'related')\n",
        {},
        {"blocks": "standin:2", "related": "standin:3"},
        [],
        id="dependency-without-type-is-blocks",
    ),
    pytest.param(
        "def f(db, t, lb):\n    def g():\n        lb = ['parked']\n    label_add(db, t, lb)\n",
        {},
        {},
        ["standin:4: cannot resolve labels of label_add"],
        id="nested-assignment-does-not-leak",
    ),
    pytest.param(
        "def f(db, s):\n    labels = ['a']\n    def g():\n        def h():\n"
        "            nonlocal labels\n            labels = s\n        h()\n    g()\n"
        "    bd_create(db, 't', 'd', labels)\n",
        {"a": "standin:9"},
        {},
        ["standin:9: cannot resolve labels of bd_create"],
        id="nonlocal-rebind-two-levels-deep",
    ),
    pytest.param(
        "def h():\n    def g():\n        return ['parked']\n    return []\n"
        "def f(db, t):\n    label_add(db, t, h())\n",
        {},
        {},
        [],
        id="nested-return-does-not-leak",
    ),
    pytest.param(
        "OTHER = EXTRA_LABEL = 'parked'\ndef f(db, t):\n    label_add(db, t, EXTRA_LABEL)\n",
        {"parked": "standin:1"},
        {},
        [],
        id="chained-module-assignment",
    ),
    pytest.param(
        "def f(db, supplied):\n    supplied.append('parked')\n"
        "    bd_create(db, 't', 'd', supplied)\n",
        {"parked": "standin:3"},
        {},
        ["standin:3: cannot resolve labels of bd_create"],
        id="mutated-parameter-list",
    ),
    pytest.param(
        "def f(db, kwargs):\n    bd_create(db, 't', 'd', **kwargs)\n",
        {},
        {},
        ["standin:2: cannot resolve labels of bd_create"],
        id="keyword-unpacking",
    ),
    pytest.param(
        "def f(db, args):\n    bd_create(db, *args)\n",
        {},
        {},
        ["standin:2: cannot resolve labels of bd_create"],
        id="starred-positional",
    ),
    pytest.param(
        "def f(db, t):\n    label_add(db, t, *['parked'])\n",
        {"parked": "standin:2"},
        {},
        [],
        id="literal-unpacking",
    ),
    pytest.param(
        "def f(db, kw):\n    bd_create(db, 't', 'd', lbls=['x'], **kw)\n",
        {"x": "standin:2"},
        {},
        [],
        id="explicit-keyword-beside-unpacking",
    ),
    pytest.param(
        "def f(db, a, rest):\n    dep_add(a, *rest)\n",
        {},
        {},
        ["standin:2: cannot resolve labels of dep_add"],
        id="dependency-type-from-unpacking",
    ),
    pytest.param(
        "BASE = ['known']\ndef f(db, supplied):\n    BASE.extend(supplied)\n"
        "    bd_create(db, 't', 'd', BASE)\n",
        {"known": "standin:4"},
        {},
        ["standin:4: cannot resolve labels of bd_create"],
        id="mutated-module-constant",
    ),
    pytest.param(
        "def f(db, supplied):\n    supplied = [*supplied, 'parked']\n"
        "    bd_create(db, 't', 'd', supplied)\n",
        {"parked": "standin:3"},
        {},
        ["standin:3: cannot resolve labels of bd_create"],
        id="rebound-parameter",
    ),
    pytest.param(
        "def f(db):\n    lbls = ['a']\n    lbls = [*lbls, 'b']\n    bd_create(db, 't', 'd', lbls)\n",
        {"a": "standin:4", "b": "standin:4"},
        {},
        [],
        id="self-built-list",
    ),
    pytest.param(
        "BASE = ['known']\ndef f(db):\n    BASE.extend(BASE)\n    bd_create(db, 't', 'd', BASE)\n",
        {"known": "standin:4"},
        {},
        [],
        id="self-mutation-of-constant",
    ),
    pytest.param(
        "labels = ['known']\n"
        "f = lambda db, supplied: ((labels := supplied), bd_create(db, 't', 'd', labels))\n",
        {},
        {},
        ["standin:2: cannot resolve labels of bd_create"],
        id="lambda-walrus-rebinds-module-labels",
    ),
    pytest.param(
        "labels = ['known']\n"
        "f = lambda db, supplied: (labels.extend(supplied), bd_create(db, 't', 'd', labels))\n",
        {"known": "standin:2"},
        {},
        ["standin:2: cannot resolve labels of bd_create"],
        id="lambda-extend-mutates-module-labels",
    ),
    pytest.param(
        "labels = ['known']\ndef g(x):\n    labels.append(x)\n"
        "def f(db):\n    bd_create(db, 't', 'd', labels)\n",
        {"known": "standin:5"},
        {},
        ["standin:5: cannot resolve labels of bd_create"],
        id="closure-append-of-unknown-fails-closed",
    ),
    pytest.param(
        "labels = ['known']\ndef g(x):\n    labels.append('parked')\n"
        "def f(db):\n    bd_create(db, 't', 'd', labels)\n",
        {"known": "standin:5", "parked": "standin:5"},
        {},
        ["standin:5: cannot resolve labels of bd_create"],
        id="closure-append-keeps-resolvable-values",
    ),
    pytest.param(
        "labels = ['known']\ngs = [lambda x: labels.append(x) for _ in rows]\n"
        "def f(db):\n    bd_create(db, 't', 'd', labels)\n",
        {"known": "standin:4"},
        {},
        ["standin:4: cannot resolve labels of bd_create"],
        id="closure-lambda-in-module-comprehension",
    ),
    pytest.param(
        "labels = ['known']\ndef f(db):\n    gs = [lambda x: labels.append(x) for _ in rows]\n"
        "    bd_create(db, 't', 'd', labels)\n",
        {"known": "standin:4"},
        {},
        ["standin:4: cannot resolve labels of bd_create"],
        id="closure-lambda-in-local-comprehension",
    ),
    pytest.param(
        "labels = ['known']\n"
        "g = lambda supplied: labels.extend(['parked', supplied])\n"
        "def f(db):\n    bd_create(db, 't', 'd', labels)\n",
        {"known": "standin:4", "parked": "standin:4"},
        {},
        ["standin:4: cannot resolve labels of bd_create"],
        id="closure-lambda-keeps-resolvable-siblings",
    ),
    pytest.param(
        "x = 'other'\nlabels = ['known']\ndef g():\n    def h():\n        x = 'parked'\n"
        "        labels.append(x)\ndef f(db):\n    bd_create(db, 't', 'd', labels)\n",
        {"known": "standin:8", "parked": "standin:8"},
        {},
        ["standin:8: cannot resolve labels of bd_create"],
        id="closure-append-resolves-in-its-own-scope",
    ),
    pytest.param(
        "labels = ['known']\n"
        "f = lambda db, s: ([labels := s for _ in s], bd_create(db, 't', 'd', labels))\n",
        {},
        {},
        ["standin:2: cannot resolve labels of bd_create"],
        id="comprehension-walrus-in-lambda",
    ),
    pytest.param(
        "def f(db, flag):\n    bd_create(db, 't', 'd', ['known'] if flag else ['other'])\n",
        {},
        {},
        ["standin:2: cannot resolve labels of bd_create"],
        id="conditional-expression-is-unresolved",
    ),
    pytest.param(
        "def f(db):\n    a = b\n    b = a\n    bd_create(db, 't', 'd', a)\n",
        {},
        {},
        ["standin:4: cannot resolve labels of bd_create"],
        id="indirect-alias-cycle",
    ),
    pytest.param(
        "supplied = ['known']\nasync def f(db, supplied):\n    bd_create(db, 't', 'd', supplied)\n",
        {},
        {},
        ["standin:3: cannot resolve labels of bd_create"],
        id="async-parameter-shadows-constant",
    ),
    pytest.param(
        "def f(db):\n    bd_create(db, 't', 'd', **{'lbls': ['known'], 'lbls': ['other']})\n",
        {"other": "standin:2"},
        {},
        [],
        id="duplicate-keyword-last-wins",
    ),
    pytest.param(
        "def f(db, a, b):\n    dep_add(a, b, **{'dep_type': 'x', 'dep_type': 'related'})\n",
        {},
        {"related": "standin:2"},
        [],
        id="duplicate-dependency-keyword-last-wins",
    ),
    pytest.param(
        "def labels():\n    return ['known']\n"
        "def f(db, labels):\n    bd_create(db, 't', 'd', labels())\n",
        {},
        {},
        ["standin:4: cannot resolve labels of bd_create"],
        id="parameter-shadows-function",
    ),
    pytest.param(
        "A_LABEL, B_LABEL = ('a', 'b')\n",
        {"a": "standin:1", "b": "standin:1"},
        {},
        [],
        id="module-literal-unpacking",
    ),
    pytest.param(
        "A_LABEL, B_LABEL = load()\n",
        {},
        {},
        [
            "standin:1: cannot resolve labels of A_LABEL",
            "standin:1: cannot resolve labels of B_LABEL",
        ],
        id="module-unresolved-unpacking",
    ),
    pytest.param(
        "labels = ['known']\ndef f(db):\n    from other import labels\n"
        "    bd_create(db, 't', 'd', labels)\n",
        {},
        {},
        ["standin:4: cannot resolve labels of bd_create"],
        id="import-shadows-module-constant",
    ),
    pytest.param(
        "labels = ['known']\ndef f(db):\n    def labels():\n        return ['known']\n"
        "    bd_create(db, 't', 'd', labels)\n",
        {},
        {},
        ["standin:5: cannot resolve labels of bd_create"],
        id="local-def-shadows-module-constant",
    ),
    pytest.param(
        "labels = ['known']\ndef f(db, rows):\n    for labels in rows:\n"
        "        bd_create(db, 't', 'd', labels)\n",
        {},
        {},
        ["standin:4: cannot resolve labels of bd_create"],
        id="loop-target-shadows-module-constant",
    ),
    pytest.param(
        "def frozenset(values):\n    return ['undocumented']\n"
        "def f(db):\n    bd_create(db, 't', 'd', frozenset({'known'}))\n",
        {"undocumented": "standin:4"},
        {},
        [],
        id="module-function-shadows-constructor",
    ),
    pytest.param(
        "def f(db, frozenset):\n    bd_create(db, 't', 'd', frozenset({'known'}))\n",
        {},
        {},
        ["standin:2: cannot resolve labels of bd_create"],
        id="parameter-shadows-constructor",
    ),
    pytest.param(
        "def labels():\n    yield 'undocumented'\n"
        "def f(db):\n    bd_create(db, 't', 'd', labels())\n",
        {},
        {},
        ["standin:4: cannot resolve labels of bd_create"],
        id="generator-helper",
    ),
    pytest.param(
        "def helper():\n    pass\ndef f(db):\n    bd_create(db, 't', 'd', helper())\n",
        {},
        {},
        ["standin:4: cannot resolve labels of bd_create"],
        id="helper-without-return",
    ),
    pytest.param(
        "BASE = ['known']\ndef g():\n    global BASE\n    BASE = ['x']\n"
        "def f(db):\n    bd_create(db, 't', 'd', BASE)\n",
        {},
        {},
        ["standin:6: cannot resolve labels of bd_create"],
        id="constant-written-by-global",
    ),
    pytest.param(
        "labels = ['known']\nf = lambda labels: bd_create(db, 't', 'd', labels)\n",
        {},
        {},
        ["standin:2: cannot resolve labels of bd_create"],
        id="module-lambda-parameter-shadows-constant",
    ),
    pytest.param(
        "labels = ['known']\nrows = [bd_create(db, 't', 'd', labels) for labels in supplied]\n",
        {},
        {},
        ["standin:2: cannot resolve labels of bd_create"],
        id="module-comprehension-target-shadows-constant",
    ),
    pytest.param(
        "frozenset = make()\nbd_create(db, 't', 'd', frozenset({'known'}))\n",
        {},
        {},
        ["standin:2: cannot resolve labels of bd_create"],
        id="module-shadowed-constructor",
    ),
    pytest.param(
        "labels = ['known']\nclass C:\n    labels = supplied\n"
        "    bd_create(db, 't', 'd', labels)\n",
        {},
        {},
        ["standin:4: cannot resolve labels of bd_create"],
        id="class-body-name-shadows-constant",
    ),
    pytest.param(
        "def labels():\n    return ['known']\nfrom other import *\n"
        "def f(db):\n    bd_create(db, 't', 'd', labels())\n",
        {},
        {},
        ["standin:5: cannot resolve labels of bd_create"],
        id="wildcard-import-shadows-helper",
    ),
    pytest.param(
        "APPROVAL_DEFAULTS = {'labels': ['known'], **supplied}\n",
        {"known": "config:1"},
        {},
        ["config:1: cannot resolve labels of APPROVAL_DEFAULTS"],
        id="approval-defaults-dict-expansion",
    ),
    pytest.param(
        "APPROVAL_DEFAULTS = load()\n",
        {},
        {},
        ["config:1: cannot resolve labels of APPROVAL_DEFAULTS"],
        id="approval-defaults-opaque-assignment",
    ),
    pytest.param(
        "def f(db):\n    bd_create(db, 't', 'd', list(*['ab']))\n",
        {},
        {},
        ["standin:2: cannot resolve labels of bd_create"],
        id="starred-constructor-argument",
    ),
    pytest.param(
        "def f(db, args):\n    bd_create(db, *args, lbls=['known'])\n",
        {},
        {},
        ["standin:2: cannot resolve labels of bd_create"],
        id="starred-positional-beside-keyword",
    ),
    pytest.param(
        "def f(db, kw):\n    bd_create(db, 't', 'd', **kw, **{'lbls': ['known']})\n",
        {},
        {},
        ["standin:2: cannot resolve labels of bd_create"],
        id="keyword-unpacking-before-literal-mapping",
    ),
    pytest.param(
        "def f(db, a, args):\n    dep_add(a, *args, dep_type='related')\n",
        {},
        {},
        ["standin:2: cannot resolve labels of dep_add"],
        id="dependency-starred-beside-keyword",
    ),
    pytest.param(
        "def f(db, a, b, kw):\n    dep_add(a, b, **kw, **{'dep_type': 'related'})\n",
        {},
        {},
        ["standin:2: cannot resolve labels of dep_add"],
        id="dependency-unpacking-before-literal-mapping",
    ),
    pytest.param(
        "def outer(db, supplied):\n    def inner(x=bd_create(db, 't', 'd', supplied)):\n"
        "        supplied = ['known']\n",
        {},
        {},
        ["standin:2: cannot resolve labels of bd_create"],
        id="default-runs-in-enclosing-scope",
    ),
    pytest.param(
        "OPEN = ['known']\n\ndef f(db, x=bd_create(db, 't', 'd', OPEN)):\n    pass\n",
        {"known": "standin:3"},
        {},
        [],
        id="module-constant-in-function-default",
    ),
    pytest.param(
        "OPEN = ['known']\n\ndef f(db, items):\n"
        "    return [OPEN for OPEN in bd_create(db, 't', 'd', OPEN)]\n",
        {"known": "standin:4"},
        {},
        [],
        id="comprehension-first-iterable-in-enclosing-scope",
    ),
    pytest.param(
        "def f(db, a, b, c, suffix):\n    dep_add(a, b, c, f'related:{suffix}')\n",
        {},
        {},
        ["standin:2: cannot resolve labels of dep_add"],
        id="dependency-f-string",
    ),
    pytest.param(
        "def f(db, a, b, c):\n    dep_add(a, b, c, ['related'])\n",
        {},
        {},
        ["standin:2: cannot resolve labels of dep_add"],
        id="dependency-collection",
    ),
]


KNOWN_SITE = pytest.param(
    "def cmd_ask(db, t, lbl):\n    label_add(db, t, ['question', lbl, 'probe'])\n",
    {
        "question": "cli:2",
        "probe": "cli:2",
        "role:": "cli:2",
        "answer:human": "cli:2",
        "answer:system": "cli:2",
    },
    {},
    [],
    id="known-site-keeps-resolved-literals",
)


STARRED_SITE = pytest.param(
    "def cmd_ask(db, t):\n    label_add(db, t, ['question', *'xy', 'probe'])\n",
    {
        "question": "cli:2",
        "probe": "cli:2",
        "role:": "cli:2",
        "answer:human": "cli:2",
        "answer:system": "cli:2",
    },
    {},
    [],
    id="known-site-keeps-literals-beside-unresolved-star",
)


@pytest.mark.parametrize(
    ("source", "labels", "deps", "errors"), [*STAND_INS, KNOWN_SITE, STARRED_SITE]
)
def test_req308_scan(
    tmp_path: Path,
    source: str,
    labels: dict[str, str],
    deps: dict[str, str],
    errors: list[str],
) -> None:
    module = "cli" if "cmd_ask" in source else "config" if "APPROVAL" in source else "standin"
    (tmp_path / f"{module}.py").write_text(source, encoding="utf-8")
    scan = scan_dir(tmp_path, CLI_SITES)
    assert scan.labels == labels
    assert scan.deps == deps
    assert scan.errors() == errors


def _e(n: int, c: str) -> str:
    return f"standin:{n}: cannot resolve labels of {c}"


_NONE: dict[str, str] = {}
_PRE = "bd_create(db, 't', 'd', "

FAIL_CLOSED = [
    pytest.param(
        f"def f(db, a):\n    {_PRE}a or ['x'])\n", _NONE, [_e(2, "bd_create")], None, id="boolop"
    ),
    pytest.param(
        f"def f(db, other):\n    {_PRE}['a'] + other)\n",
        _NONE,
        [_e(2, "bd_create")],
        None,
        id="binop",
    ),
    pytest.param(
        "LABELS = ['a', 'b']\ndef f(db, t):\n    label_add(db, t, LABELS[0])\n",
        {"a": "standin:1", "b": "standin:1"},
        [_e(3, "label_add")],
        None,
        id="subscript",
    ),
    pytest.param(
        f"class C:\n    def f(self, db):\n        {_PRE}self.labels)\n",
        _NONE,
        [_e(3, "bd_create")],
        None,
        id="attribute",
    ),
    pytest.param(
        f"def f(db, y):\n    {_PRE}[x for x in y])\n",
        _NONE,
        [_e(2, "bd_create")],
        None,
        id="comprehension",
    ),
    pytest.param(
        f"async def f(db, g):\n    {_PRE}await g())\n",
        _NONE,
        [_e(2, "bd_create")],
        None,
        id="await",
    ),
    pytest.param(
        f"def h(x=None):\n    return ['a']\ndef f(db):\n    {_PRE}h(x=1))\n",
        {"a": "standin:4"},
        [],
        None,
        id="helper-with-keywords",
    ),
    pytest.param(
        f"@deco\ndef h():\n    return ['a']\ndef f(db):\n    {_PRE}h())\n",
        _NONE,
        [_e(5, "bd_create")],
        None,
        id="decorated-helper",
    ),
    pytest.param(
        f"def h(n):\n    return h(n - 1)\ndef f(db):\n    {_PRE}h(1))\n",
        _NONE,
        [_e(4, "bd_create")],
        None,
        id="self-recursion",
    ),
    pytest.param(
        f"def f(db):\n    g = lambda: ['a']\n    {_PRE}g())\n",
        _NONE,
        [_e(3, "bd_create")],
        None,
        id="lambda-called",
    ),
    pytest.param(
        f"def h():\n    return k()\ndef k():\n    return h()\ndef f(db):\n    {_PRE}h())\n",
        _NONE,
        [_e(6, "bd_create")],
        None,
        id="mutual-recursion",
    ),
    pytest.param(
        f"def f(db):\n    a = b\n    b = c\n    c = a\n    {_PRE}a)\n",
        _NONE,
        [_e(5, "bd_create")],
        None,
        id="alias-cycle-three",
    ),
    pytest.param(
        f"def f(db):\n    class K:\n        labels = ['x']\n    {_PRE}labels)\n",
        _NONE,
        [_e(4, "bd_create")],
        None,
        id="nested-class-body",
    ),
    pytest.param(
        "def f(db, s):\n    labels = ['a']\n    def g():\n        nonlocal labels\n"
        f"        labels = s\n    g()\n    {_PRE}labels)\n",
        {"a": "standin:7"},
        [_e(7, "bd_create")],
        None,
        id="nonlocal-rebind",
    ),
    pytest.param(
        f"def f(db):\n    labels = ['a']\n    del labels\n    {_PRE}labels)\n",
        {"a": "standin:4"},
        [_e(4, "bd_create")],
        None,
        id="del-in-site",
    ),
    pytest.param(
        "LABELS = ['a']\ntry:\n    import x\nexcept ImportError:\n    LABELS = other()\n"
        f"def f(db):\n    {_PRE}LABELS)\n",
        {"a": "standin:1"},
        [_e(5, "LABELS"), _e(7, "bd_create")],
        None,
        id="module-try-rebind",
    ),
    pytest.param(
        "def f(db, t, x):\n    label_add(db, t, lb=x)\n",
        _NONE,
        [_e(2, "label_add")],
        None,
        id="label-keyword-only",
    ),
    pytest.param(
        "def f(db, t):\n    label_add(db, t, lb='parked')\n",
        {"parked": "standin:2"},
        [],
        None,
        id="label-keyword-constant",
    ),
    pytest.param(
        "def f(db, x):\n    create_child(db, 't', 'd', **{'lbls': x})\n",
        _NONE,
        [_e(2, "create_child")],
        None,
        id="starstar-dict-name",
    ),
    pytest.param(
        "def f(a, b, k):\n    dep_add(a, b, 'c', dep_type=k)\n",
        _NONE,
        [_e(2, "dep_add")],
        None,
        id="dep-type-not-constant",
    ),
    pytest.param(
        f"def f(db, x):\n    {_PRE}x)\ndef g(db, x):\n    {_PRE}x)\n",
        {"a": "standin:2"},
        [_e(4, "bd_create")],
        {("standin", "f"): (("a",), "stand-in reason")},
        id="known-site-other-function",
    ),
]


@pytest.mark.parametrize(("source", "labels", "errors", "sites"), FAIL_CLOSED)
def test_req308_scan_fail_closed(
    source: str,
    labels: dict[str, str],
    errors: list[str],
    sites: KnownSites | None,
) -> None:
    scan = scan_text(source, "standin", sites or {})
    assert scan.labels == labels
    assert scan.deps == {}
    assert scan.errors() == errors


ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "docs" / "reference" / "labels.md"
CODE = ROOT / "src" / "beads_orch"

_BATCH = "the `batch:` labels are written only through candidates._add_label"
# (module, function) -> (labels or prefixes, reason); explicit, no wildcard (ADR-0058 Decision 8).
KNOWN_SITES: KnownSites = {
    ("debt", "file_findings"): (
        ("openspec-candidate", "gate-debt", "role:"),
        "the labels are the detector's name, plus openspec-candidate or a role",
    ),
    ("agents", "restore_ticket"): (
        ("role:", "awaiting-review", "needs-human", "ready-to-merge", "awaiting-repo"),
        "puts back the guarded labels an agent changed; configured approval labels join them",
    ),
    ("beads", "create_child"): (
        ("role:", "review", "change:"),
        "the labels are the caller's list: a role, `review` and the change label",
    ),
    ("candidates", "<module>"): (("batch:",), "_BATCH_LABEL is the regex of a batch label"),
    ("candidates", "_add_label"): (("batch:",), _BATCH),
    ("candidates", "_remove_label"): (
        ("role:", "backlog", "batch:"),
        "triage removes the role and backlog labels of a design-sized ticket",
    ),
    ("candidates", "_apply_batch"): (("batch:",), "removes the batch labels of other batches"),
    ("candidates", "_stale"): (("batch:",), "removes the batch labels of candidates left out"),
    ("questions", "ask"): (
        ("question", "role:", "answer:human", "answer:system"),
        "the answerer picks a role label or an answer label out of a fixed dict",
    ),
    ("decisions", "create"): (
        ("decision", "area:", "change:"),
        "the labels are `decision`, one `area:<name>` per area and the writing ticket's change",
    ),
    ("kinds", "_drop_inherited_labels"): (
        (
            "needs-human",
            "awaiting-review",
            "ready-to-merge",
            "awaiting-repo",
            "role:",
        ),
        "removes the hold labels and a replan's `role:replan` that bd copied from the parent",
    ),
    ("kinds", "_process_work"): (("change:",), "the children carry the change label of the ticket"),
    ("kinds", "_fx_request_review"): (("change:",), "the review carries the change label"),
    ("kinds", "_process_meta_run"): (("change:",), "the label comes from specs.change_label"),
    ("pipeline", "_create_proposal"): (("change:",), "the change ticket's `change:<batch>`"),
    ("specs", "label_change"): (("change:",), "the caller passes a `change:<name>` label"),
    ("specs", "_fx_file_archive"): (("change:",), "the archive ticket gets the change label"),
    ("specs", "_fx_file_security_review"): (
        ("change:",),
        "the security review ticket gets the change label",
    ),
    ("specs", "_change_ticket"): (("change:",), "the change ticket gets `change:<name>`"),
    ("state", "add_pending_decision"): (("change:",), "the decision ticket joins the change"),
}

# Names a LABEL-named constant holds that are not Beads labels: module -> names.
NOT_BEADS_LABELS = {"util": ("gate", "agent", "files", "index")}  # util.RUN_LABELS

# Label row -> (Human may set, Human may remove), as read from the code (task 4.1).
PINNED_CELLS = {
    "awaiting-review": (
        "no, orch sets it when it creates the review",
        "no, orch removes it when the review ends",
    ),
    "needs-human": (
        "yes, to stop orch from picking the ticket up",
        "yes, to retry after you fixed the cause; a held merge also needs `orch approve`",
    ),
    "ready-to-merge": (
        "no, never a substitute for `orch approve`",
        "no, orch removes it when the merge is done",
    ),
    "awaiting-repo": (
        "no, orch sets it when it delegates",
        "no, orch removes it when the repo's epic is done",
    ),
    "role:<name>": (
        "yes, to route a ticket to a role",
        "yes, to take a ticket away from orch; not during an agent run, orch restores it",
    ),
}


def _label_rows() -> dict[str, list[str]]:
    tables = parse_tables(PAGE.read_text(encoding="utf-8"))
    rows: dict[str, list[str]] = {}
    for row in tables["Labels"][1]:
        for span in spans(row[0]):
            rows.setdefault(span, row)
    return rows


def test_req307_label_reference() -> None:
    tables = parse_tables(PAGE.read_text(encoding="utf-8"))
    assert tables["Labels"][0] == LABEL_COLUMNS
    assert set(tables) >= {"Labels", "Dependency types", "Ticket types"}
    assert tables["Dependency types"][0] == ["Type", "Meaning", "Created by", "What orch reads"]
    assert tables["Ticket types"][0] == ["Type", "Branch prefix", "What orch does differently"]
    for title in ("Dependency types", "Ticket types"):
        header, table_rows = tables[title]
        assert table_rows != [], title
        for table_row in table_rows:
            assert len(table_row) == len(header), (title, table_row)
    body = tables["Labels"][1]
    for row in body:
        assert len(row) == len(LABEL_COLUMNS), row
        assert len(spans(row[0])) >= 1, row
        for cell in row[-2:]:
            assert re.fullmatch(r"(yes|no)(, .+)?", cell), (row[0], cell)
    rows = _label_rows()
    assert "needs-human" in rows
    assert [r for r in body if "`change:<name>`" in r[0]] != []
    assert len([r for r in body if any(s.startswith("change:") for s in spans(r[0]))]) == 1
    meaning = rows["needs-human"][1]
    assert "orch sets it when a ticket needs a human" in meaning
    assert "orch skips the ticket" in meaning
    for label, cells in PINNED_CELLS.items():
        assert tuple(rows[label][-2:]) == cells, label
    text = PAGE.read_text(encoding="utf-8")
    assert "label:<n>" in text
    assert "hk:<n>" in text


def test_req308_labels_match_code() -> None:
    scan = scan_dir(CODE, KNOWN_SITES)
    # the platform modules (ADR-0168) are scanned under their own names, one folder below
    for file in sorted((CODE / "platform").glob("*.py")):
        scan_text(file.read_text(encoding="utf-8"), file.stem, KNOWN_SITES, scan)
    # the question labels are set by the question service, one folder below the scanned modules
    source = (CODE / "services" / "questions.py").read_text(encoding="utf-8")
    scan_text(source, "questions", KNOWN_SITES, scan)
    # the debt labels are set by the debt app module, one folder below the scanned modules
    source = (CODE / "app" / "debt.py").read_text(encoding="utf-8")
    scan_text(source, "debt", KNOWN_SITES, scan)
    # the architecture-review labels are set by the app-layer review module, one folder below
    source = (CODE / "app" / "archreview.py").read_text(encoding="utf-8")
    scan_text(source, "archreview", KNOWN_SITES, scan)
    for module, names in NOT_BEADS_LABELS.items():
        for name in names:
            assert scan.labels.pop(name, "").startswith(module + ":"), name
    assert check_page(scan, PAGE.read_text(encoding="utf-8")) == []
    assert scan.used_sites == set(KNOWN_SITES)
