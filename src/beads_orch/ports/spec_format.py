"""The SpecFormat port: a planning-input format (OpenSpec, Spec Kit)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class SpecTask:
    """One task of a spec folder: its id within the folder, title and done mark."""

    task_id: str
    title: str
    done: bool


class SpecFormat(Protocol):
    """Read one spec folder format."""

    name: str

    def detect(self, folder: Path) -> bool:
        """Return whether `folder` is in this format."""
        ...

    def tasks(self, folder: Path) -> Sequence[SpecTask]:
        """Return the folder's tasks in order."""
        ...

    def planner_input(self, folder: Path) -> str:
        """Return the planner's input section for the folder."""
        ...
