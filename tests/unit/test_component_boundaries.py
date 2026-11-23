"""Component map and cross-component imports (ADR-0175 Decision 6, REQ-745, REQ-746).

The checks are functions over a source root and a map, so the scenarios run against modules
written to tmp_path. Nothing imports the modules it checks: `ast` only.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Mapping
from pathlib import Path

import pytest

from tests import components as real
from tests.components import Component, component_marks, matches
from tests.importgraph import modules_of, resolve_imports

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "beads_orch"
DOC = ROOT / "docs" / "architecture-target.md"
FOUNDATION_LAYERS = ("beads_orch.core", "beads_orch.ports")


def component_names(components: Mapping[str, Component], module: str) -> list[str]:
    return [n for n, c in components.items() if any(matches(e, module) for e in c.modules)]


def contract_of(components: Mapping[str, Component], module: str) -> bool:
    return any(matches(e, module) for c in components.values() for e in c.contract)


def membership_problems(root: Path, components: Mapping[str, Component]) -> list[str]:
    out = []
    for module in modules_of(root):
        names = component_names(components, module)
        if not names:
            out.append(f"{module} is in no component")
        elif len(names) > 1:
            out.append(f"{module} is in two components: {', '.join(names)}")
    return out


def contract_problems(root: Path, components: Mapping[str, Component]) -> list[str]:
    out = []
    for module in modules_of(root):
        if (
            module.startswith(tuple(f"{p}." for p in FOUNDATION_LAYERS))
            or module in FOUNDATION_LAYERS
        ):
            if not contract_of(components, module):
                out.append(f"{module} is a core or ports module but not a contract module")
    for name, component in components.items():
        for entry in component.contract:
            if not any(matches(e, entry) for e in component.modules):
                out.append(f"contract entry {entry} of {name} is not in its modules")
            if entry not in component.reasons and not entry.startswith(
                tuple(f"{p}." for p in FOUNDATION_LAYERS)
            ):
                out.append(f"contract entry {entry} of {name} has no reason")
    return out


def import_problems(root: Path, components: Mapping[str, Component]) -> list[str]:
    modules = modules_of(root)
    known = set(modules)
    out = []
    for path in sorted(root.rglob("*.py")):
        rel = [root.name, *path.relative_to(root).with_suffix("").parts]
        module = ".".join(rel[:-1] if rel[-1] == "__init__" else rel)
        mine = component_names(components, module)
        if len(mine) != 1:
            continue  # reported by membership_problems
        source = path.read_text(encoding="utf-8")
        for line, target in resolve_imports(module, modules[module], source, known):
            theirs = component_names(components, target)
            if len(theirs) != 1 or theirs == mine:
                continue
            if not contract_of(components, target):
                out.append(
                    f"{module}:{line} ({mine[0]}) imports {target} ({theirs[0]}), "
                    "which is not a contract module"
                )
    return out


def doc_rows(text: str) -> list[tuple[str, set[str], set[str]]]:
    """(component, modules, contract modules) per row of the table under `<!-- component-map -->`."""
    block = text.split("<!-- component-map -->")[1]
    rows: list[tuple[str, set[str], set[str]]] = []
    for line in block.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not line.startswith("|") or len(cells) < 3 or not cells[0].startswith("`"):
            if rows and not line.startswith("|"):
                break
            continue
        rows.append(
            (
                cells[0].strip("`"),
                set(re.findall(r"`([^`]+)`", cells[1])),
                set(re.findall(r"`([^`]+)`", cells[2])),
            )
        )
    return rows


def doc_problems(text: str, components: Mapping[str, Component]) -> list[str]:
    rows = doc_rows(text)
    out = []
    seen: set[str] = set()
    for name, _, _ in rows:
        if name in seen:
            out.append(f"component {name} has two rows on the page")
        seen.add(name)
    for name, modules, contract in rows:
        known = components.get(name)
        want = set(known.modules) if known else set()
        for entry in sorted(modules - want):
            owners = [n for n, c in components.items() if entry in c.modules]
            if owners:
                out.append(
                    f"{entry} is in {', '.join(owners)} in the map but in {name} on the page"
                )
            else:
                out.append(f"{entry} ({name}) is on the page but not in the map")
        for entry in sorted(contract - (set(known.contract) if known else set())):
            out.append(f"contract entry {entry} of {name} is only on the page")
    for name, component in components.items():
        listed = [r for r in rows if r[0] == name]
        modules = set().union(*(r[1] for r in listed))
        contract = set().union(*(r[2] for r in listed))
        for entry in sorted(set(component.modules) - modules):
            out.append(f"{entry} ({name}) is missing on the page")
        for entry in sorted(set(component.contract) - contract):
            out.append(f"contract entry {entry} of {name} is only in the map")
    return out


def contract_names(tree: ast.Module) -> list[str]:
    """The names of the module-level `pytestmark = pytest.mark.contract("x")` (single or list)."""
    names: list[str] = []
    for node in tree.body:
        if not (
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets)
        ):
            continue
        marks = node.value.elts if isinstance(node.value, (ast.List, ast.Tuple)) else [node.value]
        for mark in marks:
            if (
                isinstance(mark, ast.Call)
                and isinstance(mark.func, ast.Attribute)
                and mark.func.attr == "contract"
                and isinstance(mark.func.value, ast.Attribute)
                and mark.func.value.attr == "mark"
                and isinstance(mark.func.value.value, ast.Name)
                and mark.func.value.value.id == "pytest"
                and mark.args
                and isinstance(mark.args[0], ast.Constant)
                and isinstance(mark.args[0].value, str)
            ):
                names.append(mark.args[0].value)
    return names


def contract_markers(root: Path) -> dict[Path, list[str]]:
    out: dict[Path, list[str]] = {}
    for path in sorted(root.rglob("*.py")):
        names = contract_names(ast.parse(path.read_text(encoding="utf-8"), str(path)))
        if names:
            out[path.relative_to(root)] = names
    return out


def marker_problems(root: Path, components: Mapping[str, Component]) -> list[str]:
    return [
        f"{path} carries contract({name}), which is not a component of tests/components.py"
        for path, names in contract_markers(root).items()
        for name in names
        if name not in components
    ]


def home_problems(root: Path, components: Mapping[str, Component]) -> list[str]:
    """Modules of tests/integration and tests/e2e without exactly one known component home."""
    problems: list[str] = []
    for tier in ("integration", "e2e"):
        for path in sorted((root / "tests" / tier).rglob("test_*.py")):
            rel = path.relative_to(root).as_posix()
            marks = component_marks(ast.parse(path.read_text(encoding="utf-8"), str(path)))
            if not marks:
                problems.append(f"{rel} carries no component(<name>) marker")
            elif len(marks) > 1:
                problems.append(f"{rel} carries {len(marks)} component markers: {marks}")
            elif marks[0] is None:
                problems.append(f"{rel} carries component() with a non-literal name")
            elif marks[0] not in components:
                problems.append(f"{rel} carries component({marks[0]}), not a component")
    return problems


def module_violations(
    root: Path, components: Mapping[str, Component]
) -> dict[str, list[tuple[int, str, str, str]]]:
    """Per test module (path from `root`): (line, home, target, component) of each import of a
    non-contract module of another component. Modules without exactly one known home are skipped.
    """
    modules = modules_of(root / "src" / "beads_orch")
    known = set(modules)
    found: dict[str, list[tuple[int, str, str, str]]] = {}
    for tier in ("integration", "e2e"):
        for path in sorted((root / "tests" / tier).rglob("test_*.py")):
            source = path.read_text(encoding="utf-8")
            marks = component_marks(ast.parse(source, str(path)))
            if len(marks) != 1 or marks[0] not in components:
                continue  # reported by home_problems
            home = str(marks[0])
            for line, target in resolve_imports("tests", False, source, known):
                theirs = component_names(components, target)
                if len(theirs) == 1 and theirs[0] != home and not contract_of(components, target):
                    rel = path.relative_to(root).as_posix()
                    found.setdefault(rel, []).append((line, home, target, theirs[0]))
    return found


def import_debt_problems(
    root: Path, components: Mapping[str, Component], debt: Mapping[str, tuple[str, ...]]
) -> list[str]:
    """REQ-761: imports of non-contract modules of other components by integration/e2e tests."""
    violations = module_violations(root, components)
    out = []
    for rel, items in violations.items():
        for line, home, target, theirs in items:
            if target not in debt.get(rel, ()):
                out.append(
                    f"{rel}:{line} ({home}) imports {target} ({theirs}), "
                    "which is not a contract module"
                )
    for rel, targets in debt.items():
        occurring = {t for _, _, t, _ in violations.get(rel, [])}
        for target in targets:
            if target not in occurring:
                out.append(f"debt entry {rel} imports {target} no longer occurs")
    return out


def write(root: Path, files: Mapping[str, str]) -> Path:
    for rel, text in files.items():
        path = root / "beads_orch" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root / "beads_orch"


def small_map() -> dict[str, Component]:
    return {
        "core": Component(
            ("beads_orch", "beads_orch.core."),
            ("beads_orch", "beads_orch.core."),
            {"beads_orch": "the package root"},
        ),
        "git": Component(
            ("beads_orch.ports.vcs", "beads_orch.adapters.git"),
            ("beads_orch.ports.vcs",),
            {"beads_orch.ports.vcs": "the port"},
        ),
        "dispatch": Component(("beads_orch.app.loop",)),
    }


def test_req745_a_module_in_no_component_is_named(tmp_path):
    root = write(tmp_path, {"__init__.py": "", "app/loop.py": "", "app/extra.py": ""})
    problems = membership_problems(root, small_map())
    assert any("beads_orch.app.extra" in p and "no component" in p for p in problems)


def test_req745_a_module_in_two_components_is_named(tmp_path):
    root = write(tmp_path, {"__init__.py": "", "core/units.py": ""})
    two = small_map()
    two["dispatch"] = Component(("beads_orch.app.loop", "beads_orch.core.units"))
    problems = membership_problems(root, two)
    assert any("beads_orch.core.units" in p and "core" in p and "dispatch" in p for p in problems)


def test_req745_a_ports_module_that_is_not_contract_is_named(tmp_path):
    root = write(tmp_path, {"__init__.py": "", "ports/vcs.py": ""})
    broken = small_map()
    broken["git"] = Component(("beads_orch.ports.vcs",))
    problems = contract_problems(root, broken)
    assert any("beads_orch.ports.vcs" in p for p in problems)
    assert contract_problems(root, small_map()) == []


def test_req745_page_with_a_module_under_another_component_is_named():
    table = "\n".join(
        [
            "<!-- component-map -->",
            "| Component | Modules | Contract modules |",
            "|---|---|---|",
            "| `core` | `beads_orch`, `beads_orch.core.` | `beads_orch`, `beads_orch.core.` |",
            "| `git` | `beads_orch.adapters.git` | `beads_orch.ports.vcs` |",
            "| `dispatch` | `beads_orch.app.loop`, `beads_orch.ports.vcs` | |",
        ]
    )
    problems = doc_problems(table, small_map())
    assert any("beads_orch.ports.vcs" in p and "git" in p and "dispatch" in p for p in problems)


def test_req745_page_with_an_incorrect_duplicate_row_is_named():
    rows = ["| `b` | `beads_orch.x` | |", "| `a` | `beads_orch.x` | |", "| `b` | | |"]
    table = "\n".join(["<!-- component-map -->", "| C | M | K |", "|---|---|---|", *rows])
    problems = doc_problems(table, {"a": Component(("beads_orch.x",)), "b": Component(())})
    assert any("beads_orch.x" in p and "a" in p and "b" in p for p in problems)
    assert any("two rows" in p and "b" in p for p in problems)


@pytest.mark.parametrize("where", ["function", "type_checking"])
def test_req746_import_of_a_non_contract_module_is_named(tmp_path, where):
    body = {
        "function": "def f():\n    from ..adapters import git\n",
        "type_checking": (
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from ..adapters import git\n"
        ),
    }[where]
    root = write(
        tmp_path,
        {"__init__.py": "", "app/loop.py": body, "adapters/git.py": "", "adapters/__init__.py": ""},
    )
    components = small_map()
    components["core"] = Component(
        ("beads_orch", "beads_orch.core.", "beads_orch.adapters"), ("beads_orch",)
    )
    problems = import_problems(root, components)
    assert any("beads_orch.app.loop" in p and "beads_orch.adapters.git" in p for p in problems)


def test_req746_from_dotdot_import_of_a_non_contract_package_is_named(tmp_path):
    root = write(
        tmp_path,
        {
            "__init__.py": "",
            "app/__init__.py": "",
            "app/loop/__init__.py": "",
            "app/loop/worker.py": "from .. import exported_name\n",
        },
    )
    components = {
        "core": Component(("beads_orch",), ("beads_orch",), {"beads_orch": "the package root"}),
        "dispatch": Component(("beads_orch.app.loop.",)),
        "other": Component(("beads_orch.app",)),
    }
    problems = import_problems(root, components)
    assert any("beads_orch.app.loop.worker" in p and "beads_orch.app " in p for p in problems)


def test_req746_import_of_a_contract_module_is_allowed(tmp_path):
    root = write(
        tmp_path,
        {"__init__.py": "", "app/loop.py": "from ..ports import vcs\n", "ports/vcs.py": ""},
    )
    components = small_map()
    components["core"] = Component(
        ("beads_orch", "beads_orch.ports"), ("beads_orch", "beads_orch.ports")
    )
    assert import_problems(root, components) == []


def test_req745_the_real_tree_has_a_component_for_every_module():
    assert membership_problems(SOURCE, real.COMPONENTS) == []
    assert contract_problems(SOURCE, real.COMPONENTS) == []


def test_req745_the_page_shows_the_map():
    assert doc_problems(DOC.read_text(encoding="utf-8"), real.COMPONENTS) == []


def test_req746_the_real_tree_imports_only_contract_modules_across_components():
    assert import_problems(SOURCE, real.COMPONENTS) == []


def test_component_of_and_is_contract_follow_the_map():
    assert real.component_of("beads_orch.core.units") == "core"
    assert real.component_of("beads_orch.nothing") is None
    assert real.is_contract("beads_orch.ports.vcs")


def test_req747_a_contract_marker_with_an_unknown_name_names_the_module(tmp_path):
    (tmp_path / "test_stray.py").write_text(
        'import pytest\n\npytestmark = pytest.mark.contract("nowhere")\n', encoding="utf-8"
    )
    problems = marker_problems(tmp_path, real.COMPONENTS)
    assert len(problems) == 1
    assert "test_stray.py" in problems[0] and "nowhere" in problems[0]


def test_req747_the_port_contract_modules_carry_their_components_marker():
    expected = {
        "integration/test_contract_gate.py": real.component_of("beads_orch.ports.gate_runner"),
        "integration/test_contract_tracker.py": real.component_of("beads_orch.ports.tracker"),
        "integration/test_contract_vcs.py": real.component_of("beads_orch.ports.vcs"),
    }
    markers = contract_markers(ROOT / "tests")
    for rel, component in expected.items():
        assert markers[Path(rel)] == [component], rel


def test_req747_every_contract_marker_in_tests_names_a_known_component():
    assert marker_problems(ROOT / "tests", real.COMPONENTS) == []


@pytest.mark.parametrize(
    "body",
    [
        "def f():\n    from ..adapters.git import x\n",
        "def f():\n    import beads_orch.app.gitops as g\n",
    ],
)
def test_req746_function_level_relative_and_aliased_imports_are_resolved_and_checked(
    tmp_path, body
):
    root = write(
        tmp_path,
        {
            "__init__.py": "",
            "app/__init__.py": "",
            "app/loop.py": body,
            "app/gitops.py": "",
            "adapters/__init__.py": "",
            "adapters/git.py": "x = 1\n",
        },
    )
    components = {
        "core": Component(("beads_orch",), ("beads_orch",), {"beads_orch": "the package root"}),
        "dispatch": Component(("beads_orch.app.loop",)),
        "git": Component(("beads_orch.adapters.", "beads_orch.app.gitops")),
    }
    problems = import_problems(root, components)
    assert len(problems) == 1
    assert "beads_orch.app.loop" in problems[0] and "not a contract module" in problems[0]
    assert ("beads_orch.adapters.git" in problems[0]) or ("beads_orch.app.gitops" in problems[0])
    # the same import of a contract module is allowed
    components["git"] = Component(components["git"].modules, components["git"].modules)
    assert import_problems(root, components) == []


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("", ["tests/integration/test_x.py"]),
        ("pytestmark = pytest.mark.component('nowhere')\n", ["test_x.py", "nowhere"]),
        (
            "pytestmark = [pytest.mark.component('git'), pytest.mark.component('gate')]\n",
            ["test_x.py", "git", "gate"],
        ),
        ("pytestmark = pytest.mark.component(NAME)\n", ["test_x.py", "non-literal"]),
    ],
)
def test_req760_module_without_exactly_one_known_home_is_named(tmp_path, body, expected):
    path = tmp_path / "tests" / "integration" / "test_x.py"
    path.parent.mkdir(parents=True)
    path.write_text("import pytest\n" + body, encoding="utf-8")
    problems = home_problems(tmp_path, small_map())
    assert len(problems) == 1
    assert all(part in problems[0] for part in expected)


def test_req760_helpers_conftest_unit_and_marked_modules_pass(tmp_path):
    tests = tmp_path / "tests"
    for rel, body in {
        "integration/helper.py": "",
        "integration/conftest.py": "",
        "unit/test_u.py": "",
        "e2e/sub/test_ok.py": "import pytest\npytestmark = [pytest.mark.serial, pytest.mark.component('git')]\n",
    }.items():
        (tests / rel).parent.mkdir(parents=True, exist_ok=True)
        (tests / rel).write_text(body, encoding="utf-8")
    assert home_problems(tmp_path, small_map()) == []


def test_req760_real_tree_has_exactly_one_home_per_module():
    assert home_problems(ROOT, real.COMPONENTS) == []


def write_test_module(root: Path, rel: str, body: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def debt_map() -> dict[str, Component]:
    return {
        "core": Component(
            ("beads_orch", "beads_orch.ports.", "beads_orch.app.merge"),
            ("beads_orch", "beads_orch.ports."),
        ),
        "git": Component(
            ("beads_orch.services.merge", "beads_orch.app.merge"),
            ("beads_orch.app.merge",),
            {"beads_orch.app.merge": "the merge step"},
        ),
        "dispatch": Component(("beads_orch.app.loop.",)),
    }


def debt_tree(tmp_path: Path, imports: str) -> Path:
    for rel in (
        "__init__.py",
        "services/__init__.py",
        "services/merge.py",
        "app/__init__.py",
        "app/merge.py",
        "app/loop/__init__.py",
        "app/loop/run.py",
        "ports/__init__.py",
        "ports/vcs.py",
    ):
        write_test_module(tmp_path, f"src/beads_orch/{rel}", "")
    body = "import pytest\npytestmark = pytest.mark.component('dispatch')\n" + imports
    write_test_module(tmp_path, "tests/integration/test_x.py", body)
    return tmp_path


def test_req761_function_level_import_of_a_non_contract_module_is_named(tmp_path):
    root = debt_tree(tmp_path, "def test_f():\n    import beads_orch.services.merge\n")
    problems = import_debt_problems(root, debt_map(), {})
    assert len(problems) == 1
    for part in ("tests/integration/test_x.py", "beads_orch.services.merge", "dispatch", "git"):
        assert part in problems[0]


def test_req761_imports_of_contract_modules_pass(tmp_path):
    root = debt_tree(
        tmp_path,
        "from beads_orch.app.loop import run\nimport beads_orch.app.merge\n"
        "from beads_orch.ports import vcs\n",
    )
    assert import_debt_problems(root, debt_map(), {}) == []


def test_req761_type_checking_import_counts_and_a_stale_debt_entry_is_named(tmp_path):
    root = debt_tree(
        tmp_path,
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
        "    import beads_orch.services.merge\n",
    )
    key = "tests/integration/test_x.py"
    assert len(import_debt_problems(root, debt_map(), {})) == 1
    assert import_debt_problems(root, debt_map(), {key: ("beads_orch.services.merge",)}) == []
    stale = import_debt_problems(
        root, debt_map(), {key: ("beads_orch.services.merge", "beads_orch.app.old")}
    )
    assert len(stale) == 1 and "beads_orch.app.old" in stale[0] and key in stale[0]


def test_req761_the_real_tree_imports_only_contract_modules_apart_from_the_debt():
    assert import_debt_problems(ROOT, real.COMPONENTS, real.TEST_IMPORT_DEBT) == []
