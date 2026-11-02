"""OpenSpec format: a change folder openspec/changes/<name>/ with proposal.md, delta specs
(specs/<capability>/spec.md), design.md and tasks.md (1.1, 1.2, 2.1 …). Living specs, the
current behaviour, are in openspec/specs/<capability>/spec.md.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath
from string import Template

from .config import C, base_of

MARKER = "proposal.md"
TASK = re.compile(r"^\s*-\s*\[[ xX]\]\s*(?P<id>\d+(?:\.\d+)+)\.?\s+(?P<text>.*)$", re.MULTILINE)
NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")

TEMPLATE_HEADINGS = frozenset({"proposal", "change"})


def title(marker_text: str) -> str:
    for line in marker_text.splitlines():
        if line.startswith("# "):
            return re.sub(r"^#\s*(Proposal:|Change:)?\s*", "", line).strip()
    return ""


def tasks(folder: Path) -> dict[str, str]:
    """Task number → text; the checkbox state is ignored, so ticking a box is not a change."""
    f = folder / "tasks.md"
    if not f.exists():
        return {}
    return {
        m.group("id"): m.group("text").strip() for m in TASK.finditer(f.read_text(encoding="utf-8"))
    }


def change_name(path: str) -> str:
    """The change name for the CLI. Only safe names reach a command line."""
    name = PurePosixPath(path).name
    if not NAME.match(name):
        raise ValueError(f"unexpected OpenSpec change name {name!r}")
    return name


def openspec_root(folder: Path) -> Path:
    """openspec/ for a folder openspec/changes/<name>."""
    return folder.parent.parent


def capabilities(folder: Path) -> list[str]:
    return sorted(p.parent.name for p in (folder / "specs").glob("*/spec.md"))


def prompt_section(ref, folder: Path) -> str:
    caps = capabilities(folder)
    living = [openspec_root(folder) / "specs" / c / "spec.md" for c in caps]
    rows = [
        f"- `{p}`" + ("" if p.exists() else " (new capability, no living spec yet)") for p in living
    ]
    present = [n for n in ("proposal.md", "design.md", "tasks.md") if (folder / n).exists()]
    if caps:
        present.append(f"specs/ ({', '.join(caps)})")
    return Template(C.prompt_text("openspec-input.md")).safe_substitute(
        SPEC=str(folder),
        SPEC_REF=ref.key,
        SPEC_FILES=", ".join(present) or "(none)",
        SPEC_TASKS=", ".join(tasks(folder)) or "(no tasks.md)",
        LIVING="\n".join(rows) or "- (the change has no delta specs)",
        SCHEMAS_DIR=C.repos[ref.repo].get("schemas_dir") or "(none)",
    )


def config_text(db: str) -> str:
    """The `openspec/config.yaml` text for repo `db`, filled only from orch.toml.

    Values land in the `context: |` block scalar; line breaks become spaces first, so no value
    can end the block or add a key.
    """
    r = C.repos[db]
    values = {
        "REPO": db,
        "ADR_DIR": r.get("adr_dir") or "docs/adr",
        "SECURITY_DIR": r.get("security_dir") or "docs/security",
        "SCHEMAS_DIR": r.get("schemas_dir") or "(the repo's schema folder)",
        "GATE": r.get("test_command") or "(the repo's gate)",
        "BASE": base_of(db),
        "SYSTEM_REPO": C.system,
    }
    flat = {k: re.sub(r"\r\n|\r|\n", " ", str(v)) for k, v in values.items()}
    return Template(C.prompt_text("openspec-config.yaml")).safe_substitute(**flat)
