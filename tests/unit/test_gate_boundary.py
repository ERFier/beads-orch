"""REQ-692 and REQ-694: the gate layering of `gitops-gate-split`.

REQ-692: `gatebackends` does not import `gitops`. REQ-694: `gitops` defines or imports none of
the moved gate names, and each moved name is defined in exactly one module of `src/beads_orch`.

The checks read the source (AST), at any depth, so an import inside a function counts too.
Unit tests start no process (ADR-0020): the sources are parsed, never imported and run.
"""

from __future__ import annotations

import ast
from collections.abc import Mapping
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "src" / "beads_orch"

# Moved gate name -> the module (dotted, under beads_orch) that owns its definition (REQ-694).
MOVED: dict[str, str] = {
    **dict.fromkeys(
        [
            "glob_match",
            "compose",
            "RuleChoice",
            "choose_rules",
            "GateInputs",
            "GatePlan",
            "plan",
            "gate_test_ids",
            "finding_test_ids",
            "collection_failure",
            "fingerprint",
            "reusable",
        ],
        "services.gate",
    ),
    **dict.fromkeys(
        [
            "GateFiles",
            "gate_files",
            "remove_gate_files",
            "gate_script",
            "run_root",
            "GateRun",
            "CommandRun",
            "run_command",
            "probe_gate",
            "stage_run",
            "execute",
            "stage_verdict",
            "gate_request",
            "stage_backends",
            "changed_paths",
            "gate_tree",
            "head",
            "report_collection_failure",
            "files_collection_failure",
            "status_word",
            "setup_failed",
            "remove_status",
            "gate_profile",
            "gate_started",
            "gate_hang",
            "gate_readings",
            "gate_hung_seen",
            "take_hang",
            "take_started",
            "take_readings",
            "take_profile",
        ],
        "adapters.gate",
    ),
    "pool_need": "app.pool",
    **dict.fromkeys(
        [
            "run_gate",
            "gate_of",
            "replay_gate",
            "Replay",
            "release_gate",
            "test_cmd",
            "selected_cmd",
            "attempt_check",
            "gate_command",
            "gate_row",
            "note_gate_commit",
            "gate_result",
            "journal_run",
            "journal_gate",
            "journal_discarded",
            "record_flaky",
            "TicketGate",
        ],
        "app.gate",
    ),
}

# Names gitops must not define or import: the gate names as they were before the split.
OLD_NAMES = frozenset(
    {
        "gate_fingerprint",
        "_gate_once",
        "_execute_gate",
        "_gate_of",
        "_selected_cmd",
        "_journal_run",
        "_journal_gate",
        "_journal_discarded",
        "_record_flaky",
        "gate_plan",
        "GitGateRunner",
        "_remove_gate_files",
        "_changed_paths",
        "_gate_tree",
        "_status_word",
        "_setup_failed",
        "_remove_status",
        "_stage_verdict",
        "_stage_backends",
        "_take_hang",
        "_take_started",
        "_take_readings",
        "_take_profile",
        "_gate_readings",
        "_gate_profile",
        "_gate_started",
        "_gate_hang",
        "_gate_hung_seen",
        "_head",
    }
)

# Same name, different meaning: module -> reason. Such a module is not a second definition.
UNRELATED: dict[str, dict[str, str]] = {
    "fingerprint": {
        "app.approval": "the stored decision's fingerprint (branch tip and policy), not a gate plan's",
        "platform.layers": "the reload fingerprint of source files and config tips, not a gate's",
    },
    "status_word": {
        "platform.journal": "the status field of a parsed agent result line (ADR-0022), not a gate verdict",
    },
    "plan": {
        "services.debt": "the debt cap/dedupe plan (ADR-0166 Decision 1, REQ-717), not a gate plan",
    },
    "gate_profile": {
        "platform.journal": "reads the host and worker profile of a journal line (ADR-0064), not the "
        "thread-local readings of a stage",
    },
}

