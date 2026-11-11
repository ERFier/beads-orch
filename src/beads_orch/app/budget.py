"""Deterministic, byte-based prompt budgets (ADR-0107).

Parts are structural: this module must not depend on the prompt builders.
"""

from __future__ import annotations

from ..core.budget import (
    ARGV_MAX_BYTES,
)
from ..platform import config

ARGV_MAX_TOKENS = ARGV_MAX_BYTES // 4


def prompt_in_argv(tool: str) -> bool:
    """True when the tool's strategy passes `{prompt}` as one argv element."""
    t = config.C.tools.get(tool)
    if t is None:
        return False
    if config.tool_strategy(tool) in ("claude-code", "codex"):
        return True
    return any("{prompt}" in str(c) for c in t.get("cmd") or [])


def budget_of(tool: str) -> int:
    """The start budget in estimated tokens; clamped to the argv ceiling for an argv tool."""
    tokens = config.context_tokens(tool) * config.prompt_share_pct() // 100
    return min(tokens, ARGV_MAX_TOKENS) if prompt_in_argv(tool) else tokens


def caps_of(db: str) -> dict[str, int]:
    return config.prompt_caps(db)
