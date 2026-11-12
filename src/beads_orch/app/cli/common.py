"""Command line: `orch <command>`."""

from __future__ import annotations

import argparse
import re
import weakref
from typing import TYPE_CHECKING

from ...adapters import containers, openspec, skills, speckit, strategies  # noqa: F401 -- importing it registers the container-engine feature

if TYPE_CHECKING:
    pass


_SPEC_GLOB_DIR = "specs"
_DECISION_SOURCES = (
    "docs/adr",
    "doc/adr",
    "adr",
    "docs/decisions",
    "decisions",
    "docs/decisions.md",
    "DECISIONS.md",
)


BACKLOG_AFFECTS = ("adr", "architecture", "setting", "contract")
BACKLOG_MAX_FILES = 20


_ACTIVITY_MAX_DEPTH = 5000  # deeper rows are skipped: a forged depth must not size the indent


_LOG_TAIL = 5 * 1024 * 1024


QUEUE_REASONS = {
    "label": "held by label",
    "not-open": "not open",
    "provider-paused": "provider paused",
    "sub-tickets": "open sub-tickets",
    "change-held": "change held",
    "plan-running": "created by the running plan or replan",
    "change-slot": "waiting for a change slot",
    "drain": "drain",
    "ancestor-running": "waiting for the running job of",
}


_METRIC_HEAD = (
    "runs",
    "agent",
    "gate",
    "input",
    "cached",
    "cache write",
    "output",
    "cost",
    "usage",
)
_CSV_HEAD = (
    "name",
    "runs",
    "agent_s",
    "gate_s",
    "input",
    "cached_input",
    "cache_write",
    "output",
    "cost_usd",
    "runs_with_usage",
    "runs_total",
)


_DEBT_HEAD = ["repo", "detector", "filed", "reused", "measured", "target", "ticket"]


_PL_REQ_KEYS = ("action", "batch", "step", "at")


_RL_REQ_KEYS = ("action", "step", "at")


PATH_ARGUMENTS: weakref.WeakSet[argparse.Action] = weakref.WeakSet()


DESCRIPTION = (
    "Dispatch Beads tickets to coding agents in git worktrees, gate their work, "
    "and merge it after approval; for one repo or a workspace of repos."
)
EPILOG = """\
usual flow:
  orch doctor                       check this host and workspace
  orch plan TEXT | --change NAME    turn a request or spec into tickets
  orch run                          dispatch ready tickets to agents
  orch questions, orch answer ID    answer what agents asked
  orch pending, orch approve ID     record approvals of reviewed work
  orch status, orch logs, orch metrics
docs: README.md and docs/ in the beads-orch repository"""
HIDDEN_COMMANDS: frozenset[str] = frozenset()


COMPLETION_HINT = 'shell completion not installed: pip install "beads-orch[completion]"'


GATE_STAGES_REPLAY = ("attempt", "integration", "base", "release")
_STATUS_OF_OUTCOME = {"passed": "pass", "failed": "fail", "timeout": "timeout", "env": "env"}


COMPLETE_MAX_TITLE = 80
COMPLETE_MAX_TICKETS = 20
COMPLETE_CACHE_TTL = 10
COMPLETE_CACHE_MAX_BYTES = 1 << 20
COMPLETE_CACHE_MAX_IDS = 1000
_COMPLETION_VALUE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,199}$")


REFUSED_IN_AGENT_RUN = frozenset(
    {
        "run",
        "plan",
        "approve",
        "answer",
        "notify",
        "unpause",
        "pause",
        "drain",
        "undrain",
        "secret",
        "decisions",
    }
)
REFUSED_ACTIONS_IN_AGENT_RUN = frozenset(
    {
        ("candidates", "rank"),
        ("candidates", "accept"),
        ("candidates", "pin"),
        ("pipeline", "start"),
        ("pipeline", "pause"),
        ("pipeline", "resume"),
        ("pipeline", "skip"),
        ("release", "start"),
        ("release", "pause"),
        ("release", "resume"),
        ("release", "skip"),
        ("release", "after"),
    }
)
READ_ONLY_COMMANDS = frozenset(
    {"status", "pending", "questions", "metrics", "config", "flow", "completion", "prompts"}
)
AGENT_RUN_REFUSAL = "dispatcher commands are not available inside an agent run"
