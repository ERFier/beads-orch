"""Spec Kit format: a feature folder with spec.md, plan.md, contracts/, tasks.md (T001 …)."""

from __future__ import annotations

import re
from pathlib import Path
from string import Template

from ..platform.config import C
from ..ports.spec_format import SpecRef

MARKER = "spec.md"
TASK = re.compile(r"^\s*-\s*\[[ xX]\]\s*(?P<id>T\d{3,})\b\s*(?P<text>.*)$", re.MULTILINE)
KNOWN = [
    "spec.md",
    "plan.md",
    "research.md",
    "data-model.md",
    "quickstart.md",
    "contracts",
    "checklists",
    "tasks.md",
]

TEMPLATE_HEADINGS = frozenset({"feature specification"})


def title(marker_text: str) -> str:
    for line in marker_text.splitlines():
        if line.startswith("# "):
            return re.sub(r"^#\s*(Feature Specification:\s*)?", "", line).strip()
    return ""


def tasks(folder: Path) -> dict[str, str]:
    """Task ID → text; the checkbox state is ignored, so ticking a box is not a change."""
    f = folder / "tasks.md"
    if not f.exists():
        return {}
    return {
        m.group("id"): m.group("text").strip() for m in TASK.finditer(f.read_text(encoding="utf-8"))
    }


def prompt_section(ref: SpecRef, folder: Path) -> str:
    present = [n + ("/" if (folder / n).is_dir() else "") for n in KNOWN if (folder / n).exists()]
    return Template(C.prompt_text("spec-kit-input.md")).safe_substitute(
        SPEC=str(folder),
        SPEC_REF=ref.key,
        SPEC_FILES=", ".join(present) or "(none)",
        SPEC_TASKS=", ".join(tasks(folder)) or "(no tasks.md)",
        SCHEMAS_DIR=C.repos[ref.repo].get("schemas_dir") or "(none)",
    )


def constitution(db: str) -> str:
    r = C.repos[db]
    schemas = r.get("schemas_dir")
    # Without schemas_dir the sentence names no schema folder at all.
    formats = (
        f"Interchange formats live in {schemas} with examples"
        if schemas
        else "Interchange formats come with examples"
    )
    return Template(C.prompt_text("constitution.md")).safe_substitute(
        REPO=db,
        ADR_DIR=r.get("adr_dir") or "docs/adr",
        SECURITY_DIR=r.get("security_dir") or "docs/security",
        SCHEMAS_DIR=schemas or "(none)",
        FORMATS_SENTENCE=formats,
        GATE=r.get("test_command") or "(the repo's gate)",
        SYSTEM_REPO=C.system,
    )
