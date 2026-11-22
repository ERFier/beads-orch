"""The documentation site configuration, extra and navigation (ADR-0058)."""

from __future__ import annotations

import ast
import re
import runpy
import tomllib
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
CAPTIONS = [
    "Getting started",
    "Workflows",
    "How orch works",
    "Architecture",
    "Dependencies",
    "Ideas and decisions",
    "Reference",
    "Contributing",
]


# Pages deliberately outside the navigation, exempt by exact path only.
ORPHAN_STUBS = {
    "docs/security/security-requirements.md": "legacy pointer to the register, beads-orch-npu8o.13"
}


def load_conf() -> dict[str, Any]:
    return runpy.run_path(str(ROOT / "docs" / "conf.py"))


def snapshot_repo() -> dict[str, bytes | None]:
    """Every repository path with its content (None for a directory), caches left out."""
    skip = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".venv"}
    snap: dict[str, bytes | None] = {}
    for path in ROOT.rglob("*"):
        if skip & set(path.relative_to(ROOT).parts):
            continue
        rel = path.relative_to(ROOT).as_posix()
        snap[rel] = path.read_bytes() if path.is_file() else None
    return snap


def glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Translate a Sphinx-style pattern: ``**`` crosses directories, ``*`` does not."""
    out = ""
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(out + r"\Z")


def matches(path: str, patterns: list[str]) -> bool:
    return any(glob_to_regex(p).match(path) for p in patterns)


def included_files(conf: dict[str, Any]) -> list[str]:
    """Repo-relative paths of every file the site builds, the root page excluded."""
    found = []
    for path in sorted(ROOT.rglob("*.md")):
        rel = path.relative_to(ROOT).as_posix()
        if (
            rel.startswith((".git/", "node_modules/", "docs/reference/generated/"))
            or "/.git/" in rel
        ):
            continue
        if matches(rel, conf["include_patterns"]) and not matches(rel, conf["exclude_patterns"]):
            if rel != conf["root_doc"] + ".md":
                found.append(rel)
    return found


def parse_toctrees(text: str) -> list[dict[str, Any]]:
    """The MyST toctree blocks of a page: caption, glob flag and entries."""
    trees = []
    for m in re.finditer(r"^```\{toctree\}\n(.*?)^```$", text, re.S | re.M):
        caption, is_glob, entries, rooted = "", False, [], []
        for line in m.group(1).splitlines():
            line = line.strip()
            if line.startswith(":caption:"):
                caption = line.removeprefix(":caption:").strip()
            elif line == ":glob:":
                is_glob = True
            elif line and not line.startswith(":"):
                entries.append(line.lstrip("/"))
                rooted.append(line.startswith("/"))
        trees.append({"caption": caption, "glob": is_glob, "entries": entries, "rooted": rooted})
    return trees


def uncovered(files: list[str], trees: list[dict[str, Any]], root: Path = ROOT) -> list[str]:
    docnames = {t_entry for t in trees for t_entry in t["entries"] if not t["glob"]}
    globs = [e for t in trees if t["glob"] for e in t["entries"]]
    for page in sorted(docnames):
        # A listed page may carry its own glob toctree (the requirements register).
        source = root / f"{page}.md"
        if not source.is_file():
            continue
        for tree in parse_toctrees(source.read_text(encoding="utf-8")):
            if tree["glob"]:
                base = Path(page).parent
                globs += [
                    e if rooted else (base / e).as_posix()
                    for e, rooted in zip(tree["entries"], tree["rooted"], strict=True)
                ]
    missing = []
    for rel in files:
        doc = rel.removesuffix(".md")
        if doc not in docnames and not matches(doc, globs):
            missing.append(rel)
    return missing


def undeclared_upper_bounds(table: dict[str, list[str]]) -> list[str]:
    return [
        f"{extra}: {entry}"
        for extra, entries in table.items()
        for entry in entries
        if ">=" not in entry or "<" not in entry
    ]


def link_label(label: str) -> str:
    return " ".join(label.split()).casefold()


def reference_definitions(text: str) -> dict[str, str]:
    """Destination of every link reference definition, keyed by its normalised label."""
    definition = re.compile(
        r"^ {0,3}\[((?:\\.|[^\]\\])+)\]:[ \t]*(<[^>]*>|\S+?)"
        r"(?:[ \t]+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?[ \t]*$"
    )
    found: dict[str, str] = {}
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        if in_fence:
            continue
        match = definition.fullmatch(line)
        if match is None or match[1].startswith("^"):
            continue
        destination = match[2]
        if destination.startswith("<") and destination.endswith(">"):
            destination = destination[1:-1]
        found.setdefault(link_label(match[1]), destination)
    return found


LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
REF = re.compile(r"!?\[([^\]]+)\](?:\[([^\]]*)\]|(?![\[(:]))")


def relative_links(path: Path) -> list[tuple[int, str]]:
    """Line and file part of every relative Markdown link on a page (URLs, anchors skipped)."""
    text = path.read_text()
    defs = reference_definitions(text)
    found = []
    in_fence = False
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        if in_fence:
            continue
        line = re.sub(r"`[^`]*`", "", line)
        hits = [(match.start(), match[1]) for match in LINK.finditer(line)]
        for match in REF.finditer(line):
            if match[0].startswith("!"):
                continue
            target = defs.get(link_label(match[2] or match[1]))
            if target is None:
                continue
            hits.append((match.start(), target))
        for _, target in sorted(hits, key=lambda hit: hit[0]):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            file_part = target.split("#", 1)[0]
            if file_part:
                found.append((number, file_part))
    return found


def missing_links(path: Path) -> list[str]:
    return [
        f"{path.name}:{number}: {target}"
        for number, target in relative_links(path)
        if not (
            ROOT / target.lstrip("/") if target.startswith("/") else path.parent / target
        ).exists()
    ]


def link_checked_pages() -> list[Path]:
    pages = [ROOT / "docs" / "index.md"]
    pages += [ROOT / "docs" / name for name in ("beads.md", "dependencies.md", "ideas.md")]
    for sub in ("guide", "reference"):
        pages += sorted((ROOT / "docs" / sub).rglob("*.md"))
    return pages


def test_req302_sources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = snapshot_repo()
    monkeypatch.chdir(tmp_path)
    conf = load_conf()
    assert snapshot_repo() == before
    assert list(tmp_path.iterdir()) == []
    assert conf["root_doc"] == "docs/index"
    assert conf["include_patterns"] == [
        "README.md",
        "CONTRIBUTING.md",
        "CHANGELOG.md",
        "AGENTS.md",
        "docs/*.md",
        "docs/**/*.md",
        "openspec/specs/*/spec.md",
    ]
    assert conf["exclude_patterns"] == [
        "docs/_build/**",
        "openspec/changes/**",
    ]
    inc, exc = conf["include_patterns"], conf["exclude_patterns"]
    for rel in (
        "CLAUDE.md",
        "openspec/changes/docs-site/proposal.md",
        "openspec/changes/x/spec.md",
    ):
        assert not matches(rel, inc) or matches(rel, exc), rel


def test_req303_strict_offline() -> None:
    conf = load_conf()
    assert conf["suppress_warnings"] == ["myst.header"]
    assert not any("intersphinx" in name for name in conf["extensions"])


def test_req303_mermaid_fences_rendered() -> None:
    conf = load_conf()
    fence = re.compile(r"^ *(`{3,}|~{3,}) *\{?mermaid\}?\s*$", re.MULTILINE)
    pages = [
        rel
        for path in ROOT.rglob("*.md")
        if not {".git", ".venv", "_build"} & set(path.relative_to(ROOT).parts)
        for rel in [path.relative_to(ROOT).as_posix()]
        if matches(rel, conf["include_patterns"]) and not matches(rel, conf["exclude_patterns"])
        if fence.search(path.read_text())
    ]
    assert "docs/architecture.md" in pages
    assert "sphinxcontrib.mermaid" in conf["extensions"]
    assert "mermaid" in conf["myst_fence_as_directive"]
    docs = tomllib.loads((ROOT / "pyproject.toml").read_text())
    extra = docs["project"]["optional-dependencies"]["docs"]
    assert any(e.startswith("sphinxcontrib-mermaid") for e in extra)


@pytest.mark.parametrize(
    ("table", "reported"),
    [
        ({"docs": ["sphinx>=8,<10"]}, []),
        ({"docs": ["sphinx>=8", "furo>=1,<2"]}, ["docs: sphinx>=8"]),
    ],
)
def test_req305_docs_extra(table: dict[str, list[str]], reported: list[str]) -> None:
    assert undeclared_upper_bounds(table) == reported
    data = tomllib.loads((ROOT / "pyproject.toml").read_text())
    docs = data["project"]["optional-dependencies"]["docs"]
    assert undeclared_upper_bounds({"docs": docs}) == []
    assert data["project"]["dependencies"] == []
    banned = {"sphinx", "sphinxcontrib", "myst_parser", "furo"}
    for path in (ROOT / "src" / "beads_orch").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                assert name.split(".")[0] not in banned, f"{path}: {name}"


def test_req306_navigation(tmp_path: Path) -> None:
    conf = load_conf()
    trees = parse_toctrees((ROOT / "docs" / "index.md").read_text())
    assert [t["caption"] for t in trees] == CAPTIONS
    assert uncovered([f for f in included_files(conf) if f not in ORPHAN_STUBS], trees) == []
    assert uncovered(["docs/new.md"], trees) == ["docs/new.md"]
    # The exemption is still needed and correct: each stub exists, is an orphan, is unreachable.
    for stub in ORPHAN_STUBS:
        assert (ROOT / stub).read_text(encoding="utf-8").startswith("---\norphan: true\n")
        assert uncovered([stub], trees) == [stub]
    # Another orphan page is still reported.
    assert uncovered(["docs/new-orphan.md"], trees) == ["docs/new-orphan.md"]
    # A requirement file outside the register's glob is still reported.
    stray = "docs/security/other/REQ-1.md"
    assert uncovered([stray], trees) == [stray]
    # A listed page's glob entries: relative to its directory, or from the root if absolute.
    for entry, hit, miss in (
        ("REQ-*", "docs/reg/REQ-1.md", "docs/other/REQ-1.md"),
        ("/docs/abs/REQ-*", "docs/abs/REQ-1.md", "docs/reg/REQ-1.md"),
    ):
        (tmp_path / "docs/reg").mkdir(parents=True, exist_ok=True)
        (tmp_path / "docs/reg/README.md").write_text(
            f"```{{toctree}}\n:glob:\n\n{entry}\n```\n", encoding="utf-8"
        )
        listed = [{"caption": "", "glob": False, "entries": ["docs/reg/README"], "rooted": [False]}]
        assert uncovered([hit, miss], listed, tmp_path) == [miss]
    workflows = next(t["entries"] for t in trees if t["caption"] == "Workflows")
    assert workflows == [
        "docs/guide/ticket-life",
        "docs/guide/questions",
        "docs/guide/approvals",
        "docs/guide/changes",
        "docs/specs",
        "docs/guide/candidates",
        "docs/guide/skills",
        "docs/guide/operations",
    ]
    how = next(t for t in trees if t["caption"] == "How orch works")
    assert how["glob"] is True
    assert how["entries"] == ["docs/guide/how/*"]
    getting_started = next(t["entries"] for t in trees if t["caption"] == "Getting started")
    assert getting_started == ["README", "docs/guide/getting-started"]
    assert [m for page in link_checked_pages() for m in missing_links(page)] == []


def test_req306_guide_page_in_navigation() -> None:
    trees = parse_toctrees((ROOT / "docs" / "index.md").read_text())
    assert uncovered(["docs/guide/how/gate-debt.md"], trees) == []
    only_how = [t for t in trees if t["caption"] != "How orch works"]
    assert uncovered(["docs/guide/how/gate-debt.md"], only_how) == ["docs/guide/how/gate-debt.md"]
    assert uncovered([f for f in included_files(load_conf()) if f not in ORPHAN_STUBS], trees) == []


def test_req306_ideas_link_adrs() -> None:
    text = (ROOT / "docs" / "ideas.md").read_text()
    paragraphs = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    body = [p for p in paragraphs if not p.lstrip().startswith("#")]
    sections = [p for p in paragraphs if p.lstrip().startswith("## ")]
    assert len(sections) == 10
    assert len(body) == 11
    for paragraph in body:
        assert re.search(r"\]\(adr/\d{4}-[^)\s]+\.md\)", paragraph), paragraph[:40]


def test_req305_dependencies_versions() -> None:
    text = (ROOT / "docs" / "dependencies.md").read_text()
    pyproject = (ROOT / "pyproject.toml").read_text()
    go_mod = (ROOT / "tests" / "fakes" / "bd-go" / "go.mod").read_text()
    bounds = re.findall(r"(?:>=|<)\d+(?:\.\d+)*", text)
    assert bounds
    for bound in bounds:
        assert bound in pyproject, bound
    go_versions = re.findall(r"\bgo ?\d+(?:\.\d+)+", text)
    assert go_versions
    for version in go_versions:
        assert version.replace(" ", "") in go_mod.replace(" ", ""), version


def test_req306_approvals_page_links() -> None:
    targets = [target for _, target in relative_links(ROOT / "docs" / "guide" / "approvals.md")]
    assert "../extending.md" in targets
    assert "../adr/0024-approval-policy-and-risk-score.md" in targets
    text = (ROOT / "docs" / "guide" / "approvals.md").read_text()
    assert "../extending.md#merge-approval-" in text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("[target]: missing.md", {"target": "missing.md"}),
        ('  [Two  Words]: <a b.md> "T"', {"two words": "a b.md"}),
        ("[x]: y.md 'T'", {"x": "y.md"}),
        ("[x]: y.md (T)", {"x": "y.md"}),
        ("[a]: first.md\n[a]: second.md", {"a": "first.md"}),
        ("```\n[x]: y.md\n```", {}),
        ("    [x]: y.md", {}),
        ("[^1]: note", {}),
        ("text [x]: y.md", {}),
    ],
)
def test_req306_reference_definitions(text: str, expected: dict[str, str]) -> None:
    assert reference_definitions(text) == expected


@pytest.mark.parametrize(
    ("body", "reported"),
    [
        ("# T\n\n[x](missing.md)\n", ["page.md:3: missing.md"]),
        ("# T\n[x](missing.md#sec)\n", ["page.md:2: missing.md"]),
        ("# T\n[x](#anchor) [y](https://example.org/a.md)\n", []),
        ("# T\n[m](mailto:a@b.c) [ok](page.md#t)\n", []),
        ("# T\n- [x][link](missing.md)\n", ["page.md:2: missing.md"]),
        ("# T\n[Missing][target]\n\n[target]: missing.md\n", ["page.md:2: missing.md"]),
        ("# T\n[Target][]\n\n[target]: missing.md#s\n", ["page.md:2: missing.md"]),
        ("# T\nSee [target].\n\n[target]: missing.md\n", ["page.md:2: missing.md"]),
        ("# T\n[ok][p]\n\n[p]: page.md\n", []),
        ("# T\n[a][w] [b][h]\n\n[w]: https://example.org/x.md\n[h]: #anchor\n", []),
        ("# T\n- [x] done [nolabel]\n", []),
        ("# T\n`[a][t]`\n\n[t]: missing.md\n", []),
        ("# T\n[^1]: See [x](missing.md).\n", ["page.md:2: missing.md"]),
        ("# T\n[missing][undefined] [collapsed][]\n", []),
        ("# T\n![a][t] ![t][] ![t]\n\n[t]: missing.md\n", []),
        ("# T\n```\n[a][t]\n```\n\n[t]: missing.md\n", []),
        (
            "# T\n[a][t] [b](second.md) [t]\n\n[t]: first.md\n",
            ["page.md:2: first.md", "page.md:2: second.md", "page.md:2: first.md"],
        ),
    ],
)
def test_req306_link_check_reports_missing(tmp_path: Path, body: str, reported: list[str]) -> None:
    page = tmp_path / "page.md"
    page.write_text(body)
    assert missing_links(page) == reported


SHA_USES = re.compile(r"^\s*(?:-\s*)?uses:\s*\S+@[0-9a-f]{40}\s+#\s*v\d", re.M)
BUILD_CMD = "python -m sphinx -W --keep-going -b html -c docs ."


DEPLOY_IF = (
    "vars.DOCS_PAGES == 'true' && (github.event_name == 'push' "
    "&& github.ref == 'refs/heads/main' || github.event_name == 'workflow_dispatch')"
)
UNPINNED = "a uses: is not pinned to a 40-hex SHA"
TARGET = "the trigger is pull_request_target"
NO_PR = "the trigger pull_request is missing"
WORKFLOW_PERMS = "the workflow-level permissions is not only contents: read"
BUILD_WRITE = "pages: write or id-token: write outside the deploy job"
DEPLOY_COND = "the deploy if: is not push to main or workflow_dispatch"
SECRETS = "the workflow uses a secrets. expression"
PERSIST = "actions/checkout does not set persist-credentials: false"


KEY_LINE = re.compile(r"^( *)([\w.-]+|\"[^\"]*\"|'[^']*')[ ]*:(?:[ ]+(.*?))?[ ]*$")
UNPARSED = "\0unparsed"
FALSE_VALUE = re.compile(r"^[\"']?false[\"']?[ ]*(?:#.*)?$")
READ_ENTRY = re.compile(r"^ +[\w-]+:[ ]+(?:read|none)[ ]*(?:#.*)?$")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _significant(line: str) -> bool:
    return bool(line.strip()) and not line.lstrip().startswith("#")


def _span_end(lines: list[str], start: int, indent: int) -> int:
    """Index of the first significant line after start that is indented at or below indent."""
    for i in range(start + 1, len(lines)):
        if _significant(lines[i]) and _indent(lines[i]) <= indent:
            return i
    return len(lines)


def _direct_keys(lines: list[str], start: int, end: int, indent: int) -> dict[str, tuple[str, int]]:
    """Keys of the mapping whose entries sit at exactly indent, block scalars skipped."""
    keys: dict[str, tuple[str, int]] = {}
    skip_above: int | None = None
    for i in range(start, end):
        line = lines[i]
        if not line.strip():
            continue
        if skip_above is not None:
            if _indent(line) > skip_above:
                continue
            skip_above = None
        if not _significant(line) or _indent(line) != indent:
            continue
        found = KEY_LINE.match(line)
        if found is None:
            if not line.lstrip().startswith("- "):
                keys.setdefault(UNPARSED, (line, i))
            continue
        value = found.group(3) or ""
        name = found.group(2)
        if name[0] in "\"'":
            name = name[1:-1]
        keys.setdefault(name, (value, i))
        if value.startswith(("|", ">")):
            skip_above = indent
    return keys


def _only_read_entries(lines: list[str], key: tuple[str, int], indent: int) -> bool:
    """True when the permissions key is a block mapping of read/none entries only."""
    value, idx = key
    if value:
        return False
    body = [x for x in lines[idx + 1 : _span_end(lines, idx, indent)] if _significant(x)]
    return bool(body) and all(_indent(x) == indent + 2 and READ_ENTRY.match(x) for x in body)


def workflow_problems(text: str) -> list[str]:
    """Return the permission and pin problems of a docs workflow, read as text.

    The permissions and persist-credentials checks fail closed: a form the line scan does not
    support (inline mapping, shorthand, block scalar) counts as the problem.
    """
    problems: list[str] = []
    lines = text.split("\n")
    for ref in re.findall(r"^\s*(?:-\s*)?uses:\s*(\S*)", text, re.M):
        if not re.search(r"@[0-9a-f]{40}$", ref):
            problems.append(UNPINNED)
    top = _direct_keys(lines, 0, len(lines), 0)
    on = top.get("on")
    triggers: dict[str, tuple[str, int]] = {}
    if on is not None:
        triggers = _direct_keys(lines, on[1] + 1, _span_end(lines, on[1], 0), 2)
    if "pull_request_target" in triggers or UNPARSED in triggers or (on and "target" in on[0]):
        problems.append(TARGET)
    if "pull_request" not in triggers:
        problems.append(NO_PR)
    perms = top.get("permissions")
    if UNPARSED in top or perms is None or not _only_read_entries(lines, perms, 0):
        problems.append(WORKFLOW_PERMS)
    else:
        entries = _direct_keys(lines, perms[1] + 1, _span_end(lines, perms[1], 0), 2)
        if {k: v[0] for k, v in entries.items()} != {"contents": "read"}:
            problems.append(WORKFLOW_PERMS)
    jobs = top.get("jobs")
    job_keys: dict[str, tuple[str, int]] = {}
    if jobs is not None:
        job_keys = _direct_keys(lines, jobs[1] + 1, _span_end(lines, jobs[1], 0), 2)
    build_write = jobs is not None and bool(jobs[0])
    for name, (value, idx) in job_keys.items():
        end = _span_end(lines, idx, 2)
        if name == UNPARSED or (name != "deploy" and value):
            build_write = True
            continue
        fields = _direct_keys(lines, idx + 1, end, 4)
        job_perms = fields.get("permissions")
        if name == "deploy":
            continue
        if UNPARSED in fields or (job_perms and not _only_read_entries(lines, job_perms, 4)):
            build_write = True
    if build_write:
        problems.append(BUILD_WRITE)
    deploy = job_keys.get("deploy")
    cond = None
    if deploy is not None:
        cond = _direct_keys(lines, deploy[1] + 1, _span_end(lines, deploy[1], 2), 4).get("if")
    if cond is None or cond[0] != DEPLOY_IF:
        problems.append(DEPLOY_COND)
    if re.search(r"\$\{\{[^}]*\bsecrets\.", text):
        problems.append(SECRETS)
    for i, line in enumerate(lines):
        item = re.match(r"^( *)- ", line)
        if item is None:
            continue
        dash = len(item.group(1))
        step = list(lines)
        step[i] = " " * (dash + 2) + line[dash + 2 :]
        keys = _direct_keys(step, i, _span_end(lines, i, dash), dash + 2)
        if not keys.get("uses", ("", 0))[0].startswith("actions/checkout@"):
            continue
        with_key = keys.get("with")
        if with_key is None or with_key[0]:
            problems.append(PERSIST)
            continue
        inputs = _direct_keys(
            lines, with_key[1] + 1, _span_end(lines, with_key[1], dash + 2), dash + 4
        )
        persist = inputs.get("persist-credentials")
        if persist is None or not FALSE_VALUE.match(persist[0]):
            problems.append(PERSIST)
    return problems


def workflow_text() -> str:
    return (ROOT / ".github" / "workflows" / "docs.yml").read_text(encoding="utf-8")


def test_req304_workflow() -> None:
    text = workflow_text()
    assert workflow_problems(text) == []
    assert re.search(r"^on:\n  pull_request:\n    branches: \[develop, main\]", text, re.M)
    assert re.search(r"^  push:\n    branches: \[develop, main\]", text, re.M)
    assert re.search(r"^  workflow_dispatch:", text, re.M)
    assert len(re.findall(r"^\s*(?:-\s*)?uses:.*$", text, re.M)) == 5
    assert len(SHA_USES.findall(text)) == len(re.findall(r"^\s*(?:-\s*)?uses:.*$", text, re.M))
    _, _, deploy = text.partition("\n  deploy:\n")
    assert "pages: write" in deploy and "id-token: write" in deploy
    assert "needs: build" in deploy


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        (
            "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1  # v7.0.1",
            "actions/checkout@v4",
            UNPINNED,
        ),
        (
            "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0  # v7.1.0",
            "actions/setup-python@v4  # previously @6d4fd22b20465ccc0f7354476588e8df7c9ca0e0",
            UNPINNED,
        ),
        ("  pull_request:\n    branches: [develop, main]\n", "", NO_PR),
        (
            "actions/deploy-pages@368f82528645a54fb793d4d04e342629a3f51346  # v5.0.1\n",
            "actions/deploy-pages@368f82528645a54fb793d4d04e342629a3f51346  # v5.0.1\n"
            "  extra:\n    runs-on: ubuntu-latest\n    permissions:\n      id-token: write\n",
            BUILD_WRITE,
        ),
        (
            "actions/deploy-pages@368f82528645a54fb793d4d04e342629a3f51346  # v5.0.1\n",
            "actions/deploy-pages@368f82528645a54fb793d4d04e342629a3f51346  # v5.0.1\n"
            "  extra: {runs-on: ubuntu-latest, permissions: {pages: write}, steps: [{run: echo hi}]}\n",
            BUILD_WRITE,
        ),
        ("  workflow_dispatch:\n", "  pull_request_target:\n  workflow_dispatch:\n", TARGET),
        (
            "permissions:\n  contents: read\njobs:",
            "permissions:\n  contents: write\njobs:",
            WORKFLOW_PERMS,
        ),
        (
            "permissions:\n  contents: read\njobs:",
            "permissions:\n  contents: read\n  pages: write\njobs:",
            WORKFLOW_PERMS,
        ),
        (
            "  build:\n    runs-on: ubuntu-latest\n",
            "  build:\n    runs-on: ubuntu-latest\n    permissions:\n      pages: write\n",
            BUILD_WRITE,
        ),
        (
            "  build:\n    runs-on: ubuntu-latest\n",
            "  build:\n    runs-on: ubuntu-latest\n    permissions: {pages: write}\n",
            BUILD_WRITE,
        ),
        (
            "  build:\n    runs-on: ubuntu-latest\n",
            "  build:\n    runs-on: ubuntu-latest\n    permissions: write-all\n",
            BUILD_WRITE,
        ),
        (
            "  build:\n    runs-on: ubuntu-latest\n",
            '  build:\n    runs-on: ubuntu-latest\n    "permissions": write-all\n',
            BUILD_WRITE,
        ),
        (
            "  build:\n    runs-on: ubuntu-latest\n",
            "  build:\n    runs-on: ubuntu-latest\n    permissions : write-all\n",
            BUILD_WRITE,
        ),
        (
            "  workflow_dispatch:\n",
            '  "pull_request_target":\n  workflow_dispatch:\n',
            TARGET,
        ),
        (
            "  workflow_dispatch:\n",
            "  'pull_request_target' :\n  workflow_dispatch:\n",
            TARGET,
        ),
        (
            "          persist-credentials: false\n",
            "          unused-input: |\n            persist-credentials: false\n",
            PERSIST,
        ),
        (
            "github.ref == 'refs/heads/main' ||",
            "(github.ref == 'refs/heads/main' || github.ref == 'refs/heads/develop') ||",
            DEPLOY_COND,
        ),
        ("${{ steps.deployment.outputs.page_url }}", "${{ secrets.X }}", SECRETS),
        ("        with:\n          persist-credentials: false\n", "", PERSIST),
        (
            "          persist-credentials: false\n",
            "          # persist-credentials: false\n          fetch-depth: 1\n",
            PERSIST,
        ),
    ],
)
def test_req304_workflow_stand_ins(old: str, new: str, problem: str) -> None:
    text = workflow_text()
    assert text.count(old) == 1
    assert workflow_problems(text.replace(old, new)) == [problem]


def test_req303_same_command() -> None:
    for rel in (".github/workflows/docs.yml", ".readthedocs.yaml", "docs/development.md"):
        assert BUILD_CMD in (ROOT / rel).read_text(encoding="utf-8"), rel
    rtd = (ROOT / ".readthedocs.yaml").read_text(encoding="utf-8")
    assert not re.search(r"^\s*sphinx:", rtd, re.M)
    assert "commands:" in rtd


ACTIVE_HTML = re.compile(r"<\s*(?:script|iframe|object|embed)\b|javascript:", re.I)
TAG = r"<[a-z/][^\s/>]*(?P<attrs>(?:\"[^\"]*\"|'[^']*'|[^>\"'])*)>?"
HTML_TAG = re.compile(TAG, re.I)
QUOTED = re.compile(r"\"[^\"]*\"|'[^']*'")
EVENT_ATTR = re.compile(r"(?:^|[\s\"'/])on[a-z]+\s*=", re.I)
DIRECTIVE = re.compile(r"^\s*\{([^}\s]+)\}")
RAW_DIRECTIVES = {"raw", "eval-rst"}
LITERAL_DIRECTIVES = {"code-block", "code", "sourcecode", "literalinclude", "math", "mermaid"}
JAVASCRIPT_URL = re.compile(r"^\s*javascript:", re.I)


def myst_parser() -> Any:
    """MyST's Markdown parser with this site's settings, as Sphinx builds it.

    Skips the calling test without the docs extra (user decision of 2026-10-28 on
    beads-orch-16b7.19: the parser decides what is code, not a hand-written scanner).
    """
    pytest.importorskip("myst_parser", reason="needs the docs extra")
    from markdown_it.renderer import RendererHTML
    from myst_parser.config.main import MdParserConfig
    from myst_parser.parsers.mdit import create_md_parser

    conf = load_conf()
    config = MdParserConfig(
        enable_extensions=set(conf.get("myst_enable_extensions", [])),
        heading_anchors=conf.get("myst_heading_anchors", 0),
    )
    return create_md_parser(config, RendererHTML)


def active_in_html(html: str) -> list[int]:
    """Offsets of active HTML in raw HTML: a dangerous tag, javascript: or an on...= attribute."""
    hits = [m.start() for m in ACTIVE_HTML.finditer(html)]
    hits += [
        m.start()
        for m in HTML_TAG.finditer(html)
        if EVENT_ATTR.search(QUOTED.sub('""', m["attrs"]))
    ]
    return hits


def active_lines(md: Any, text: str) -> list[int]:
    """1-based lines of active HTML or raw directives in the tokens MyST makes of text.

    Code spans, plain fences and code-like directives are never scanned; the bodies of
    other directives such as {note} are Markdown again and are parsed in turn.
    """
    found = []
    for token in md.parse(text):
        first = token.map[0] + 1 if token.map else 1
        if token.type == "html_block":
            found += [
                first + token.content.count("\n", 0, at) for at in active_in_html(token.content)
            ]
        elif token.type in ("fence", "colon_fence"):
            directive = DIRECTIVE.match(token.info)
            name = directive[1].lower() if directive else ""
            if name in RAW_DIRECTIVES:
                found.append(first)
            elif directive and name not in LITERAL_DIRECTIVES:
                found += [first + line for line in active_lines(md, token.content)]
        elif token.type == "inline":
            line = first
            for child in token.children or []:
                if child.type in ("softbreak", "hardbreak"):
                    line += 1
                elif child.type == "html_inline":
                    found += [
                        line + child.content.count("\n", 0, at)
                        for at in active_in_html(child.content)
                    ]
                elif child.type == "text" and "javascript:" in child.content.lower():
                    found.append(line)  # markdown-it refuses javascript: links, but fail closed
                elif child.type in ("link_open", "image"):
                    url = str(child.attrs.get("href") or child.attrs.get("src") or "")
                    if JAVASCRIPT_URL.match(url):
                        found.append(line)
    return found


def active_html(text: str) -> list[tuple[int, str]]:
    """Line numbers and lines of active HTML or raw directives outside code."""
    lines = text.splitlines()
    return sorted({(n, lines[n - 1].strip()) for n in active_lines(myst_parser(), text)})


def site_pages(conf: dict[str, Any]) -> list[str]:
    """included_files plus the root page, which the navigation helper leaves out."""
    return sorted({*included_files(conf), conf["root_doc"] + ".md"})


def test_req303_no_active_html() -> None:
    findings = {
        rel: hits
        for rel in site_pages(load_conf())
        if (hits := active_html((ROOT / rel).read_text(encoding="utf-8")))
    }
    assert findings == {}


@pytest.mark.parametrize(
    "text",
    [
        "<script>alert(1)</script>",
        "<IFRAME src=x>",
        "<object data=x>",
        "<embed src=x>",
        "<img onerror=x>",
        "[a](javascript:alert(1))",
        "```{raw} html\n<b>x</b>\n```",
        "```{eval-rst}\n.. raw:: html\n```",
        ":::{raw} html\nx\n:::",
        "```{note}\n<script>alert(1)</script>\n```",
        ":::{warning}\n[a](javascript:x)\n:::",
        "<img\n  src=x\n  onerror=alert(1)>",
        "| a |\n| `odd | <script> |",
        '<img title=">" onerror=alert(1)>',
        "<img title='<' onerror=alert(1)>",
        '<img\n  title=">"\n  onerror=alert(1)>',
        "`<script>alert(1)</script>`".replace("`", "\\`"),
        '<img title="`" onerror=alert(1) data-x="`">',
    ],
)
def test_req303_active_html_found(text: str) -> None:
    found = active_html("intro\n" + text)
    assert found
    assert found[0][0] >= 2
    assert found[0][0] == 2 or text.startswith(("```{note}", ":::{warning}", "| a"))
    if text.startswith("<img\n  title="):
        assert found[0][0] == 2


@pytest.mark.parametrize(
    "text",
    [
        "```example`text\n\n<img onerror=x>\n",
        "`example\n# Heading\n<img onerror=x>\n`",
        "`example\n- item\n<img onerror=x>\n`",
        "`example\n> quote\n<img onerror=x>\n`",
        "    ```\n\n<img onerror=x>\n",
        "`example\n===\n<img onerror=x>\n`",
        "`example\n---\n<img onerror=x>\n`",
    ],
)
def test_req303_active_html_reported_at_line_3(text: str) -> None:
    assert [number for number, _ in active_html(text)] == [3]


@pytest.mark.parametrize(
    "text",
    [
        "```\n<script>x</script>\n<img onerror=x>\n```",
        "````text\n```{raw} html\n```\n````",
        "~~~\n[a](javascript:x)\n~~~",
        "Use `<script>` and ``<iframe src=x>`` or `javascript:` here.",
        "Plain <b>bold</b> and a `{raw}` directive.",
        "An example `first\n[a](javascript:alert(1)) last` here.",
        "An example ``foo`<script>` bar.",
        "```{code-block} html\n<script>x</script>\n```",
        "Wrapped: `<iframe>` `<object>` `<embed>` `<img onerror=x>` `[a](javascript:x)`\n"
        "`{eval-rst}` `<script>`",
        "````md\n```{raw} html\n```\n<script>\n````",
        "> ```html\n> <script>alert(1)</script>\n> ```",
        "<img title=\"onerror=x\" alt='a > b'>",
        "```{raw} html```",
        "Para `first\nsecond\nthird` end.",
        '`<a title="`">` and <b title="x">',
    ],
)
def test_req303_active_html_ignores_code(text: str) -> None:
    assert active_html(text) == []


def test_req303_scanning_resumes_after_blockquote_fence() -> None:
    text = "> ```html\n> <script>alert(1)</script>\n> ```\n\n<img onerror=x>\n"
    assert [number for number, _ in active_html(text)] == [5]


def test_req302_build_outputs_ignored() -> None:
    lines = {
        line.strip() for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    }
    assert {"docs/_build/", "docs/reference/generated/"} <= lines


ROLE_URL = re.compile(
    r"https://github\.com/tommylehmann/beads-orch/(?:tree|blob)/[^/\s)<>]+/([^)\s#?<>]+)"
)


def network_site_links(text: str, pages: set[str]) -> list[str]:
    """Repo paths in github.com tree/blob URLs that are pages of the site.

    Bare, angle-bracket and reference-definition destinations all match; the
    brackets, query and fragment are not part of the path.
    """
    bad = []
    for target in ROLE_URL.findall(text):
        target = target.rstrip("/")
        if target in pages or f"{target}/index.md" in pages or f"{target}/README.md" in pages:
            bad.append(target)
    return bad


def test_role_notes_local_links() -> None:
    pages = set(site_pages(load_conf()))
    bad = [
        f"{note.name}: {target}"
        for note in sorted((ROOT / "docs" / "agents").glob("*.md"))
        for target in network_site_links(note.read_text(encoding="utf-8"), pages)
    ]
    assert bad == []


STAND_IN_PAGES = {"docs/agents/implementer.md", "docs/guide/index.md"}
GH = "https://github.com/tommylehmann/beads-orch"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"[r]({GH}/blob/develop/docs/agents/implementer.md)", ["docs/agents/implementer.md"]),
        (f"[r](<{GH}/blob/develop/docs/agents/implementer.md>)", ["docs/agents/implementer.md"]),
        (f"[r]: <{GH}/blob/develop/docs/agents/implementer.md>", ["docs/agents/implementer.md"]),
        (f"[r]({GH}/blob/develop/docs/agents/implementer.md#top)", ["docs/agents/implementer.md"]),
        (
            f"[r]({GH}/blob/develop/docs/agents/implementer.md?plain=1)",
            ["docs/agents/implementer.md"],
        ),
        (f"[g](<{GH}/tree/develop/docs/guide/>)", ["docs/guide"]),
        (f"[g]({GH}/tree/develop/docs/guide)", ["docs/guide"]),
        (f"[c](<{GH}/blob/develop/src/beads_orch/cli.py>)", []),
        (f"[c]({GH}/tree/develop/docs/other)", []),
        ("[l](implementer.md)", []),
    ],
)
def test_role_notes_network_links_found(text: str, expected: list[str]) -> None:
    assert network_site_links(text, STAND_IN_PAGES) == expected


def test_req303_root_page_is_scanned(tmp_path: Path) -> None:
    conf = load_conf()
    root = conf["root_doc"] + ".md"
    assert root in site_pages(conf)
    assert root not in included_files(conf)
