"""Port boundaries: no module but beads.py calls `bd` (REQ-594); Vcs checks join as `CHECKS`."""

from __future__ import annotations

import ast
from collections.abc import Callable
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[2] / "src" / "beads_orch"
Finding = tuple[int, str]


def raw_bd_calls(module: str, source: str) -> list[Finding]:
    """Return (line, text) for every call of `bd` taken from beads, or of `beads.bd`."""
    if module == "beads_orch.adapters.beads.bd":
        return []
    tree = ast.parse(source)
    names: set[str] = set()  # local names bound to beads.bd
    mods: set[str] = set()  # local names bound to the beads module
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in (None, "beads", "beads_orch"):
            for a in node.names:
                if node.module == "beads" and a.name == "bd":
                    names.add(a.asname or a.name)
                if node.module != "beads" and a.name == "beads":
                    mods.add(a.asname or a.name)
        elif isinstance(node, ast.ImportFrom) and (node.module or "").endswith(".beads"):
            names.update(a.asname or a.name for a in node.names if a.name == "bd")
        elif isinstance(node, ast.Import):
            mods.update(
                a.asname
                for a in node.names
                if a.name == "beads_orch.adapters.beads.bd" and a.asname
            )
    found: list[Finding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if isinstance(f, ast.Name) and f.id in names:
            found.append((node.lineno, f"{f.id}(...)"))
        elif isinstance(f, ast.Attribute) and f.attr == "bd":
            base = ast.unparse(f.value)
            if base in mods or base in ("beads", "beads_orch.adapters.beads.bd"):
                found.append((node.lineno, f"{base}.bd(...)"))
    return found


GIT_ADAPTER = "beads_orch.adapters.git"  # a package (legacy-dissolution P2-7)


def _in_git_adapter(module: str) -> bool:
    return module == GIT_ADAPTER or module.startswith(GIT_ADAPTER + ".")


REF_WRITERS = ("update-ref", "commit-tree")
MOVERS = ("merge_into", "_move_branch")
VCS_CLASSES = ("GitVcs", "Vcs", "MemoryVcs")


def ref_writes(module: str, source: str) -> list[Finding]:
    """Return (line, text) for a ref-writing git verb passed to a call, or a mover def/import."""
    if _in_git_adapter(module):
        return []
    tree = ast.parse(source)
    methods = {
        id(item)
        for c in ast.walk(tree)
        if isinstance(c, ast.ClassDef) and c.name in VCS_CLASSES
        for item in c.body
    }  # only a method of the Vcs port or its implementations is the mover itself
    found: list[Finding] = []
    seen: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for arg in [*node.args, *(k.value for k in node.keywords)]:
                for sub in ast.walk(arg):  # also inside lists, tuples and starred arguments
                    if (
                        isinstance(sub, ast.Constant)
                        and sub.value in REF_WRITERS
                        and id(sub) not in seen
                    ):
                        seen.add(id(sub))
                        found.append((sub.lineno, f"git {sub.value}"))
        elif (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name in MOVERS
            and id(node) not in methods
        ):
            found.append((node.lineno, f"def {node.name}"))
        elif isinstance(node, ast.ImportFrom):
            found += [(node.lineno, f"import {a.name}") for a in node.names if a.name in MOVERS]
    return found


#: Every check maps (module name, source) to findings.
CHECKS: dict[str, Callable[[str, str], list[Finding]]] = {
    "tracker-bd": raw_bd_calls,
    "vcs-refs": ref_writes,
}


def tree_findings(check: Callable[[str, str], list[Finding]], root: Path = SOURCE) -> list[str]:
    out = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root.parent).with_suffix("")
        module = ".".join(rel.parts)
        out += [
            f"{module}:{line}: {text}"
            for line, text in check(module, path.read_text(encoding="utf-8"))
        ]
    return out


@pytest.mark.parametrize(
    "source",
    [
        "from .beads import bd\ndef f():\n    bd(db, 'reopen', tid)\n",
        "from .beads import bd as raw\ndef f():\n    raw(db, 'reopen', tid)\n",
        "from . import beads\ndef f():\n    beads.bd(db, 'reopen', tid)\n",
        "from . import beads as b\ndef f():\n    b.bd(db, 'reopen', tid)\n",
        "import beads_orch.beads\ndef f():\n    beads_orch.adapters.beads.bd.bd(db, 'x')\n",
    ],
    ids=["from-import", "alias", "attribute", "aliased-module", "dotted"],
)
def test_req594_raw_bd_call_found(source):
    found = raw_bd_calls("beads_orch.app.agents", source)
    assert [line for line, _ in found] == [3]
    assert raw_bd_calls("beads_orch.adapters.beads.bd", source) == []


def test_req594_unrelated_bd_names_pass():
    source = "def bd(x):\n    return x\nbd(1)\nother.bd(2)\n"
    assert raw_bd_calls("beads_orch.app.cli.common", source) == []


