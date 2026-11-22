"""Keep requirement tags resolvable through the threat model and living specs."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from beads_orch.app import reqs
from beads_orch.core import itemdocs

ROW_PATTERN = r"^\| \*\*(REQ-\d+)\*\*"
INDEX_PATTERN = r"^\| (REQ-\d+) \| (security|functional|spec|merged|obsolete) \|"
REGISTER_PATTERN = r"^\| (REQ-\d+) \| (security|functional|spec|merged|obsolete) \| ([^\n]+) \|$"


def problems(
    register: str, files: set[str], test_sources: dict[str, str], spec_dirs: set[str]
) -> list[str]:
    """Return failures by id, reading the register, file names and Python as text only."""
    index = re.findall(REGISTER_PATTERN, register, re.M)
    indexed = {rid for rid, _, _ in index}
    failures = []
    for rid, kind, where in index:
        if kind == "merged":
            target = re.match(r"into (REQ-\d+), case \([a-z]\)", where)
            if target is None or f"{target.group(1)}.md" not in files:
                failures.append(f"{rid}: merged register line has no target file: {where}")
        elif kind == "spec":
            capability = where.partition(":")[0].strip()
            if capability not in spec_dirs:
                failures.append(f"{rid}: spec register line has no spec file: {where}")

    referenced = set()
    for source in test_sources.values():
        referenced.update(
            f"REQ-{number}"
            for number in re.findall(r"^\s*(?:async\s+)?def test_req(\d+)", source, re.M)
        )
        referenced.update(re.findall(r"\breq\(\s*['\"](REQ-\d+)['\"]\s*\)", source))
    for rid in sorted(referenced - indexed, key=lambda rid: int(rid[4:])):
        failures.append(f"{rid}: test id has no register line")
    return failures


def misplaced(security_dir: Path) -> list[str]:
    """Return the other Markdown files directly in the directory that hold REQ rows or lines."""
    found = []
    for path in sorted(security_dir.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        if re.search(ROW_PATTERN, text, re.M) or re.search(INDEX_PATTERN, text, re.M):
            found.append(f"{path.name}: holds REQ rows or register lines")
    return found


def spec_dirs(root: Path) -> set[str]:
    """Return living and open-change capability names."""
    living = {path.parent.name for path in (root / "openspec/specs").glob("*/spec.md")}
    open_changes = {
        path.parent.name for path in (root / "openspec/changes").glob("*/specs/*/spec.md")
    }
    return living | open_changes


def test_req_index_resolves_in_this_repo():
    root = Path(__file__).resolve().parents[2]
    folder = root / "docs/security/requirements"
    register = (folder / "README.md").read_text(encoding="utf-8")
    files = {path.name for path in folder.glob("REQ-*.md")}
    sources = {
        str(path.relative_to(root)): path.read_text(encoding="utf-8")
        for path in (root / "tests").rglob("*.py")
    }
    assert problems(register, files, sources, spec_dirs(root)) == []
    assert misplaced(root / "docs/security") == []
    items = {
        name: itemdocs.parse_item(itemdocs.REQ, (folder / name).read_text(encoding="utf-8"))
        for name in sorted(files)
    }
    risks = (root / "docs/security/risk-register.md").read_text(encoding="utf-8")
    assert itemdocs.check(itemdocs.REQ, items, register.splitlines(), risks) == []
    assert reqs.check_problems(root / "docs/security") == []
    lines = {m[0]: m[1:] for m in re.findall(REGISTER_PATTERN, register, re.M)}
    # Duplicate rows: REQ-110 keeps one file, REQ-116 and REQ-134 are merged into it.
    assert "REQ-110.md" in files
    for rid in ("REQ-116", "REQ-134"):
        assert lines[rid][0] == "merged"
        assert lines[rid][1].startswith("into REQ-110, case (")
        assert f"{rid}.md" not in files
    # Former functional rows live in specs; no file is left for them.
    assert lines["REQ-91"][0] == "spec" and lines["REQ-91"][1].startswith("agent-strategies:")
    assert lines["REQ-254"][0] == "spec" and lines["REQ-254"][1].startswith("test-harness:")
    # Functional rows keep a file that names the ticket moving them; CLI rules map to specs.
    functional = [rid for rid, (kind, _) in lines.items() if kind == "functional"]
    assert functional
    for rid in functional:
        text = (folder / f"{rid}.md").read_text("utf-8")
        assert re.search(r"^- Moving: beads-orch-\w+", text, re.M), rid
    assert lines["REQ-208"][0] == "spec" and lines["REQ-208"][1].startswith("agent-prompt-rules:")


def _register_folder(tmp_path: Path) -> Path:
    """A security folder with one REQ item whose register matches its file."""
    item = itemdocs.Item(
        "REQ-1",
        "Title",
        (("Class", "security"), ("Risks", "R-1"), ("Blocks release", "yes")),
        "MUST work.",
        (("a", "Case one."),),
    )
    sec = tmp_path / "sec"
    (sec / "requirements").mkdir(parents=True)
    (sec / "risk-register.md").write_text("| **R-1** | a risk |\n", encoding="utf-8")
    path = sec / "requirements" / "REQ-1.md"
    path.write_text(itemdocs.render_item(itemdocs.REQ, item), encoding="utf-8")
    register = itemdocs.render_register(itemdocs.REQ, [item], [])
    (sec / "requirements" / "README.md").write_text(register, encoding="utf-8")
    return sec


def test_req755_guard_reports_a_forged_security_line(tmp_path):
    sec = _register_folder(tmp_path)
    readme = sec / "requirements" / "README.md"
    readme.write_text(
        readme.read_text(encoding="utf-8") + "| REQ-5 | security | [Forged](REQ-5.md) |\n",
        encoding="utf-8",
    )
    found = reqs.check_problems(sec)
    assert len(found) == 1
    assert found[0].startswith("REQ-5: extra line")


def test_req755_guard_reports_a_stale_title(tmp_path):
    sec = _register_folder(tmp_path)
    retitled = itemdocs.Item(
        "REQ-1",
        "New title",
        (("Class", "security"), ("Risks", "R-1"), ("Blocks release", "yes")),
        "MUST work.",
        (("a", "Case one."),),
    )
    (sec / "requirements" / "REQ-1.md").write_text(
        itemdocs.render_item(itemdocs.REQ, retitled), encoding="utf-8"
    )
    found = [p for p in reqs.check_problems(sec) if p.startswith("REQ-1: differing line")]
    assert len(found) == 1
    assert "[New title](REQ-1.md)" in found[0]


def test_spec_dirs_include_open_changes(tmp_path):
    for relative in (
        "openspec/specs/a/spec.md",
        "openspec/changes/c1/specs/b/spec.md",
        "openspec/changes/archive/old/specs/z/spec.md",
    ):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
    assert spec_dirs(tmp_path) == {"a", "b"}


@pytest.mark.parametrize(
    ("index_line", "source", "spec_dirs", "offending_id"),
    [
        pytest.param("", "def test_req999_x(): pass", set(), "REQ-999", id="missing-name"),
        # Split the synthetic marker so the repo scan does not treat it as a real tag.
        pytest.param("", '@pytest.mark.req("' + 'REQ-999")', set(), "REQ-999", id="missing-marker"),
        pytest.param(
            "| REQ-7 | spec | instance-lock: Single instance |",
            'def test_req7_x(): pass\n@pytest.mark.req("REQ-7")',
            {"instance-lock"},
            None,
            id="moved-id",
        ),
        pytest.param(
            "| REQ-9 | merged | into REQ-500, case (b) |",
            "",
            set(),
            "REQ-9",
            id="missing-merged-target",
        ),
        pytest.param("| REQ-9 | spec | nosuch: x |", "", set(), "REQ-9", id="missing-spec-target"),
    ],
)
def test_index_resolution_scenarios(index_line, source, spec_dirs, offending_id):
    register = f"| ID | class | where |\n|---|---|---|\n{index_line}\n"
    found = problems(register, {"REQ-1.md"}, {"tests/test_example.py": source}, spec_dirs)
    if offending_id is None:
        assert found == []
    else:
        assert len(found) == 1
        assert found[0].startswith(f"{offending_id}:")


@pytest.mark.parametrize(
    ("name", "line"),
    [
        # Split the synthetic ids so the repo scan does not treat them as real tags.
        ("threat-model.md", "| **" + "REQ-999** | x |"),
        ("threat-model.md", "| " + "REQ-999 | spec | x |"),
        ("security-requirements.md", "| " + "REQ-999 | spec | x |"),
    ],
    ids=["row", "register-line", "stub"],
)
def test_requirement_line_outside_the_requirements_file(tmp_path, name, line):
    (tmp_path / name).write_text(f"# Heading\n\n{line}\n", "utf-8")
    found = misplaced(tmp_path)
    assert len(found) == 1
    assert found[0].startswith(f"{name}:")


def _slug(heading: str) -> str:
    return re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", heading.strip().lower()))


def _sections(text: str) -> dict[str, str]:
    """Level-2 sections of a Markdown file: heading text -> body."""
    parts = re.split(r"^## (.+)$", text, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


# Moved diagrams: DFD heading in dfd.md -> section of threat-model.md that links it.
# Fixed list, independent of the files, so dropping a diagram and its link fails.
MOVED_DIAGRAMS = [
    ("Data flow diagram — test-fake binaries", "Trust boundaries"),
    (
        "Agent-hardening trust surfaces (ADR-0007, agent-hardening)",
        "Agent-hardening trust surfaces (ADR-0007, agent-hardening)",
    ),
    ("Gate-correctness trust surfaces (ADR-0011)", "Gate-correctness trust surfaces (ADR-0011)"),
    ("Plan-integrity trust surfaces (ADR-0012)", "Plan-integrity trust surfaces (ADR-0012)"),
    ("Gate-efficiency trust surfaces (ADR-0013)", "Gate-efficiency trust surfaces (ADR-0013)"),
    (
        "Attempt-check and type-check surfaces (ADR-0040)",
        "Attempt-check and type-check surfaces (ADR-0040)",
    ),
    ("Single-repo-mode trust surfaces (ADR-0014)", "Single-repo-mode trust surfaces (ADR-0014)"),
    ("Agent-strategies trust surfaces (ADR-0015)", "Agent-strategies trust surfaces (ADR-0015)"),
    ("Agent-tool-lists trust surfaces (ADR-0016)", "Agent-tool-lists trust surfaces (ADR-0016)"),
    ("Result-without-shell surfaces (ADR-0017)", "Result-without-shell surfaces (ADR-0017)"),
    ("Send-back-integrity surfaces (ADR-0018)", "Send-back-integrity surfaces (ADR-0018)"),
    ("Change-integration surfaces (ADR-0019)", "Change-integration surfaces (ADR-0019)"),
    ("Flow-order surfaces (ADR-0021)", "Flow-order surfaces (ADR-0021)"),
    ("Run-journal surfaces (ADR-0022)", "Run-journal surfaces (ADR-0022)"),
    ("Orch-doctor trust surfaces (ADR-0023)", "Orch-doctor trust surfaces (ADR-0023)"),
    ("Approval-policy surfaces (ADR-0024)", "Approval-policy surfaces (ADR-0024)"),
    ("Candidate-ranking surfaces (ADR-0025)", "Candidate-ranking surfaces (ADR-0025)"),
    ("Change-pipeline surfaces (ADR-0026)", "Change-pipeline surfaces (ADR-0026)"),
    ("Role-routing surfaces (ADR-0027)", "Role-routing surfaces (ADR-0027)"),
    ("Gate-scope surfaces (ADR-0028)", "Gate-scope surfaces (ADR-0028)"),
    ("Test-budget surfaces (ADR-0029)", "Test-budget surfaces (ADR-0029)"),
    ("Short-command and pause surfaces (ADR-0030)", "Short-command and pause surfaces (ADR-0030)"),
    ("Shared gate-failure surfaces (ADR-0033)", "Shared gate-failure surfaces (ADR-0033)"),
    ("Secret-reference surfaces (ADR-0035)", "Secret-reference surfaces (ADR-0035)"),
    ("Needs-human-triage surfaces (ADR-0048)", "Question-triage surfaces (ADR-0037)"),
    ("Office-hours surfaces (ADR-0045)", "Office-hours surfaces (ADR-0045)"),
    ("Parallel-dispatch surfaces (ADR-0046)", "Parallel-dispatch surfaces (ADR-0046)"),
    ("Id-allocation assessment (ADR-0051)", "Id-allocation assessment (ADR-0051)"),
    ("Runtime-visibility assessment (ADR-0057)", "Runtime-visibility assessment (ADR-0057)"),
    ("Container-engine surfaces (ADR-0083)", "Trust boundaries"),
    ("Review-requests surfaces (ADR-0090)", "Review-requests trust surfaces (ADR-0090)"),
    ("Gate-selection surfaces (ADR-0175)", "Gate-selection assessment (ADR-0175)"),
]


def test_threat_model_split_scenarios():
    root = Path(__file__).resolve().parents[2]
    security = root / "docs/security"
    model = (security / "threat-model.md").read_text(encoding="utf-8")
    # Reading the model files: the other files are listed; no REQ row, R- row or Mermaid block.
    for name in ("requirements/README.md", "risk-register.md", "dfd.md"):
        assert f"]({name})" in model
    assert not re.search(r"^\| \*\*(REQ|R)-\d+\*\*", model, re.M)
    assert "```mermaid" not in model and "~~~mermaid" not in model
    # The scope and the trust boundaries stay in the model.
    model_sections = _sections(model)
    assert {"Scope and risk acceptance", "Trust boundaries"} <= set(model_sections)
    # Link to a moved diagram: every expected diagram is in dfd.md with a Mermaid block and is
    # linked from the model section of the same surface; nothing else is linked.
    dfd_sections = _sections((security / "dfd.md").read_text(encoding="utf-8"))
    assert len(MOVED_DIAGRAMS) == 32
    for dfd_heading, model_heading in MOVED_DIAGRAMS:
        assert "```mermaid" in dfd_sections[dfd_heading], dfd_heading
        link = f"](dfd.md#{_slug(dfd_heading)})"
        assert link in model_sections[model_heading], (dfd_heading, model_heading)
    expected_anchors = {_slug(h) for h, _ in MOVED_DIAGRAMS}
    linked = set(re.findall(r"\]\(dfd\.md#([^)]+)\)", model))
    assert linked == expected_anchors
    # Docs site: the Architecture navigation lists the four model pages.
    index = (root / "docs/index.md").read_text(encoding="utf-8")
    architecture = index.split(":caption: Architecture", 1)[1].split("```", 1)[0]
    for page in ("threat-model", "requirements/README", "risk-register", "dfd"):
        assert f"/docs/security/{page}\n" in architecture
