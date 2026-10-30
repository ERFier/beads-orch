"""Sphinx configuration of the documentation site (ADR-0058)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "docs" / "_ext"))
sys.path.insert(0, str(ROOT / "src"))

project = "beads-orch"

root_doc = "docs/index"
include_patterns = [
    "README.md",
    "CONTRIBUTING.md",
    "CHANGELOG.md",
    "AGENTS.md",
    "docs/*.md",
    "docs/**/*.md",
    "openspec/specs/*/spec.md",
]
exclude_patterns = ["docs/_build/**", "openspec/changes/**", "docs/decisions.md"]

extensions = ["myst_parser", "sphinxcontrib.mermaid", "orch_reference"]
myst_enable_extensions = ["colon_fence", "deflist"]
myst_heading_anchors = 4
myst_fence_as_directive = ["mermaid"]
suppress_warnings = ["myst.header"]

html_theme = "furo"
