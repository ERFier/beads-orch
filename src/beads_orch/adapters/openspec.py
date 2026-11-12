"""OpenSpec format: a change folder openspec/changes/<name>/ with proposal.md, delta specs
(specs/<capability>/spec.md), design.md and tasks.md (1.1, 1.2, 2.1 …). Living specs, the
current behaviour, are in openspec/specs/<capability>/spec.md.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath
from string import Template

from ..platform.config import C, base_of
from ..ports.spec_format import SpecRef

MARKER = "proposal.md"
TASK = re.compile(r"^\s*-\s*\[[ xX]\]\s*(?P<id>\d+(?:\.\d+)+)\.?\s+(?P<text>.*)$", re.MULTILINE)
NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
TOP_KEY = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):")
MAX_CONFIG_BYTES = 51_200
GENERATED_KEYS = ("context", "rules")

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


def prompt_section(ref: SpecRef, folder: Path) -> str:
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
    schemas = r.get("schemas_dir")
    values = {
        "REPO": db,
        "ADR_DIR": r.get("adr_dir") or "docs/adr",
        "SECURITY_DIR": r.get("security_dir") or "docs/security",
        # Without schemas_dir the sentence names no schema folder at all.
        "SCHEMAS_CLAUSE": f" and the schemas in {schemas}" if schemas else "",
        "SCHEMAS_DIR": schemas or "(none)",  # for overrides in prompts_dir that still use it
        "GATE": r.get("test_command") or "(the repo's gate)",
        "BASE": base_of(db),
        "SYSTEM_REPO": C.system,
    }
    flat = {k: re.sub(r"\r\n|\r|\n", " ", str(v)) for k, v in values.items()}
    return Template(C.prompt_text("openspec-config.yaml")).safe_substitute(**flat)


def top_level_blocks(text: str) -> list[tuple[str | None, str]]:
    """Split YAML text into (key, block) pairs; a top-level key is a column-0 `key:` line.

    Lines before the first key come first with key None. The blocks concatenate to `text`.
    """
    blocks: list[tuple[str | None, list[str]]] = []
    for line in text.splitlines(keepends=True):
        m = TOP_KEY.match(line)
        if m:
            blocks.append((m.group(1), [line]))
        elif blocks:
            blocks[-1][1].append(line)
        else:
            blocks.append((None, [line]))
    return [(k, "".join(ls)) for k, ls in blocks]


def has_context(text: str) -> bool:
    return any(k == "context" for k, _ in top_level_blocks(text))


def _ensure_newline(text: str) -> str:
    return text if not text or text.endswith("\n") else text + "\n"


def merge_config(old: str | None, new: str, force: bool) -> str:
    """Merge the generated `context` and `rules` blocks of `new` into `old` (ADR-0091)."""
    if old is None:
        result = new
    else:
        old_blocks = top_level_blocks(old)
        if not force:
            for key in GENERATED_KEYS:
                if any(k == key for k, _ in old_blocks):
                    raise ValueError(
                        f"openspec/config.yaml already has a {key!r} block; use --force to replace"
                    )
        kept = [b for k, b in old_blocks if k not in GENERATED_KEYS]
        new_blocks = top_level_blocks(new)
        parts = _ensure_newline("".join(kept))
        if not any(k == "schema" for k, _ in old_blocks):
            parts_new = [b for k, b in new_blocks if k == "schema"]
            parts = "".join(parts_new) + parts
        adds = [b for k, b in new_blocks if k in GENERATED_KEYS]
        result = parts
        for b in adds:
            result = _ensure_newline(result) + _ensure_newline(b)
    size = len(result.encode("utf-8"))
    if size > MAX_CONFIG_BYTES:
        raise ValueError(
            f"openspec/config.yaml would be {size} bytes, over the limit of {MAX_CONFIG_BYTES}"
        )
    return result
