"""In-process Tracker fake, checked against BeadsTracker by the contract suite."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Mapping, Sequence
from copy import deepcopy

from beads_orch.ports.tracker import Issue


class MemoryTracker:
    """One isolated issue database, with no filesystem or process access."""

    def __init__(self, prefix: str = "t"):
        self.prefix = prefix
        self.count = 0
        self.children: dict[str, int] = {}
        self.issues: dict[str, dict] = {}
        self.memory: dict[str, str] = {}
        self.actor = "memory"
        self.claims: set[str] = set()

    def get(self, issue_id: str, *, check: bool = True) -> Issue | None:
        row = self.issues.get(issue_id)
        return deepcopy(row) if row is not None else None

    def get_many(self, ids: Sequence[str], *, check: bool = True) -> Sequence[Issue]:
        return [row for issue_id in ids if (row := self.get(issue_id)) is not None]

    def ready(self) -> Sequence[Issue]:
        return sorted(
            [row for row in self.open()
             if row["status"] == "open" and row["issue_type"] != "epic"
             and all(dep["dependency_type"] != "blocks"
                     or self.issues[dep["id"]]["status"] == "closed"
                     for dep in row["dependencies"])],
            key=lambda row: row["priority"],
        )

    def open(self) -> Sequence[Issue]:
        return [row for row in self.all() if row["status"] != "closed"]

    def all(self, label: str | None = None, limit: int = 0, *, include_closed: bool = True, check: bool = True) -> Sequence[Issue]:
        rows = [deepcopy(row) for row in self.issues.values()
                if (include_closed or row["status"] != "closed")
                and (label is None or label in row["labels"])]
        return rows[:limit] if limit else rows

    def memories(self, *, check: bool = False) -> Mapping[str, str]:
        return dict(self.memory)

    def create(self, title: str, description: str, *, type: str = 'task', parent: str | None = None, labels: Sequence[str] = (), priority: int = 2, metadata: Mapping[str, object] | None = None) -> str:
        if parent:
            self.children[parent] = self.children.get(parent, 0) + 1
            issue_id = f"{parent}.{self.children[parent]}"
        else:
            self.count += 1
            issue_id = f"{self.prefix}-{self.count}"
        self.issues[issue_id] = {
            "id": issue_id, "title": title, "description": description, "issue_type": type,
            "status": "open", "assignee": "", "labels": list(labels), "priority": priority,
            "metadata": dict(metadata or {}), "notes": "", "comments": [], "dependencies": [],
        }
        return issue_id

    def claim(self, issue_id: str) -> str | None:
        row = self.issues[issue_id]
        holder = row["assignee"]
        if row["status"] == "in_progress" and holder and holder != self.actor:
            return holder
        row["assignee"] = self.actor
        row["status"] = "in_progress"
        self.claims.add(issue_id)
        return None

    def set_status(self, issue_id: str, status: str) -> None:
        self.issues[issue_id]["status"] = status
        if status != "in_progress" and issue_id in self.claims:
            self.issues[issue_id]["assignee"] = ""
            self.claims.discard(issue_id)

    def reopen(self, issue_id: str) -> None:
        self.issues[issue_id]["status"] = "open"

    def set_assignee(self, issue_id: str, who: str) -> None:
        self.issues[issue_id]["assignee"] = who

    def add_label(self, issue_id: str, label: str) -> None:
        labels = self.issues[issue_id]["labels"]
        if label not in labels:
            labels.append(label)

    def remove_label(self, issue_id: str, label: str, *, check: bool = False) -> None:
        if issue_id not in self.issues:
            if check:
                raise subprocess.CalledProcessError(1, ["bd", "label", "remove", issue_id, label])
            return
        labels = self.issues[issue_id]["labels"]
        if label in labels:
            labels.remove(label)

    def set_metadata(self, issue_id: str, key: str, value: str) -> None:
        try:
            parsed = json.loads(value)
        except ValueError:
            parsed = value
        self.issues[issue_id]["metadata"][key] = value if isinstance(parsed, str) else parsed

    def unset_metadata(self, issue_id: str, key: str) -> None:
        self.issues[issue_id]["metadata"].pop(key, None)

    def comment(self, issue_id: str, text: str) -> None:
        self.issues[issue_id]["comments"].append({"text": text})

    def append_notes(self, issue_id: str, text: str) -> None:
        if text:
            row = self.issues[issue_id]
            row["notes"] = row["notes"] + "\n" + text if row["notes"] else text

    def set_title(self, issue_id: str, title: str, note: str = '') -> None:
        self.issues[issue_id]["title"] = title
        self.append_notes(issue_id, note)

    def set_priority(self, issue_id: str, priority: int) -> None:
        if type(priority) is not int or not 0 <= priority <= 4:
            raise ValueError(f"priority must be 0-4: {priority!r}")
        self.issues[issue_id]["priority"] = priority

    def set_parent(self, issue_id: str, parent: str) -> None:
        for value in (issue_id, parent):
            if not isinstance(value, str) or not value or value.startswith("-") or not re.fullmatch(r"[\w.-]+", value):
                raise ValueError(f"not a ticket id: {value!r}")
        self.issues[issue_id]["parent"] = parent

    def add_dependency(self, blocked: str, blocker: str, type: str | None = None) -> bool:
        self.issues[blocked]["dependencies"].append(
            {"id": blocker, "dependency_type": type or "blocks"}
        )
        return True

    def close(self, issue_id: str, reason: str) -> None:
        self.issues[issue_id]["status"] = "closed"
        self.issues[issue_id]["close_reason"] = reason
        self.claims.discard(issue_id)
