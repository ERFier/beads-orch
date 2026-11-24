"""`--orch-affected` selection (ADR-0028, Decision 8) and REQ-175 (a)-(e)."""

from __future__ import annotations

import ast
from dataclasses import replace
from pathlib import Path

import pytest

from tests import components, conftest
from tests.affected import READERS, changed_paths, select_affected, selection

SRC_JOURNAL = "src/beads_orch/platform/journal.py"
BAD = "tests/e2e/test_bad.py"


def _home(name: str) -> str:
    return f"import pytest\npytestmark = pytest.mark.component({name!r})\n"


@pytest.fixture(autouse=True)
def _journal_is_no_contract_module(monkeypatch):
    """The scenarios change `platform/journal.py` as an example of a non-contract module."""
    telemetry = components.COMPONENTS["telemetry"]
    contract = tuple(m for m in telemetry.contract if m != "beads_orch.platform.journal")
    monkeypatch.setitem(components.COMPONENTS, "telemetry", replace(telemetry, contract=contract))
    assert not components.is_contract("beads_orch.platform.journal")


def _tree(root: Path) -> None:
    files = {
        "src/beads_orch/platform/journal.py": "",
        "tests/integration/test_a.py": "from beads_orch.platform import journal\n",
        "tests/integration/test_b.py": "import beads_orch.platform.journal\n",
        "tests/integration/test_c.py": "from beads_orch.platform.journal import x\n",
        "tests/integration/test_other.py": "import json\nfrom beads_orch import util\n",
        "tests/e2e/test_e.py": "import beads_orch.platform.journal as j\n",
        "tests/e2e/test_all.py": "import beads_orch\n",
        "tests/e2e/test_star.py": "from beads_orch import *\n",
        "tests/e2e/test_dep.py": "from tests.e2e import test_e\n",
        "tests/e2e/test_dep2.py": "from tests.e2e.test_e import y\n",
        "tests/e2e/test_rel.py": "from . import test_e\n",
        "tests/e2e/test_rel2.py": "from .test_e import y\nfrom .. import z\n",
        BAD: "def (:\n",
        "tests/unit/test_u.py": "",
    }
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if name.startswith(("tests/integration/", "tests/e2e/")) and name != BAD:
            text = _home("gate") + text  # a readable home that no scenario changes
        path.write_text(text)


def _names(result: frozenset[Path] | None) -> set[str]:
    assert result is not None
    return {p.as_posix() for p in result}


