"""Offline regression tests for the fake-bd CI integrity workflow.

Asserts that .github/workflows/fake-bd-integrity.yml exists and contains every
required element specified by ADR-0005 and REQ-3 (threat-model test case c).

No subprocess, no Go toolchain, no network — pure file reads.
"""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "fake-bd-integrity.yml"


def test_workflow_file_exists() -> None:
    """The fake-bd integrity workflow file must be committed to the repo."""
    assert WORKFLOW.is_file(), f"Missing workflow file: {WORKFLOW}"


def test_workflow_rebuilds_and_compares() -> None:
    """Workflow must reference the rebuild command and the byte-compare step."""
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "tests/fakes/bd-go/build.py" in text, (
        "Workflow must invoke tests/fakes/bd-go/build.py to rebuild binaries"
    )
    assert "git diff --exit-code" in text, (
        "Workflow must run 'git diff --exit-code' to detect binary drift"
    )
    assert "tests/fakes/bin" in text, "Workflow must scope the diff to tests/fakes/bin/"
    assert "go-version-file: tests/fakes/bd-go/go.mod" in text, (
        "Workflow must pin the Go toolchain via go-version-file: tests/fakes/bd-go/go.mod"
    )


def test_actions_are_sha_pinned() -> None:
    """actions/checkout and actions/setup-go must be pinned to a 40-hex-char commit SHA."""
    text = WORKFLOW.read_text(encoding="utf-8")

    assert re.search(r"actions/checkout@[0-9a-f]{40}", text), (
        "actions/checkout must be pinned to a full 40-character commit SHA"
    )
    assert re.search(r"actions/setup-go@[0-9a-f]{40}", text), (
        "actions/setup-go must be pinned to a full 40-character commit SHA"
    )

    # Reject tag-style pins such as @v3, @v4, @v7.0.0, etc.
    assert not re.search(r"actions/checkout@v\d", text), (
        "actions/checkout must not use a version-tag pin (e.g. @v4) — use a SHA pin"
    )
    assert not re.search(r"actions/setup-go@v\d", text), (
        "actions/setup-go must not use a version-tag pin (e.g. @v5) — use a SHA pin"
    )


def test_triggers_cover_develop_and_main() -> None:
    """Workflow must trigger on pull_request and push targeting both develop and main."""
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "pull_request" in text, "Workflow must trigger on pull_request events"
    assert "push" in text, "Workflow must trigger on push events"
    assert "develop" in text, "Workflow triggers must include the 'develop' branch"
    assert "main" in text, "Workflow triggers must include the 'main' branch"
