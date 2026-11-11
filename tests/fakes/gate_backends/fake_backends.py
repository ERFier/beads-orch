"""Offline gate plugins for controller tests; no backend starts a process."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from beads_orch.adapters.gatebackends import LocalBackend, RemoteBackend, Request
from beads_orch.platform.hooks import gate_backend

CALLS: list[tuple] = []
QUEUE: dict[str, Request] = {}


def reset() -> None:
    """Discard recorded calls and submitted requests between tests."""
    CALLS.clear()
    QUEUE.clear()


def _record(method: str, request: Request | None = None) -> None:
    fields = ("stage", "selector", "changed", "rerun_tests", "report_dir")
    CALLS.append((method, *(getattr(request, field, None) for field in fields)))


class _Options:
    def available(self) -> str | None:
        _record("available")
        return self.options.get("unavailable")

    def fingerprint(self, request: Request) -> str:
        _record("fingerprint", request)
        if self.options.get("fingerprint_error"):
            raise RuntimeError("fake fingerprint error")
        return self.options.get("fp", "")


@gate_backend("fake-local")
class FakeLocal(_Options, LocalBackend):
    def argv(self, request: Request) -> list[str]:
        _record("argv", request)
        if self.options.get("bad_argv"):
            return "make test"  # type: ignore[return-value]  # Deliberately invalid plugin output.
        script = Path(__file__).with_name("fake_gate.py").resolve()
        return [sys.executable, str(script), json.dumps(dict(self.options))]

    def parse(self, request: Request, rc: int | None, output: str) -> dict:
        _record("parse", request)
        if self.options.get("parse_error"):
            raise RuntimeError("fake parse error")
        for line in reversed(output.splitlines()):
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                return value
        raise RuntimeError("fake gate output has no JSON object")


@gate_backend("fake-remote")
class FakeRemote(_Options, RemoteBackend):
    def submit(self, request: Request) -> str:
        _record("submit", request)
        if self.options.get("submit_error"):
            raise RuntimeError("fake submit error")
        handle = f"fake-{len(QUEUE) + 1}"
        QUEUE[handle] = request
        return handle

    def poll(self, handle: str) -> dict | None:
        _record("poll", QUEUE[handle])
        if self.options.get("queued"):
            return None
        return {
            "status": self.options.get("outcome", "pass"),
            "steps": self.options.get("steps", []),
        }