def _locates_checkout(tree: ast.AST) -> bool:
    """Decision 2 of the docs-only-gate design: a module locates the checkout when it uses the
    name or attribute `__file__`, imports `TESTS` from `tests.conftest`, or imports `ROOT` from
    any `tests.` module."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "__file__":
            return True
        if isinstance(node, ast.Attribute) and node.attr == "__file__":
            return True
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names = {a.name for a in node.names}
            if node.module == "tests.conftest" and "TESTS" in names:
                return True
            if node.module.startswith("tests.") and "ROOT" in names:
                return True
    return False


def _checkout_readers(root: Path) -> set[str]:
    """POSIX paths (relative to root) of the integration and e2e modules that locate the
    checkout; a file that does not parse counts as one. Sources are parsed, never imported."""
    found: set[str] = set()
    for tier in ("integration", "e2e"):
        for file in sorted((root / "tests" / tier).rglob("*.py")):
            try:
                tree = ast.parse(file.read_bytes(), filename=str(file))
            except (SyntaxError, ValueError, OSError):
                found.add(file.relative_to(root).as_posix())
                continue
            if _locates_checkout(tree):
                found.add(file.relative_to(root).as_posix())
    return found


@pytest.mark.req("REQ-175")
def test_req175_readers_table_lists_every_module_that_reads_the_checkout():
    actual = _checkout_readers(conftest.TESTS.parent)
    table = set(READERS)
    assert actual == table, (
        f"missing from READERS: {sorted(actual - table)}; stale in READERS: {sorted(table - actual)}"
    )


@pytest.mark.req("REQ-175")
def test_req175_checkout_reader_detection(tmp_path):
    files = {
        "tests/integration/test_file.py": "from pathlib import Path\nP = Path(__file__)\n",
        "tests/integration/test_attr.py": "import m\nX = m.__file__\n",
        "tests/integration/test_tests.py": "from tests.conftest import TESTS\n",
        "tests/e2e/test_root.py": "from tests.integration.test_x import ROOT\n",
        "tests/e2e/test_plain.py": "import json\nfrom tests.conftest import Workspace\n",
        "tests/e2e/test_other_root.py": "from json import ROOT\n",
        "tests/e2e/test_bad.py": "def (:\n",
        "tests/unit/test_unit.py": "P = __file__\n",
    }
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    assert _checkout_readers(tmp_path) == {
        "tests/integration/test_file.py",
        "tests/integration/test_attr.py",
        "tests/integration/test_tests.py",
        "tests/e2e/test_root.py",
        "tests/e2e/test_bad.py",
    }


def test_changed_source_selects_direct_importers(tmp_path):
    _tree(tmp_path)
    got = _names(select_affected([SRC_JOURNAL], tmp_path))
    assert got == {
        "tests/integration/test_a.py",
        "tests/integration/test_b.py",
        "tests/integration/test_c.py",
        "tests/e2e/test_e.py",
        "tests/e2e/test_all.py",
        "tests/e2e/test_star.py",
        "tests/e2e/test_bad.py",
    }
    assert "tests/integration/test_other.py" not in got


def test_changed_test_module_selects_itself_and_importers(tmp_path):
    _tree(tmp_path)
    got = _names(select_affected(["tests/e2e/test_e.py"], tmp_path))
    assert got == {
        "tests/e2e/test_e.py",
        "tests/e2e/test_dep.py",
        "tests/e2e/test_dep2.py",
        "tests/e2e/test_rel.py",
        "tests/e2e/test_rel2.py",
        "tests/e2e/test_bad.py",
    }


def test_import_beads_orch_counts_as_every_module(tmp_path):
    _tree(tmp_path)
    (tmp_path / "src/beads_orch/adapters/git").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src/beads_orch/adapters/git/helper.py").write_text("")
    got = _names(select_affected(["src/beads_orch/adapters/git/helper.py"], tmp_path))
    assert {"tests/e2e/test_all.py", "tests/e2e/test_star.py"} <= got
    assert "tests/integration/test_a.py" not in got
    # a changed unit test is no source module: the whole-package import does not select
    got = _names(select_affected(["tests/unit/test_u.py"], tmp_path))
    assert got == {"tests/e2e/test_bad.py"}


def test_missing_tier_directory_is_skipped(tmp_path):
    (tmp_path / "tests" / "e2e").mkdir(parents=True)
    assert select_affected([SRC_JOURNAL], tmp_path) == frozenset()


@pytest.mark.parametrize(
    "changed",
    [
        None,
        [],
        [""],
        ["tests/conftest.py"],
        ["tests/fakes/agent"],
        ["tests/unit/conftest.py"],
        ["src/beads_orch/__init__.py"],
        ["pyproject.toml"],
        ["../x.py"],
        ["src/../x.py"],
        ["/etc/x.py"],
        ["src\\beads_orch\\x.py"],
        ["src/beads_orch/�.py"],
        ["src/beads_orch/prompts/worker.md"],
        ["tests/fakes/README.md"],
        ["orch.toml"],
        ["docs/../src/beads_orch/cli.py"],
        ["/docs/x.md"],
        ["docs\\x.md"],
        ["docs/�.md"],
        ["docs"],
        ["openspec"],
        ["src/beads_orch/x.txt"],
    ],
)
@pytest.mark.req("REQ-175")
def test_req175_everything_selected(tmp_path, changed):
    _tree(tmp_path)
    assert select_affected(changed, tmp_path) is None


@pytest.mark.parametrize(
    "changed, reader_present",
    [
        ([SRC_JOURNAL, "docs/x.md"], False),
        (["docs/adr/0099-x.md"], False),
        (["openspec/changes/x/proposal.md"], False),
        (["README.md"], False),
        (["docs/adr/0099-x.md", "openspec/changes/x/proposal.md", "README.md"], False),
        (["changelog.d/+x.added.md"], True),
        (["CHANGELOG.md"], True),
        (["changelog.d/+x.added.md"], False),
        ([SRC_JOURNAL, "changelog.d/+x.added.md"], True),
    ],
)
@pytest.mark.req("REQ-175")
def test_req175_documentation_paths_select_only_their_readers(tmp_path, changed, reader_present):
    expected = frozenset()
    if SRC_JOURNAL in changed:
        _tree(tmp_path)
        expected = select_affected([SRC_JOURNAL], tmp_path)
        assert expected is not None
    if reader_present:
        reader = Path("tests/integration/test_extending.py")
        (tmp_path / reader).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / reader).write_text("")
        expected |= {reader}
    assert select_affected(changed, tmp_path) == expected


@pytest.mark.parametrize(
    "changed",
    [
        ["changelog.d"],
        ["CHANGELOG.md.bak"],
        ["CHANGELOG.mdx"],
        ["docs/x.md", "changelog.d"],
        ["docs/x.md", "CHANGELOG.mdx"],
    ],
)
@pytest.mark.req("REQ-175")
def test_req175_near_miss_documentation_paths_select_everything(tmp_path, changed):
    _tree(tmp_path)
    assert select_affected(changed, tmp_path) is None


@pytest.mark.req("REQ-175")
def test_req175_deleted_documentation_path_still_counts(tmp_path):
    reader = Path("tests/integration/test_extending.py")
    (tmp_path / reader).parent.mkdir(parents=True)
    (tmp_path / reader).write_text("")
    assert not (tmp_path / "docs/gone.md").exists()
    assert select_affected(["docs/gone.md"], tmp_path) == frozenset()
    assert select_affected(["changelog.d/+gone.added.md"], tmp_path) == {reader}
    assert select_affected(["CHANGELOG.md"], tmp_path) == {reader}


@pytest.mark.req("REQ-175")
def test_req175_documentation_selection_is_deterministic(tmp_path):
    reader = Path("tests/integration/test_extending.py")
    (tmp_path / reader).parent.mkdir(parents=True)
    (tmp_path / reader).write_text("")
    changed = ["changelog.d/+x.added.md", "docs/x.md"]
    assert select_affected(changed, tmp_path) == select_affected(list(changed), tmp_path)


def test_changed_paths_values(tmp_path):
    assert changed_paths({}) is None
    assert changed_paths({"ORCH_GATE_CHANGED": str(tmp_path / "missing")}) is None
    star = tmp_path / "star"
    star.write_bytes(b"*\0")
    assert changed_paths({"ORCH_GATE_CHANGED": str(star)}) is None
    ok = tmp_path / "ok"
    ok.write_bytes(b"a.py\0b.py\0")
    assert changed_paths({"ORCH_GATE_CHANGED": str(ok)}) == ["a.py", "b.py"]
    empty = tmp_path / "empty"
    empty.write_bytes(b"")
    assert changed_paths({"ORCH_GATE_CHANGED": str(empty)}) == []
    bad = tmp_path / "bad"
    bad.write_bytes(b"a\xff.py\0")
    assert select_affected(changed_paths({"ORCH_GATE_CHANGED": str(bad)}), tmp_path) is None


@pytest.mark.req("REQ-175")
def test_req175_changed_module_is_never_executed(tmp_path):
    _tree(tmp_path)
    marker = tmp_path / "marker"
    (tmp_path / "src/beads_orch/platform/journal.py").write_text(
        f"open({str(marker)!r}, 'w').close()\n"
    )
    (tmp_path / "tests/e2e/test_e.py").write_text(
        f"open({str(marker)!r}, 'w').close()\nimport beads_orch.platform.journal\n"
    )
    select_affected([SRC_JOURNAL, "tests/e2e/test_e.py"], tmp_path)
    assert not marker.exists()


@pytest.mark.req("REQ-175")
def test_req175_syntax_error_module_is_kept(tmp_path):
    _tree(tmp_path)
    assert "tests/e2e/test_bad.py" in _names(select_affected([SRC_JOURNAL], tmp_path))


@pytest.mark.req("REQ-175")
@pytest.mark.parametrize("via_selection", [False, True])
def test_req175_deterministic(tmp_path, via_selection):
    _tree(tmp_path)
    changed = [SRC_JOURNAL, "tests/e2e/test_e.py"]
    if via_selection:
        file = tmp_path / "changed"
        file.write_bytes(("\0".join(changed) + "\0").encode())
        env = {"ORCH_GATE_CHANGED": str(file), "ORCH_GATE_SCOPE": "integration"}

        def run():
            return selection(env, tmp_path)
    else:

        def run():
            return select_affected(list(changed), tmp_path)

    first = run()
    assert first is not None
    assert first == run()


@pytest.mark.req("REQ-175")
@pytest.mark.parametrize(
    "scope", [None, "full", "other", "Integration", " integration", "INTEGRATION", ""]
)
def test_req175_scope_that_never_narrows_selects_everything(tmp_path, scope):
    _tree(tmp_path)
    changed = tmp_path / "changed"
    changed.write_bytes(SRC_JOURNAL.encode() + b"\0")
    env = {"ORCH_GATE_CHANGED": str(changed)}
    if scope is not None:
        env["ORCH_GATE_SCOPE"] = scope
    assert selection(env, tmp_path) is None


@pytest.mark.req("REQ-175")
@pytest.mark.parametrize("scope", ["attempt", "integration", "standalone"])
def test_req175_attempt_integration_and_standalone_narrow_alike(tmp_path, scope):
    _tree(tmp_path)
    changed = tmp_path / "changed"
    changed.write_bytes(SRC_JOURNAL.encode() + b"\0")
    env = {"ORCH_GATE_CHANGED": str(changed), "ORCH_GATE_SCOPE": scope}
    assert selection(env, tmp_path) == select_affected([SRC_JOURNAL], tmp_path) != None  # noqa: E711


def _write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)


@pytest.mark.req("REQ-175")
def test_req175_home_tests_kept_and_contract_importer_dropped(tmp_path):
    _write(
        tmp_path,
        {
            SRC_JOURNAL: "",
            "tests/unit/test_u.py": "",
            "tests/integration/test_j.py": _home("telemetry") + "import json\n",
            "tests/integration/test_k.py": _home("gate") + "import beads_orch.app.pool\n",
        },
    )
    assert _names(select_affected([SRC_JOURNAL], tmp_path)) == {"tests/integration/test_j.py"}


@pytest.mark.req("REQ-175")
def test_req175_module_that_starts_orch_is_kept_only_for_its_home(tmp_path):
    _write(
        tmp_path,
        {
            "src/beads_orch/adapters/gatephases.py": "",
            SRC_JOURNAL: "",
            "tests/e2e/test_drive.py": _home("change")
            + "def test_x(workspace):\n    workspace.orch('run')\n",
        },
    )
    assert _names(select_affected(["src/beads_orch/adapters/gatephases.py"], tmp_path)) == set()
    assert components.component_of("beads_orch.adapters.gatephases") == "gate"
    _write(
        tmp_path,
        {"tests/e2e/test_drive.py": _home("gate") + "def test_x(workspace):\n    pass\n"},
    )
    assert _names(select_affected(["src/beads_orch/adapters/gatephases.py"], tmp_path)) == {
        "tests/e2e/test_drive.py"
    }


@pytest.mark.req("REQ-175")
@pytest.mark.parametrize(
    "text",
    [
        "import json\n",
        "import pytest\npytestmark = pytest.mark.component('nowhere')\n",
        "import pytest\npytestmark = [pytest.mark.component('gate'), pytest.mark.component('git')]\n",
        "import pytest\npytestmark = pytest.mark.component(NAME)\n",
        "def (:\n",
    ],
    ids=["no-marker", "unknown-name", "two-homes", "non-literal", "syntax-error"],
)
def test_req175_unreadable_home_is_kept(tmp_path, text):
    _write(
        tmp_path,
        {
            "src/beads_orch/adapters/gatephases.py": "",
            "tests/integration/test_h.py": text,
        },
    )
    got = _names(select_affected(["src/beads_orch/adapters/gatephases.py"], tmp_path))
    assert got == {"tests/integration/test_h.py"}


@pytest.mark.req("REQ-175")
@pytest.mark.parametrize(
    "changed",
    [
        ["src/beads_orch/ports/vcs.py"],
        ["tests/components.py"],
        ["src/beads_orch/nowhere.py"],
        [SRC_JOURNAL, "src/beads_orch/ports/vcs.py"],
    ],
)
def test_req175_contract_or_componentless_change_selects_everything(tmp_path, changed):
    _tree(tmp_path)
    for path in changed:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("")
    assert select_affected(changed, tmp_path) is None


class _Hook:
    def __init__(self):
        self.items = []

    def pytest_deselected(self, items):
        self.items.extend(items)


class _Item:
    def __init__(self, path, contract=None):
        self.path = path
        self.contract = contract

    def iter_markers(self, name):
        return (
            [pytest.mark.contract(self.contract).mark]
            if self.contract and name == "contract"
            else []
        )


class _Config:
    def __init__(self):
        self.hook = _Hook()


def test_hook_helper_deselects_only_unaffected_integration_and_e2e(tmp_path, monkeypatch):
    root = conftest.TESTS.parent
    changed = tmp_path / "changed"
    changed.write_bytes(b"src/beads_orch/platform/journal.py\0")
    monkeypatch.setenv("ORCH_GATE_CHANGED", str(changed))
    monkeypatch.setenv("ORCH_GATE_SCOPE", "integration")
    unit = _Item(conftest.TESTS / "unit" / "test_affected.py")
    outside = _Item(root / "tools" / "x.py")
    foreign = _Item(tmp_path / "t.py")
    integ = [_Item(p) for p in sorted((conftest.TESTS / "integration").glob("test_*.py"))]
    items = [unit, outside, foreign, *integ]
    config = _Config()
    conftest._deselect_unaffected(config, items)
    assert unit in items and outside in items and foreign in items
    removed = config.hook.items
    assert removed and all(i in integ for i in removed)
    assert len(removed) + len([i for i in integ if i in items]) == len(integ)

    monkeypatch.setenv("ORCH_GATE_SCOPE", "full")
    items2 = [unit, *integ]
    config2 = _Config()
    conftest._deselect_unaffected(config2, items2)
    assert items2 == [unit, *integ] and not config2.hook.items


@pytest.mark.req("REQ-175")
def test_req175_contract_marked_item_of_the_changed_component_is_kept(tmp_path, monkeypatch):
    changed = tmp_path / "changed"
    changed.write_bytes(b"src/beads_orch/adapters/gatephases.py\0")
    monkeypatch.setenv("ORCH_GATE_CHANGED", str(changed))
    monkeypatch.setenv("ORCH_GATE_SCOPE", "attempt")
    base = conftest.TESTS / "integration"
    plain = _Item(base / "test_fake_review_host.py")
    gate = _Item(base / "test_proposal_merge.py", contract="gate")
    other = _Item(base / "test_merge_queue_expedite.py", contract="git")
    items = [plain, gate, other]
    config = _Config()
    conftest._deselect_unaffected(config, items)
    assert items == [gate]
    assert config.hook.items == [plain, other]


_SESSION_CONFTEST = """
from tests.conftest import pytest_addoption, pytest_collection_modifyitems  # noqa: F401
from tests.conftest import pytest_sessionfinish  # noqa: F401
"""


def _empty_selection_run(pytester, monkeypatch, *args):
    pytester.makeini("[pytest]\nmarkers =\n    unit\n    integration\n    e2e\n    req(id)\n")
    pytester.makeconftest(_SESSION_CONFTEST)
    monkeypatch.setattr(conftest, "TESTS", pytester.path / "tests")
    monkeypatch.setattr("tests.affected.selection", lambda env, root: frozenset())
    pytester.makepyfile(**{"tests/integration/test_zz_empty_sel": "def test_x():\n    pass\n"})
    return pytester.runpytest_inprocess(*args)


def test_empty_affected_selection_exits_zero(pytester, monkeypatch):
    result = _empty_selection_run(pytester, monkeypatch, "--orch-affected")
    result.stdout.fnmatch_lines(["*1 deselected*"])
    assert result.ret == 0


def test_plain_run_without_tests_keeps_exit_five(pytester, monkeypatch):
    result = _empty_selection_run(pytester, monkeypatch, "-k", "nomatch")
    assert result.ret == 5


def test_deleted_source_file_selects_everything(tmp_path):
    _tree(tmp_path)
    (tmp_path / "src/beads_orch/cli.py").write_text("from beads_orch import util\n")
    (tmp_path / "tests/e2e/test_drive.py").write_text("def test_x(workspace):\n    pass\n")
    assert select_affected(["src/beads_orch/adapters/git/helper.py"], tmp_path) is None


@pytest.mark.req("REQ-175")
def test_req175_changelog_and_source_keep_importers_contract_items_and_reader(
    tmp_path, monkeypatch
):
    tests = tmp_path / "tests"
    files = {
        "src/beads_orch/platform/journal.py": "",
        "tests/integration/test_importer.py": _home("telemetry"),
        "tests/integration/test_marked.py": _home("gate"),
        "tests/integration/test_extending.py": _home("gate"),
        "tests/integration/test_unrelated.py": _home("gate"),
    }
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    changed = tmp_path / "changed"
    changed.write_bytes(f"{SRC_JOURNAL}\0changelog.d/+x.added.md\0".encode())
    monkeypatch.setenv("ORCH_GATE_CHANGED", str(changed))
    monkeypatch.setenv("ORCH_GATE_SCOPE", "attempt")
    monkeypatch.setattr(conftest, "TESTS", tests)
    base = tests / "integration"
    importer = _Item(base / "test_importer.py")
    marked = _Item(base / "test_marked.py", contract="telemetry")
    reader = _Item(base / "test_extending.py")
    unrelated = _Item(base / "test_unrelated.py")
    items = [importer, marked, reader, unrelated]
    config = _Config()
    conftest._deselect_unaffected(config, items)
    assert items == [importer, marked, reader]
    assert config.hook.items == [unrelated]


@pytest.mark.req("REQ-175")
@pytest.mark.parametrize(
    "path",
    [
        "src/beads_orch/core/brand_new_module.py",  # new module inside a contract package prefix
        "src/beads_orch/core/sub/deeper.py",
        "src/beads_orch/ports/vcs.py",  # contract module, deleted (never written)
    ],
)
def test_req175_contract_package_path_or_deleted_contract_module_selects_everything(tmp_path, path):
    _tree(tmp_path)
    assert components.is_contract(path.removeprefix("src/").removesuffix(".py").replace("/", "."))
    assert select_affected([path], tmp_path) is None
    if path.endswith("ports/vcs.py"):
        return  # the present contract module is shown by another test; only absence is new here
    (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / path).write_text("")
    assert select_affected([path], tmp_path) is None


@pytest.mark.req("REQ-175")
def test_req175_changed_source_that_fails_to_parse_keeps_its_home_tests(tmp_path):
    _tree(tmp_path)
    (tmp_path / SRC_JOURNAL).write_text("def (:\n")
    (tmp_path / "tests/e2e/test_home.py").write_text(_home("telemetry"))
    kept = _names(select_affected([SRC_JOURNAL], tmp_path))
    assert {"tests/e2e/test_home.py", BAD} <= kept
    assert "tests/integration/test_other.py" not in kept


@pytest.mark.req("REQ-175")
def test_req175_changed_test_module_that_fails_to_parse_is_kept(tmp_path):
    _tree(tmp_path)
    kept = _names(select_affected(["tests/e2e/test_bad.py"], tmp_path))
    assert "tests/e2e/test_bad.py" in kept


_NO_ARGS = object()  # sentinel: a contract marker with no argument at all


@pytest.mark.req("REQ-175")
@pytest.mark.parametrize(
    "arg, retained",
    [
        ("telemetry", True),  # a runtime-computed name that matches an affected component
        ("gate", False),  # a known component that is not affected is dropped
        ("GATE", True),  # not a component name: kept conservatively
        (42, True),
        ([1], True),  # unhashable: must not crash
        pytest.param(_NO_ARGS, True, id="no-args"),
    ],
)
def test_req175_non_literal_contract_marker_argument_never_crashes_the_selector(
    tmp_path, monkeypatch, arg, retained
):
    base = tmp_path / "tests" / "integration"
    base.mkdir(parents=True)
    (tmp_path / "src/beads_orch/platform").mkdir(parents=True)
    (tmp_path / SRC_JOURNAL).write_text("")
    (base / "test_dyn.py").write_text(_home("gate") + "pytestmark = pytest.mark.contract(NAME)\n")
    changed = tmp_path / "changed"
    changed.write_bytes(SRC_JOURNAL.encode() + b"\0")
    monkeypatch.setenv("ORCH_GATE_CHANGED", str(changed))
    monkeypatch.setenv("ORCH_GATE_SCOPE", "attempt")
    monkeypatch.setattr(conftest, "TESTS", tmp_path / "tests")
    assert select_affected([SRC_JOURNAL], tmp_path) == frozenset()  # the selector reads no marker

    class _Marked(_Item):
        def iter_markers(self, name):
            marker = pytest.mark.contract() if arg is _NO_ARGS else pytest.mark.contract(arg)
            return [marker.mark]

    item = _Marked(base / "test_dyn.py")
    items = [item]
    conftest._deselect_unaffected(_Config(), items)  # must not raise
    assert items == ([item] if retained else [])


BOUND = 0.25
_REAL_COMPONENTS = dict(components.COMPONENTS)  # captured before the autouse fixture edits it


def _largest_non_contract(name: str, root: Path) -> str | None:
    """The non-contract module other than `__init__.py` of a component with most lines (ties by
    name), as a path (REQ-762 as amended)."""
    best: tuple[int, str] | None = None
    for module in sorted((root / "src" / "beads_orch").rglob("*.py")):
        dotted = ".".join(module.relative_to(root / "src").with_suffix("").parts)
        if components.component_of(dotted) != name or components.is_contract(dotted):
            continue
        if module.name == "__init__.py":
            continue
        lines = len(module.read_text().splitlines())
        if best is None or lines > best[0]:
            best = (lines, module.relative_to(root).as_posix())
    return best[1] if best else None


def _bound_failure(name: str, root: Path) -> str | None:
    module = _largest_non_contract(name, root)
    assert module is not None
    kept = select_affected([module], root)
    assert kept is not None
    total = sum(1 for t in ("integration", "e2e") for _ in (root / "tests" / t).rglob("test_*.py"))
    count = sum(1 for p in kept if p.name.startswith("test_"))
    if count > BOUND * total:
        return f"component {name}: {module} keeps {count} of {total} integration/e2e modules"
    return None


@pytest.mark.req("REQ-762")
@pytest.mark.parametrize("name", sorted(components.COMPONENTS))
def test_req762_largest_module_of_a_component_keeps_at_most_a_quarter(name, monkeypatch):
    # the real tree, not the autouse fixture's copy
    monkeypatch.setattr(components, "COMPONENTS", _REAL_COMPONENTS)
    root = conftest.TESTS.parent
    if _largest_non_contract(name, root) is None:
        pytest.skip("contract only")
    failure = _bound_failure(name, root)
    assert failure is None, failure


@pytest.mark.req("REQ-762")
def test_req762_failure_names_component_module_and_count(tmp_path):
    files = {SRC_JOURNAL: "x = 1\n", "src/beads_orch/platform/other.py": ""}
    for i in range(4):
        files[f"tests/integration/test_{i}.py"] = _home("telemetry")
    _write(tmp_path, files)
    assert _bound_failure("telemetry", tmp_path) == (
        f"component telemetry: {SRC_JOURNAL} keeps 4 of 4 integration/e2e modules"
    )


_GATEPHASES = "src/beads_orch/adapters/gatephases.py"
_PYTEST_HEAD = "import pytest\n"
_HARD_HOMES = {
    "tuple-two-homes": _PYTEST_HEAD
    + "pytestmark = (pytest.mark.component('gate'), pytest.mark.component('git'))\n",
    "keyword-argument": _PYTEST_HEAD + "pytestmark = pytest.mark.component(name='git')\n",
    "f-string": _PYTEST_HEAD + "pytestmark = pytest.mark.component(f'g{1}t')\n",
    "name": _PYTEST_HEAD + "HOME = 'git'\npytestmark = pytest.mark.component(HOME)\n",
    "aliased-import": "import pytest as pt\npytestmark = pt.mark.component('git')\n",
    "reassigned-twice": _PYTEST_HEAD
    + "pytestmark = pytest.mark.component('gate')\npytestmark = pytest.mark.component('git')\n",
    "set-in-function": "import pytest\n\n\ndef setup():\n"
    "    global pytestmark\n    pytestmark = pytest.mark.component('git')\n",
    "set-in-class": "import pytest\n\n\nclass T:\n    pytestmark = pytest.mark.component('git')\n",
}


@pytest.mark.req("REQ-175")
@pytest.mark.parametrize("text", list(_HARD_HOMES.values()), ids=list(_HARD_HOMES))
def test_req175_hard_to_read_home_marker_keeps_the_module(tmp_path, text):
    _write(tmp_path, {_GATEPHASES: "", "tests/integration/test_h.py": text})
    assert _names(select_affected([_GATEPHASES], tmp_path)) == {"tests/integration/test_h.py"}


@pytest.mark.req("REQ-175")
@pytest.mark.parametrize(
    "data", [b"\xff\xfe pytestmark = 1\n", b"import json\0\n", b"# coding: latin-1\n\xe9\0\n"]
)
def test_req175_undecodable_or_null_byte_module_is_kept(tmp_path, data):
    _write(tmp_path, {_GATEPHASES: ""})
    target = tmp_path / "tests/e2e/test_bin.py"
    target.parent.mkdir(parents=True)
    target.write_bytes(data)
    assert _names(select_affected([_GATEPHASES], tmp_path)) == {"tests/e2e/test_bin.py"}


@pytest.mark.req("REQ-175")
def test_req175_marker_call_that_would_raise_is_read_not_executed(tmp_path):
    sentinel = tmp_path / "ran"
    _write(
        tmp_path,
        {
            _GATEPHASES: "",
            "tests/integration/test_boom.py": _PYTEST_HEAD
            + f"open({str(sentinel)!r}, 'w')\n"
            + "pytestmark = pytest.mark.component(1 / 0)\n",
        },
    )
    assert _names(select_affected([_GATEPHASES], tmp_path)) == {"tests/integration/test_boom.py"}
    assert not sentinel.exists()


@pytest.mark.req("REQ-175")
def test_req175_changed_modules_of_two_components_keep_both_homes_only(tmp_path):
    _write(
        tmp_path,
        {
            _GATEPHASES: "",
            SRC_JOURNAL: "",
            "tests/integration/test_gate.py": _home("gate"),
            "tests/e2e/test_tel.py": _home("telemetry"),
            "tests/integration/test_git.py": _home("git"),
            "tests/e2e/test_change.py": _home("change"),
        },
    )
    got = _names(select_affected([_GATEPHASES, SRC_JOURNAL], tmp_path))
    assert got == {"tests/integration/test_gate.py", "tests/e2e/test_tel.py"}
