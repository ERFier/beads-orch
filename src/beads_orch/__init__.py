"""beads-orch: a two-level dispatcher that routes Beads tickets to coding agents."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("beads-orch")
except PackageNotFoundError:  # pragma: no cover - only when run from a plain checkout
    __version__ = "0.0.0+unknown"