@pytest.mark.parametrize("name", sorted(CHECKS))
def test_req594_tree_clean(name):
    assert tree_findings(CHECKS[name]) == []


def test_req594_recover_claim_argv_and_failure(monkeypatch, tmp_path):
    from beads_orch.adapters.beads import tracker

    calls = []

    def fake_bd(db, *args, **kw):
        calls.append((args, kw))
        return None

    monkeypatch.setattr("beads_orch.adapters.beads.bd.bd", fake_bd)
    tracker("db").recover_claim("t-1")
    assert calls == [(("update", "t-1", "--status", "open", "--assignee", ""), {"check": False})]


@pytest.mark.parametrize(
    "source",
    [
        "from .beads import bd as run\ndef f():\n    run(db, 'x')\n",
        "import beads_orch.adapters.beads.bd as b\ndef f():\n    b.bd(db, 'x')\n",
        "from . import beads\ndef outer():\n    def inner():\n        beads.bd(db, 'x')\n",
        "from . import beads\nclass K:\n    def m(self):\n        return beads.bd(db, 'x')\n",
    ],
    ids=["alias", "import-as", "nested-function", "method"],
)
def test_req594_edge_forms_found_with_line(source):
    found = raw_bd_calls("beads_orch.other", source)
    assert len(found) == 1
    assert found[0][0] == source.count("\n", 0, source.index("(db")) + 1


def test_req594_findings_carry_module_and_line(tmp_path):
    root = tmp_path / "beads_orch"
    root.mkdir()
    (root / "bad.py").write_text("from .beads import bd\n\nbd(1)\n")
    (root / "ok.py").write_text("def bd(x):\n    return x\n\nbd(1)\n")
    assert tree_findings(raw_bd_calls, root) == ["beads_orch.bad:3: bd(...)"]


@pytest.mark.parametrize(
    "source",
    [
        "def f():\n    git('update-ref', 'refs/heads/x', new, old, cwd=rp)\n",
        "def f():\n    git('commit-tree', tree, '-p', old)\n",
        "from .gitops import merge_into\n",
        "def _move_branch(db):\n    pass\n",
        "def f():\n    sh(['git', 'update-ref', 'refs/heads/x', n, o], cwd=rp)\n",
        "def f():\n    git(*('commit-tree', t))\n",
        "class Foo:\n    def merge_into(self):\n        pass\n",
    ],
    ids=[
        "update-ref",
        "commit-tree",
        "import-merge-into",
        "def-move-branch",
        "sh-list",
        "starred-tuple",
        "other-class-method",
    ],
)
def test_req596_ref_write_outside_adapter(source):
    found = ref_writes("beads_orch.app.gitops", source)
    assert len(found) == 1
    assert found[0][0] == (2 if source.startswith(("def f", "class")) else 1)
    assert ref_writes(GIT_ADAPTER, source) == []


def test_req596_findings_carry_module_and_line(tmp_path):
    root = tmp_path / "beads_orch"
    root.mkdir()
    (root / "bad.py").write_text("x = 1\ngit('update-ref', 'r')\n")
    assert tree_findings(ref_writes, root) == ["beads_orch.bad:2: git update-ref"]


def test_req596_tree_clean():
    assert tree_findings(ref_writes) == []


def test_req596_starred_list_literal_found():
    """`git(*["commit-tree", ...])` hides the verb in a starred list: found."""
    found = ref_writes("beads_orch.app.gitops", "def f():\n    git(*['commit-tree', t, '-p', o])\n")
    assert found == [(2, "git commit-tree")]


@pytest.mark.parametrize(
    "source",
    [
        "VERB = 'update-ref'\ndef f():\n    git(VERB, 'refs/heads/x', n, o)\n",
        "ARGS = ['update-ref', 'refs/heads/x']\ndef f():\n    git(*ARGS)\n",
    ],
    ids=["constant", "list-constant"],
)
def test_req596_verb_in_module_constant_is_a_known_limitation(source):
    """KNOWN LIMITATION: `ref_writes` looks at the arguments of calls only, so a verb that sits in
    a module-level constant or list is not found there. `test_req596_verb_literal_only_in_adapter`
    closes that gap for the real tree by forbidding the verb string outside the adapter."""
    assert ref_writes("beads_orch.app.gitops", source) == []


def test_req596_verb_literal_only_in_adapter():
    """No module but the adapter holds the exact string `update-ref` or `commit-tree`."""
    found = []
    for path in sorted(SOURCE.rglob("*.py")):
        module = ".".join(path.relative_to(SOURCE.parent).with_suffix("").parts)
        if _in_git_adapter(module):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and node.value in REF_WRITERS:
                found.append(f"{module}:{node.lineno}: {node.value}")
    assert found == []
