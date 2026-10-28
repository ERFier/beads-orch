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
    "Architecture",
    "Dependencies",
    "Ideas and decisions",
    "Reference",
    "Contributing",
]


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
        caption, is_glob, entries = "", False, []
        for line in m.group(1).splitlines():
            line = line.strip()
            if line.startswith(":caption:"):
                caption = line.removeprefix(":caption:").strip()
            elif line == ":glob:":
                is_glob = True
            elif line and not line.startswith(":"):
                entries.append(line.lstrip("/"))
        trees.append({"caption": caption, "glob": is_glob, "entries": entries})
    return trees


def uncovered(files: list[str], trees: list[dict[str, Any]]) -> list[str]:
    docnames = {t_entry for t in trees for t_entry in t["entries"] if not t["glob"]}
    globs = [e for t in trees if t["glob"] for e in t["entries"]]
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
    assert conf["exclude_patterns"] == ["docs/_build/**", "openspec/changes/**"]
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
    banned = {"sphinx", "myst_parser", "furo"}
    for path in (ROOT / "src" / "beads_orch").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                assert name.split(".")[0] not in banned, f"{path}: {name}"


def test_req306_navigation() -> None:
    conf = load_conf()
    trees = parse_toctrees((ROOT / "docs" / "index.md").read_text())
    assert [t["caption"] for t in trees] == CAPTIONS
    assert uncovered(included_files(conf), trees) == []
    assert uncovered(["docs/new.md"], trees) == ["docs/new.md"]
    workflows = next(t["entries"] for t in trees if t["caption"] == "Workflows")
    assert workflows == [
        "docs/guide/ticket-life",
        "docs/guide/questions",
        "docs/guide/approvals",
        "docs/guide/changes",
        "docs/specs",
        "docs/guide/candidates",
        "docs/guide/operations",
    ]
    getting_started = next(t["entries"] for t in trees if t["caption"] == "Getting started")
    assert getting_started == ["README", "docs/guide/getting-started"]
    assert [m for page in link_checked_pages() for m in missing_links(page)] == []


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


def test_req304_workflow() -> None:
    text = (ROOT / ".github" / "workflows" / "docs.yml").read_text(encoding="utf-8")
    assert re.search(r"^on:\n  pull_request:\n    branches: \[develop, main\]", text, re.M)
    assert re.search(r"^  push:\n    branches: \[develop, main\]", text, re.M)
    assert re.search(r"^  workflow_dispatch:", text, re.M)
    assert "pull_request_target" not in text
    assert "secrets." not in text
    uses = re.findall(r"^\s*(?:-\s*)?uses:.*$", text, re.M)
    assert len(uses) == 5
    assert len(SHA_USES.findall(text)) == len(uses)
    assert "persist-credentials: false" in text
    head, _, deploy = text.partition("\n  deploy:\n")
    assert re.search(r"^permissions:\n  contents: read\n", head, re.M)
    assert "pages: write" not in head and "id-token: write" not in head
    assert "pages: write" in deploy and "id-token: write" in deploy
    cond = re.search(r"^    if: (.*)$", deploy, re.M)
    assert cond is not None
    assert cond.group(1) == (
        "vars.DOCS_PAGES == 'true' && (github.event_name == 'push' "
        "&& github.ref == 'refs/heads/main' || github.event_name == 'workflow_dispatch')"
    )
    assert "needs: build" in deploy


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
SCAN = re.compile(rf"(?P<tag>{TAG})|(?P<esc>\\+)?(?P<run>`+)", re.I)
FENCE = re.compile(r"^\s*(`{3,}|~{3,}|:{3,})(.*)$")
DIRECTIVE = re.compile(r"^\s*\{([^}\s]+)\}", re.I)
RAW_DIRECTIVES = {"raw", "eval-rst"}
LITERAL_DIRECTIVES = {"code-block", "code", "sourcecode", "literalinclude", "math", "mermaid"}
BACKTICKS = re.compile(r"`+")
BLOCK_START = re.compile(r"^ {0,3}(?:#{1,6}(?:\s|$)|[-*+](?:\s|$)|\d{1,9}[.)](?:\s|$)|>)")


def mask(text: str, start: int, end: int) -> str:
    """text with [start, end) blanked, newlines kept so line numbers stay."""
    return text[:start] + re.sub(r"[^\n]", " ", text[start:end]) + text[end:]


def mask_code_spans(text: str) -> str:
    """Blank inline code spans: a backtick run closes at the next run of equal length.

    A span ends at a blank line or at a line that starts another block (heading,
    list item, quote), and one opened in a table row ends with that row.
    A backslash-escaped backtick opens nothing, and backticks inside an HTML tag
    (for example in an attribute value) neither open nor close a span.
    """
    pos = 0
    while m := SCAN.search(text, pos):
        pos = m.end()
        if m["tag"] or not m["run"]:
            continue
        start, size = m.start("run"), len(m["run"])
        if m["esc"] and len(m["esc"]) % 2:
            start, size = start + 1, size - 1
            if not size:
                continue
        opener_end = start + size
        closer = re.compile(rf"(?<!`)`{{{size}}}(?!`)").search(text, opener_end)
        if not closer:
            continue
        between = text[opener_end : closer.start()]
        row = text[text.rfind("\n", 0, start) + 1 :].lstrip().startswith("|")
        if "\n\n" in between or (row and "\n" in between):
            continue
        if any(BLOCK_START.match(part) for part in text[opener_end : closer.end()].split("\n")[1:]):
            continue
        text = mask(text, start, closer.end())
        pos = closer.end()
    return text


def active_html(text: str) -> list[tuple[int, str]]:
    """Line numbers and lines of active HTML or raw directives outside code.

    Literal code (plain fences, code-block like directives) and code spans are ignored;
    the bodies of other directives such as {note} are rendered Markdown and are scanned.
    """
    lines = text.splitlines()
    found = []
    kept = []
    stack: list[tuple[str, int, bool]] = []
    for number, line in enumerate(lines, 1):
        opening = FENCE.match(line)
        if opening and opening[1][0] == "`" and "`" in opening[2]:
            opening = None
        if stack:
            char, size, literal = stack[-1]
            if (
                opening
                and opening[1][0] == char
                and len(opening[1]) >= size
                and not opening[2].strip()
            ):
                stack.pop()
                kept.append("")
                continue
            if literal:
                kept.append("")
                continue
        if opening:
            directive = DIRECTIVE.match(opening[2])
            name = directive[1].lower() if directive else ""
            if name in RAW_DIRECTIVES:
                found.append((number, line.strip()))
            literal = name in RAW_DIRECTIVES | LITERAL_DIRECTIVES or (
                opening[1][0] != ":" and not directive
            )
            stack.append((opening[1][0], len(opening[1]), literal))
            kept.append("")
            continue
        kept.append(line)
    masked = mask_code_spans("\n".join(kept))
    hits = [m.start() for m in ACTIVE_HTML.finditer(masked)]
    hits += [
        m.start()
        for m in HTML_TAG.finditer(masked)
        if EVENT_ATTR.search(QUOTED.sub('""', m["attrs"]))
    ]
    for hit in hits:
        number = masked.count("\n", 0, hit) + 1
        found.append((number, lines[number - 1].strip()))
    return sorted(set(found))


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
        "<img title=\"onerror=x\" alt='a > b'>",
        "```{raw} html```",
        "Para `first\nsecond\nthird` end.",
        '`<a title="`">` and <b title="x">',
    ],
)
def test_req303_active_html_ignores_code(text: str) -> None:
    assert active_html(text) == []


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
