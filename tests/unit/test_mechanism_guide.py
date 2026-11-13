"""The mechanism guide check: pages, features, commands, catalog keys and role prompts (REQ-494..496)."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import pytest

from beads_orch.app.cli import common as cli
from beads_orch.app.cli import parser as cli_parser
from beads_orch.platform import confkeys, hooks

ROOT = Path(__file__).resolve().parents[2]
PAGE_DIR = ROOT / "docs" / "guide" / "how"
PROMPT_DIR = ROOT / "src" / "beads_orch" / "prompts"
MAX_BYTES = 4096
HEADINGS = (
    "What it does",
    "When it acts",
    "What you see",
    "What you can decide",
    "Details",
)
LINK_RE = re.compile(r"\]\([^)]*(?:/adr/\d{4}[^)]*\.md|specs/[^)]+/spec\.md)[^)]*\)")

# name -> reason; the reason names the page or document that covers it (design Decision 6).
EXEMPT: dict[str, str] = {
    "init": "setup command, covered by docs/guide/getting-started.md and the README",
    "completion": "setup command, covered by docs/guide/getting-started.md and the README",
    "spec-constitution": "agent context command, covered by docs/specs.md",
    "spec-context": "agent context command, covered by docs/specs.md",
    "constitution.md": "agent context prompt, covered by docs/specs.md",
    "workspace.root": "basic layout key, covered by docs/guide/getting-started.md",
    "workspace.system_repo": "basic layout key, covered by docs/guide/getting-started.md",
    "workspace.worktree_root": "basic layout key, covered by docs/guide/getting-started.md",
    "workspace.snapshot_root": "basic layout key, covered by docs/guide/getting-started.md",
    "workspace.temp_root": "basic layout key, covered by docs/guide/getting-started.md",
    "workspace.data_dir": "basic layout key, covered by docs/guide/getting-started.md",
    "host.name": "basic layout key, covered by docs/guide/getting-started.md",
    "repos.*.path": "basic layout key, covered by docs/guide/getting-started.md",
    "repos.*.base_branch": "basic layout key, covered by docs/guide/getting-started.md",
    "repos.*.path_registry": "documented in docs/reference/configuration.md (ADR-0173); feature path-debt registered by the detector ticket",
    "repos.*.path_debt_target": "documented in docs/reference/configuration.md (ADR-0173); feature path-debt registered by the detector ticket",
}


def _page_features(text: str) -> list[str] | None:
    """The features of the `Features:` line, which must be the line right after the title."""
    lines = text.splitlines()
    if len(lines) < 2 or not lines[0].startswith("# ") or not lines[0][2:].strip():
        return None
    if not lines[1].startswith("Features:"):
        return None
    return re.findall(r"`([^`]+)`", lines[1])


def _page_problems(name: str, text: str) -> list[str]:
    out: list[str] = []
    size = len(text.encode())
    if size > MAX_BYTES:
        out.append(f"page {name}: {size} bytes, over the limit of {MAX_BYTES}")
    lines = text.splitlines()
    if not lines or not lines[0].startswith("# ") or not lines[0][2:].strip():
        out.append(f"page {name}: missing '# <Title>' first line")
    if _page_features(text) is None:
        out.append(f"page {name}: missing 'Features:' line right after the title")
    found = [ln[3:].strip() for ln in lines if ln.startswith("## ")]
    positions = []
    for heading in HEADINGS:
        if heading not in found:
            out.append(f"page {name}: missing heading '## {heading}'")
        else:
            positions.append(found.index(heading))
    if positions != sorted(positions):
        out.append(f"page {name}: headings out of order, expected {', '.join(HEADINGS)}")
    if "## Details" in lines:
        start = lines.index("## Details") + 1
        end = next((i for i in range(start, len(lines)) if lines[i].startswith("## ")), len(lines))
        details = "\n".join(lines[start:end])
        if not LINK_RE.search(details):
            out.append(f"page {name}: no ADR or spec link under 'Details'")
    return out


def guide_problems(
    pages: dict[str, str],
    features: list[hooks.Feature],
    commands: set[str],
    catalog: set[str],
    prompts: dict[str, str],
    exempt: dict[str, str],
) -> list[str]:
    out: list[str] = []
    registered = {f.name for f in features}
    naming: dict[str, list[str]] = {}
    for name, text in sorted(pages.items()):
        out.extend(_page_problems(name, text))
        named = _page_features(text) or []
        for feat_name in dict.fromkeys(named):
            naming.setdefault(feat_name, []).append(name)
        if not named:
            out.append(f"page {name}: names no feature")
        for feat in named:
            if feat not in registered:
                out.append(f"page {name}: names unregistered feature {feat}")
    for feat_name, named_by in sorted(naming.items()):
        if feat_name in registered and len(named_by) > 1:
            out.append(f"feature {feat_name}: named by more than one page: {', '.join(named_by)}")
    for f in features:
        prefix = "docs/guide/how/"
        page = re.split(r"[#,\s]", f.docs[len(prefix) :])[0] if f.docs.startswith(prefix) else ""
        if not page.endswith(".md") or page not in pages:
            out.append(f"feature {f.name}: docs {f.docs!r} is not an existing {prefix}<page>.md")
        elif f.name not in (_page_features(pages[page]) or []):
            out.append(f"feature {f.name}: page {page} does not name it")
        for tune in f.tunes:
            if not any(hooks._path_covers(tune, p) for p in catalog):
                out.append(f"feature {f.name}: tuned key {tune} is not in the catalog")
        for cmd in f.commands:
            if cmd not in commands:
                out.append(f"feature {f.name}: command {cmd} is not a public command")
        for prompt in f.prompts:
            if prompt not in prompts:
                out.append(f"feature {f.name}: prompt {prompt} is not a bundled prompt")
    mapped_cmds = {c for f in features for c in f.commands}
    mapped_prompts = {p for f in features for p in f.prompts}
    for cmd in sorted(commands - mapped_cmds - set(exempt)):
        out.append(f"command {cmd} belongs to no feature")
    for key in sorted(catalog):
        if key not in exempt and not hooks.features_of_key(key, features):
            out.append(f"key {key} belongs to no feature")
    for prompt, text in sorted(prompts.items()):
        first = text.splitlines()[0] if text else ""
        if first.strip() and prompt not in mapped_prompts and prompt not in exempt:
            out.append(f"prompt {prompt} belongs to no feature")
    for name, reason in sorted(exempt.items()):
        if name in commands:
            covered = name in mapped_cmds
        elif name in catalog:
            covered = bool(hooks.features_of_key(name, features))
        elif name in prompts:
            covered = name in mapped_prompts
        else:
            out.append(f"exemption {name} no longer exists")
            continue
        if covered:
            out.append(f"exemption {name} belongs to a feature")
        if not reason.strip():
            out.append(f"exemption {name} has no reason")
    return out


GOOD = """# Title
Features: `{feats}`