# Old names gitops still defines on purpose: name -> reason. Checked by gitops only.
GITOPS_ALLOWED: dict[str, str] = {
    "_head": (
        "gitops keeps its `git rev-parse` helper: adapters.gate.head forwards to gitops._head "
        "at call time (the monkeypatch seam), so the helper is not a second copy of head"
    ),
}


def sources() -> dict[str, str]:
    """Module (dotted, under beads_orch, e.g. `adapters.gate`) -> source text, for every file."""
    out = {}
    for path in sorted(SOURCE.rglob("*.py")):
        parts = path.relative_to(SOURCE).with_suffix("").parts
        out[".".join(parts)] = path.read_text(encoding="utf-8")
    return out


def module_level_defs(source: str) -> dict[str, int]:
    """Name -> line of each function, class or assignment at module level."""
    found: dict[str, int] = {}
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names = [node.name]
        elif isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names = [node.target.id]
        else:
            continue
        for name in names:
            found.setdefault(name, node.lineno)
    return found


def nested_defs(source: str) -> dict[str, int]:
    """Name -> line of each function or class at any depth."""
    found: dict[str, int] = {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found.setdefault(node.name, node.lineno)
    return found


def imported_names(source: str) -> dict[str, int]:
    """Name bound by each import (at any depth) -> line."""
    found: dict[str, int] = {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                found.setdefault(alias.asname or alias.name.split(".")[-1], node.lineno)
    return found


def gitops_failures(source: str) -> list[str]:
    """`gitops.py:line: ...` for each moved or old gate name that gitops defines or imports."""
    bad = []
    defined = {**nested_defs(source), **module_level_defs(source)}
    for name, line in sorted(defined.items(), key=lambda item: item[1]):
        if name in GITOPS_ALLOWED:
            continue
        if name in MOVED:
            bad.append(f"gitops.py:{line}: {name} defined; it belongs to {MOVED[name]}")
        elif name in OLD_NAMES:
            bad.append(f"gitops.py:{line}: {name} defined; an old gate name, moved out")
    for name, line in sorted(imported_names(source).items(), key=lambda item: item[1]):
        if name in MOVED:
            bad.append(f"gitops.py:{line}: {name} imported; it belongs to {MOVED[name]}")
        elif name in OLD_NAMES and name not in GITOPS_ALLOWED:
            bad.append(f"gitops.py:{line}: {name} imported; an old gate name, moved out")
    return bad


def owner_failures(modules: Mapping[str, str]) -> list[str]:
    """One message per moved name that is not defined in exactly its owning module."""
    defs = {module: module_level_defs(source) for module, source in modules.items()}
    bad = []
    for name, owner in MOVED.items():
        allowed = UNRELATED.get(name, {})
        found = sorted(m for m, names in defs.items() if name in names and m not in allowed)
        if found != [owner]:
            where = ", ".join(found) or "no module"
            bad.append(f"{name} must be defined only in {owner}, found in {where}")
    return bad


def imports_of(module: str, source: str, target: str) -> list[str]:
    """`module:line` for every import of module `target` (dotted, below beads_orch) in `source`.

    Relative imports resolve from `module`'s package, so a move into a layer folder keeps
    them visible (ADR-0168)."""
    package = module.split(".")[:-1]
    parent, _, leaf = target.rpartition(".")
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            names = [a.name for a in node.names]
            if node.level:
                base = package[: len(package) - (node.level - 1)]
                absmod = ".".join([*base, *(node.module.split(".") if node.module else [])])
            else:
                absmod = (node.module or "").removeprefix("beads_orch").lstrip(".")
            if absmod == target or (absmod == parent and leaf in names):
                found.append(f"{module}:{node.lineno}")
        elif isinstance(node, ast.Import):
            if any(a.name == f"beads_orch.{target}" for a in node.names):
                found.append(f"{module}:{node.lineno}")
    return found


def test_req692_backend_imports_gitops():
    real = (SOURCE / "adapters" / "gatebackends.py").read_text(encoding="utf-8")
    assert imports_of("adapters.gatebackends", real, "app.gitops") == []
    snippet = "def f():\n    x = 1\n    from ..app import gitops\n    return gitops\n"
    assert imports_of("adapters.gatebackends", snippet, "app.gitops") == ["adapters.gatebackends:3"]
    snippet = (
        "def f():\n    from ..app import gitops as g\n    from beads_orch.app.gitops import x\n"
    )
    assert imports_of("adapters.gatebackends", snippet, "app.gitops") == [
        "adapters.gatebackends:2",
        "adapters.gatebackends:3",
    ]
    sibling = "from . import gitops\n"  # adapters.gitops, another module: not counted
    assert imports_of("adapters.gatebackends", sibling, "app.gitops") == []


def test_req692_adapter_copies_equal_services_gate():
    """The adapter's private copies of the pure readers equal `services.gate` (ADR-0119)."""
    from beads_orch.adapters import gate as adapter
    from beads_orch.services import gate as policy

    assert adapter._ID_OK.pattern == policy._ID_OK.pattern
    samples = [
        "FAILED tests/a.py::t1 - boom\nERROR tests/b.py::t2\nFAILED tests/a.py::t1\n",
        "ERROR collecting tests/x.py\nerrors during collection\n",
        "Different tests were collected between gw0 and gw1",
        "worker 'gw3' crashed while running",
        "",
        "FAILED --evil\nFAILED a b\nFAILED " + "x" * 300 + "\nFAILED $(rm).py\n",
        "".join(f"FAILED t{i}.py::x\n" for i in range(15)),
    ]
    for out in samples:
        assert adapter._gate_test_ids(out) == policy.gate_test_ids(out)
        assert adapter._collection_failure(out) == policy.collection_failure(out)


def test_req694_re_export_found():
    """gitops neither defines nor imports a moved or old gate name (REQ-694)."""
    modules = sources()
    assert gitops_failures(modules["app.gitops"] + modules["adapters.git.ops"]) == []
    snippet = "from .app.gate import run_gate\n"
    failures = gitops_failures(snippet)
    assert len(failures) == 1
    assert "gitops.py" in failures[0] and "run_gate" in failures[0]


def test_req694_name_defined_twice():
    """A moved name defined in a second module fails, and the message names both (REQ-694)."""
    modules = sources()
    assert owner_failures(modules) == []
    modules["other"] = "def gate_script(setup, command):\n    return setup + command\n"
    failures = owner_failures(modules)
    assert len(failures) == 1
    assert "gate_script" in failures[0]
    assert "adapters.gate" in failures[0] and "other" in failures[0]


def test_req694_tree_clean():
    """The real tree passes all REQ-692 and REQ-694 checks."""
    modules = sources()
    assert gitops_failures(modules["app.gitops"]) == []
    assert gitops_failures(modules["adapters.git.ops"]) == []
    assert owner_failures(modules) == []
    assert imports_of("adapters.gatebackends", modules["adapters.gatebackends"], "app.gitops") == []


# --- REQ-692 / REQ-693 / REQ-32 / REQ-416: where the gate shell and the gate command are used ---

# Modules (besides adapters.gate and gatebackends) that mention `gate_shell` in a list display
# without running a gate: services.gate hashes it into the fingerprint (REQ-46), doctor probes the
# configured shell (`gate-shell` check). Neither runs a gate command or a gate stage.
SHELL_NOT_A_GATE_COMMAND = {"services.gate", "app.doctor"}
SHELL_OWNERS = {"adapters.gate", "adapters.gatebackends"}
# ADR-0181: no module reads a gate command from a description. The one remaining
# `.startswith("TEST:")` is pipeline.propose's refusal of a second TEST: line, which the write
# ticket removes; it never reads the command.
TEST_LINE_REMAINING_SITES = {"app.pipeline.propose"}


def _mentions_gate_shell(node: ast.AST) -> bool:
    return any(
        (isinstance(n, ast.Attribute) and n.attr == "gate_shell")
        or (isinstance(n, ast.Name) and n.id == "gate_shell")
        for n in ast.walk(node)
    )


def gate_shell_commands(module: str, source: str) -> list[str]:
    """`module:line` for each list or tuple display that splices `gate_shell` into a command."""
    return [
        f"{module}:{node.lineno}"
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.List | ast.Tuple)
        and any(isinstance(e, ast.Starred) and _mentions_gate_shell(e.value) for e in node.elts)
    ]


def test_req692_gate_shell_only_in_adapter():
    modules = sources()
    allowed = SHELL_OWNERS | SHELL_NOT_A_GATE_COMMAND
    bad = [
        hit
        for name, text in modules.items()
        if name not in allowed
        for hit in gate_shell_commands(name, text)
    ]
    assert bad == []
    # the shell backend really builds the command: the check is not vacuous
    assert gate_shell_commands("adapters.gatebackends", modules["adapters.gatebackends"])
    snippet = "def f(C, script):\n    return [*C.gate_shell, script]\n"
    assert gate_shell_commands("elsewhere", snippet) == ["elsewhere:2"]
    assert gate_shell_commands("elsewhere", "def f(gate_shell):\n    return (*gate_shell, 'x')\n")


def test_req692_no_shell_true_in_gate_modules():
    for name in ("services.gate", "adapters.gate", "app.gate"):
        for node in ast.walk(ast.parse(sources()[name])):
            if isinstance(node, ast.keyword) and node.arg == "shell":
                value = node.value
                assert not (isinstance(value, ast.Constant) and value.value is True), (
                    f"{name}:{value.lineno} uses shell=True"
                )
    bad = ast.parse("import subprocess\nsubprocess.run('x', shell=True)\n")
    assert any(
        isinstance(n, ast.keyword)
        and n.arg == "shell"
        and isinstance(n.value, ast.Constant)
        and n.value.value is True
        for n in ast.walk(bad)
    )


def prefix_reads(module: str, source: str) -> list[str]:
    """`module:line` for each call of `.startswith("TEST:")`, in any letter case."""
    return [
        f"{module}:{node.lineno}"
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "startswith"
        and any(
            isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value.upper() == "TEST:"
            for a in node.args
        )
    ]


def test_req693_no_module_reads_a_gate_command_from_a_description():
    modules = sources()
    found = {name for name, text in modules.items() if prefix_reads(name, text)}
    assert found == TEST_LINE_REMAINING_SITES
    snippet = "def f(d):\n    return [x for x in d.splitlines() if x.upper().startswith('TEST:')]\n"
    assert prefix_reads("elsewhere", snippet) == ["elsewhere:2"]


def description_splitters(module: str, source: str) -> list[str]:
    """`module:function` for each function that splits text into lines and tests a line for `TEST:`.

    Looks for a string constant "TEST:" (any case) in a function that also calls `splitlines`,
    `split` or `partition`, or that iterates `.splitlines()`; this is the shape of a description
    reader for the gate prefix.
    """
    hits = []
    for fn in ast.walk(ast.parse(source)):
        if not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        nodes = list(ast.walk(fn))
        has_prefix = any(
            isinstance(n, ast.Constant)
            and isinstance(n.value, str)
            and n.value.strip().upper().rstrip(":") == "TEST"
            and n.value.strip().endswith(":")
            for n in nodes
        )
        splits = any(
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr in {"splitlines", "split", "partition"}
            for n in nodes
        )
        if has_prefix and splits:
            hits.append(f"{module}:{fn.name}")
    return hits


def test_req31_g_only_accessor_reads():
    modules = sources()
    assert {n for n, t in modules.items() if prefix_reads(n, t)} == TEST_LINE_REMAINING_SITES
    # pipeline.propose only refuses a second TEST: line in a proposal; it reads no command
    splitters = [
        h
        for n, t in modules.items()
        if n not in TEST_LINE_REMAINING_SITES
        for h in description_splitters(n, t)
    ]
    assert splitters == [], splitters
    # the scan is not vacuous: it flags a prefix reader, whatever the spelling
    snippet = "def f(d):\n    for x in d.splitlines():\n        if x.upper().startswith('TEST:'):\n            return x\n"
    assert prefix_reads("m", snippet) == ["m:3"]
    assert description_splitters("m", snippet) == ["m:f"]
    assert description_splitters("m", "def g(d):\n    return d.split('test:')[1]\n") == ["m:g"]
