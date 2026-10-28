"""Sphinx extension that generates the reference pages (filled in by a later task)."""

from __future__ import annotations

from typing import Any


def setup(app: Any) -> dict[str, Any]:
    return {"parallel_read_safe": True}
