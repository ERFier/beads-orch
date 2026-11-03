"""Shared process restrictions for agent CLI invocations."""

from __future__ import annotations

from pathlib import Path


def agent_env(data_dir: Path) -> dict[str, object]:
    """Return the ``sh`` options that keep agent CLIs out of orch's environment."""
    return {"scrub": data_dir / "bin", "unset": ("BEADS_ACTOR",)}
