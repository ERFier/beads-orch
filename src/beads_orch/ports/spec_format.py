"""The SpecFormat port: a planning-input format (OpenSpec, Spec Kit).

A format is a module of `adapters` (`adapters.openspec`, `adapters.speckit`); `adapters.specs`
holds them in `FORMATS` typed by this port, and mypy checks that each module conforms. The
shape is the one the formats share (ADR-0168: the P2-5 step replaced the earlier stub).
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol


class SpecRef(Protocol):
    """A spec folder of a repo, as a format reads it."""

    @property
    def repo(self) -> str: ...

    @property
    def key(self) -> str: ...


class SpecFormat(Protocol):
    """Read one spec folder format."""

    MARKER: str  # the file that marks a folder of this format
    TEMPLATE_HEADINGS: frozenset[str]  # lower-case headings of the format's unfilled template

    def title(self, marker_text: str) -> str:
        """Return the first heading of the marker file's text, or ""."""
        ...

    def tasks(self, folder: Path) -> dict[str, str]:
        """Return the folder's tasks as id -> text, in order."""
        ...

    def prompt_section(self, ref: SpecRef, folder: Path) -> str:
        """Return the planner's input section for the folder."""
        ...