## What it does

x

## When it acts

x

## What you see

x

## What you can decide

x

## Details

[ADR-0001](../../adr/0001-x.md)
"""


def page(*feats: str) -> str:
    return GOOD.format(feats="`, `".join(feats))


def feat(name: str, docs: str = "", **kw) -> hooks.Feature:
    return hooks.Feature(
        name=name,
        since="1.0",
        keys=(),
        docs=docs or f"docs/guide/how/{name}.md",
        summary="s",
        default_on=True,
        **kw,
    )


def check(pages=None, features=None, commands=None, catalog=None, prompts=None, exempt=None):
    return guide_problems(
        pages or {},
        features or [],
        commands or set(),
        catalog or set(),
        prompts or {},
        exempt or {},
    )


def test_page_shape_ok():
    assert check({"a.md": page("a")}, [feat("a")]) == []


def test_req494_page_too_long():
    text = page("a") + "x" * (4097 - len(page("a").encode()))
    assert len(text.encode()) == 4097
    out = check({"a.md": text}, [feat("a")])
    assert len(out) == 1 and "a.md" in out[0] and "4097" in out[0]


def test_req494_missing_heading():
    missing = page("a").replace("## What you see\n\nx\n\n", "")
    out = check({"a.md": missing}, [feat("a")])
    assert any("a.md" in m and "What you see" in m for m in out)
    swapped = (
        page("a").replace("## What it does", "## @").replace("## When it acts", "## What it does")
    )
    swapped = swapped.replace("## @", "## When it acts")
    out = check({"a.md": swapped}, [feat("a")])
    assert any("a.md" in m and "out of order" in m for m in out)
    no_link = page("a").replace("[ADR-0001](../../adr/0001-x.md)", "nothing")
    assert any("Details" in m for m in check({"a.md": no_link}, [feat("a")]))


@pytest.mark.parametrize(
    "link",
    [
        "[ADR-0001](../../adr/0001-x.md)",
        "[Spec](../../../openspec/specs/mechanism-guide/spec.md)",
    ],
)
def test_req494_details_link_under_later_heading(link):
    text = page("a").replace("[ADR-0001](../../adr/0001-x.md)", "nothing")
    out = check({"a.md": text + f"\n## Appendix\n\n{link}\n"}, [feat("a")])
    assert out == ["page a.md: no ADR or spec link under 'Details'"]
    under_details = text.replace("nothing", link) + "\n## Appendix\n\nnothing\n"
    assert check({"a.md": under_details}, [feat("a")]) == []


def test_req495_feature_without_page():
    out = check({}, [feat("flaky-tests")])
    assert len(out) == 1 and "flaky-tests" in out[0]


def test_req495_orphan_page():
    out = check({"old.md": page("retired-thing")})
    assert any("old.md" in m and "retired-thing" in m for m in out)


def test_req495_page_not_naming_feature():
    out = check(
        {"dispatch-order.md": page("dispatch-order")},
        [feat("expedite", docs="docs/guide/how/dispatch-order.md")],
    )
    assert any("expedite" in m and "dispatch-order.md" in m for m in out)


def test_req494_malformed_preamble():
    text = page("a")
    late = text.replace("Features: `a`\n\n", "").replace(
        "x\n\n## When", "x\n\nFeatures: `a`\n\n## When", 1
    )
    out = check({"a.md": late}, [feat("a")])
    assert any("a.md" in m and "Features:" in m for m in out)
    after_heading = text.replace("Features: `a`\n\n", "## What it does\n\nFeatures: `a`\n\n", 1)
    assert any("Features:" in m for m in check({"a.md": after_heading}, [feat("a")]))
    blank_title = text.replace("# Title", "# ", 1)
    assert any("Title" in m for m in check({"a.md": blank_title}, [feat("a")]))
    gap = text.replace("# Title\n", "# Title\n\n", 1)
    assert any("Features:" in m for m in check({"a.md": gap}, [feat("a")]))


def test_req495_duplicate_page():
    out = check({"a.md": page("a"), "duplicate.md": page("a")}, [feat("a")])
    assert len(out) == 1 and "a" in out[0] and "a.md" in out[0] and "duplicate.md" in out[0]


def test_req495_shared_page():
    out = check(
        {"change-pipeline.md": page("change-pipeline", "follow-up")},
        [
            feat("change-pipeline"),
            feat("follow-up", docs="docs/guide/how/change-pipeline.md"),
        ],
    )
    assert out == []


def test_req496_new_command_without_feature():
    out = check(commands={"prune"})
    assert out == ["command prune belongs to no feature"]


def test_req496_key_covered_by_prefix():
    f = feat("p", tunes=("repos.*.pipeline",))
    page_ = {"p.md": page("p")}
    assert check(page_, [f], catalog={"repos.*.pipeline.steps"}) == []


def test_req496_unknown_tuned_key():
    f = feat("p", tunes=("repos.*.gate_retries",))
    out = check({"p.md": page("p")}, [f], catalog={"repos.*.pipeline"}, exempt={})
    out = [m for m in out if not m.startswith("key ")]
    assert len(out) == 1 and "repos.*.gate_retries" in out[0]


def test_req496_input_fragment():
    assert check(prompts={"spec-input.md": "\n body"}) == []
    assert check(prompts={"worker.md": "You are"}) == ["prompt worker.md belongs to no feature"]


def test_req496_stale_exemption():
    f = feat("setup", commands=("init",))
    out = check({"setup.md": page("setup")}, [f], commands={"init"}, exempt={"init": "r"})
    assert out == ["exemption init belongs to a feature"]
    out = check(commands={"init"}, exempt={"init": " "})
    assert out == ["exemption init has no reason"]
    assert check(exempt={"gone": "r"}) == ["exemption gone no longer exists"]


def _public_commands() -> set[str]:
    parser = cli_parser.build_parser()
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    return set(sub.choices) - set(cli.HIDDEN_COMMANDS)


def test_req495_real_tree():
    pages = {p.name: p.read_text(encoding="utf-8") for p in sorted(PAGE_DIR.glob("*.md"))}
    prompts = {p.name: p.read_text(encoding="utf-8") for p in sorted(PROMPT_DIR.glob("*.md"))}
    problems = guide_problems(
        pages,
        hooks.builtin_features(),
        _public_commands(),
        {k.path for k in confkeys.KEYS},
        prompts,
        EXEMPT,
    )
    assert problems == []


def test_req495_release_pipeline_is_builtin():
    names = {f.name for f in hooks.builtin_features()}
    assert {"release-pipeline", "change-pipeline", "follow-up"} <= names
