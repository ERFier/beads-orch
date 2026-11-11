"""Deterministic, byte-based prompt budgets (ADR-0107).

Parts are structural: this module must not depend on the prompt builders.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, Self, TypeVar

from .platform import config

KEEP: dict[str, str] = {
    "ticket-notes": "end",
    "answers": "end",
    "findings": "start",
    "history": "end",
    "change-tickets": "start",
    "role-notes": "start",
    "spec": "start",
    "decisions": "start",
    "memory": "start",
}
CUT_ORDER: tuple[str, ...] = (
    "memory",
    "change-tickets",
    "history",
    "role-notes",
    "decisions",
    "ticket-notes",
    "spec",
    "answers",
    "findings",
)
CORE_KINDS = frozenset(
    {"role-prompt", "ticket", "gate-command", "earlier-attempt", "merge-resolution", "question"}
)


class Part(Protocol):
    """The read-only subset of agents.Part needed here, without importing agents."""

    @property
    def kind(self) -> str: ...

    @property
    def text(self) -> str: ...

    def _replace(self, **kwargs: Any) -> Self: ...


P = TypeVar("P", bound=Part)


@dataclass(frozen=True)
class Cut:
    kind: str
    orig_bytes: int
    kept_bytes: int
    lines_left_out: int


@dataclass(frozen=True)
class Fitted:
    parts: list[Part]
    cuts: list[Cut]
    tokens: int
    core_tokens: int
    over: bool


def estimate(text: str) -> int:
    """Estimate tokens from UTF-8 bytes, rounding up."""
    return (len(text.encode("utf-8")) + 3) // 4


# One argv element is capped at 131 072 bytes (MAX_ARG_STRLEN); leave room for the other
# arguments (ADR-0107, beads-orch-stse). Not configurable.
ARGV_MAX_BYTES = 120_000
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


def where_of(kind: str, tid: str) -> str:
    if kind == "ticket-notes":
        return f"bd show {tid}"
    if kind == "memory":
        return "bd memories"
    return "not available to this run"


def _split(text: str) -> tuple[str, str]:
    # Only the first nonblank line can be an orch heading. Never search the body.
    offset = len(text) - len(text.lstrip("\n"))
    if text.startswith("## ", offset):
        end = text.find("\n", offset)
        if end == -1:
            return text + "\n", ""
        return text[: end + 1], text[end + 1 :]
    return text[:offset], text[offset:]


def _marker(kind: str, orig: int, kept: int, omitted: int, where: str) -> str:
    side = "newest" if kind in {"ticket-notes", "answers", "findings", "history"} else "first"
    return (
        f"[cut by orch: {kind} {orig} bytes, kept the {side} {kept} bytes, "
        f"{omitted} lines left out; full text: {where}]\n"
    )


def _max_marker(kind: str, body: str, where: str) -> str:
    size = len(body.encode("utf-8"))
    return _marker(kind, size, size, len(body.splitlines()), where)


def cut(part: P, cap: int, where: str) -> tuple[P, Cut | None]:
    """Keep the relevant body end, its heading and an explicit cut marker.

    A cap below the heading/marker size still retains that mandatory minimum.
    Reserve maximal counter widths and a closing fence before selecting lines;
    selection and joining are linear even for a body made of many tiny lines.
    """
    if estimate(part.text) <= cap:
        return part, None
    heading, body = _split(part.text)
    raw = body.encode("utf-8")
    lines = raw.splitlines(keepends=True)
    reserve = len((heading + _max_marker(part.kind, body, where)).encode("utf-8"))
    # A balancing fence needs four bytes, or five if a final newline is missing.
    room = max(0, cap * 4 - reserve - 5)
    end = KEEP[part.kind] == "end"
    selected: list[bytes] = []
    for line in reversed(lines) if end else lines:
        if len(line) <= room:
            selected.append(line)
            room -= len(line)
            continue
        if room:
            fragment = line[-room:] if end else line[:room]
            fragment = fragment.decode("utf-8", errors="ignore").encode("utf-8")
            if fragment:
                selected.append(fragment)
        break
    if end:
        selected.reverse()
    kept = b"".join(selected).decode("utf-8")
    kept_bytes = len(kept.encode("utf-8"))
    omitted = len(lines) - len(selected)
    # A partially retained line also has omitted content.
    if selected and kept_bytes < sum(
        map(len, lines[-len(selected) :] if end else lines[: len(selected)])
    ):
        omitted += 1
    rendered = kept
    if sum(line.startswith("```") for line in kept.splitlines()) % 2:
        if end:
            rendered = "```\n" + kept
        else:
            rendered = kept + ("" if kept.endswith("\n") else "\n") + "```\n"
    marker = _marker(part.kind, len(raw), kept_bytes, omitted, where)
    result = part._replace(text=heading + marker + rendered)
    return result, Cut(part.kind, len(raw), kept_bytes, omitted)


def core_tokens(parts: list[Part], tid: str) -> int:
    """Reserve core text, maximal markers and a possible balancing fence.

    Use the actual ticket id so even arbitrarily long ids are covered. Counter
    widths are bounded by the original body's byte size and line count.
    """
    size = 0
    for part in parts:
        if part.kind in CORE_KINDS or part.kind not in KEEP:
            size += len(part.text.encode("utf-8"))
        else:
            heading, body = _split(part.text)
            where = where_of(part.kind, tid)
            size += len((heading + _max_marker(part.kind, body, where)).encode("utf-8"))
            if any(line.startswith("```") for line in body.splitlines()):
                # Include a separator newline for a body without a final newline.
                size += 5
    return (size + 3) // 4


def fit(parts: list[Part], budget: int, caps: dict[str, int], tid: str) -> Fitted:
    """Apply caps and then reduce kinds in priority order, always from originals."""
    fitted = list(parts)
    changes: dict[int, Cut] = {}
    sizes: list[int] = []
    for i, part in enumerate(parts):
        if part.kind in KEEP and part.kind in caps:
            fitted[i], change = cut(part, caps[part.kind], where_of(part.kind, tid))
            if change is not None:
                changes[i] = change
        sizes.append(len(fitted[i].text.encode("utf-8")))
    total = sum(sizes)
    for kind in CUT_ORDER:
        for i, part in enumerate(parts):
            if total <= budget * 4:
                break
            if part.kind != kind:
                continue
            cap = max(0, (budget * 4 - (total - sizes[i])) // 4)
            fitted[i], change = cut(part, cap, where_of(kind, tid))
            if change is not None:
                changes[i] = change
            size = len(fitted[i].text.encode("utf-8"))
            total += size - sizes[i]
            sizes[i] = size
    core = core_tokens(parts, tid)
    over = core > budget
    return Fitted(
        parts if over else fitted,
        [changes[i] for i in sorted(changes)],
        (sum(len(p.text.encode("utf-8")) for p in parts) + 3) // 4 if over else (total + 3) // 4,
        core,
        over,
    )
