"""Run-time estimates from the run journal (ADR-0046), shared by the pool and progress lines.

Moved from `pool` and `progress` in legacy-dissolution P2-9.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from statistics import mean

from ..core.admission import RULE_MARK, is_rule_work
from . import journal


class Estimates:
    """Reuse journal lines across keys until the file's size or nanosecond mtime changes."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path if path is not None else journal.path()
        self._stamp: tuple[int, int] | None = None
        self._loaded = False
        self._lines: list[dict] = []

    def lines(self) -> list[dict]:
        """Read history again only when its size or nanosecond mtime changed."""
        try:
            stat = self.path.stat()
            stamp = (stat.st_size, stat.st_mtime_ns)
        except OSError:
            stamp = None
        if not self._loaded or stamp != self._stamp:
            try:
                self._lines = journal.read(self.path)
            except Exception:  # noqa: BLE001 - an unreadable journal means no estimate
                self._lines = []
            self._stamp = stamp
            self._loaded = True
        return self._lines

    def estimate(
        self,
        work: str,
        repo: str,
        tool: str,
        profile: journal.Profile | None = None,
    ) -> tuple[float | None, float | None, str]:
        """Read changed history through the journal reader and estimate one key."""
        return estimate(self.lines(), work, repo, tool, profile)


ESTIMATE_WINDOW = 10


ESTIMATE_MARGIN = 1.25


#: The gate stage name of a release-pipeline command step (adapters.gate.run_command).
COMMAND_STAGE = "pipeline"

#: The need of a command step without a measured run of its own: seconds-long, small.
COMMAND_DEFAULT_MB = 256.0
COMMAND_DEFAULT_CORES = 0.5


def estimate(
    lines: list[dict],
    work: str,
    repo: str,
    tool: str,
    profile: journal.Profile | None = None,
) -> tuple[float | None, float | None, str]:
    """Estimate memory (MB), CPU (cores) and the source ("", "work" or "type") of a start.

    The own key comes first; without a measured line the same work with any tool (agents
    only), then the same type in the repo (REQ-550).
    """

    def collect(
        match: Callable[[dict], bool], *, match_profile: bool = False
    ) -> list[tuple[float, float]]:
        samples: list[tuple[float, float]] = []
        for line in reversed(lines):
            if line.get("repo") != repo or not match(line):
                continue
            if match_profile and journal.gate_profile(line) != profile:
                continue
            peak, cpu, duration = (line.get(k) for k in ("peak_rss_mb", "cpu_s", "duration_s"))
            if any(isinstance(v, bool) or not isinstance(v, int | float) for v in (peak, cpu)):
                continue
            if (
                isinstance(duration, bool)
                or not isinstance(duration, int | float)
                or not duration > 0
            ):
                continue
            samples.append((peak, cpu / duration))
            if len(samples) == ESTIMATE_WINDOW:
                break
        return samples

    rule_gate = tool == "" and is_rule_work(work)
    base = work.partition(RULE_MARK)[0]

    def own(line: dict) -> bool:
        if line.get("type") == "agent":
            return line.get("kind") == work and line.get("tool") == tool
        if line.get("type") != "gate" or tool != "":
            return False
        if rule_gate:  # the rule's own runs under the same command: the admission key matches
            return line.get("stage") == base and line.get("admission") == work
        # a full gate is not averaged with rule-chosen runs of the same stage
        return line.get("stage") == work and not line.get("rules")

    def same_work(line: dict) -> bool:
        return line.get("type") == "agent" and line.get("kind") == work

    def same_type(line: dict) -> bool:
        if tool == "":  # a full gate never borrows the estimate of a rule-chosen run
            return line.get("type") == "gate" and not line.get("rules")
        return line.get("type") == "agent"

    with_profile = profile is not None and tool == ""
    chain: list[tuple[str, list[tuple[float, float]]]] = [
        ("", collect(own, match_profile=with_profile))
    ]
    if with_profile:
        chain.append(("", collect(own)))
    if tool != "":
        chain.append(("work", collect(same_work)))
    # a command step or a rule gate never borrows the full-gate estimate
    if work != COMMAND_STAGE and not rule_gate or tool != "":
        chain.append(("type", collect(same_type)))
    for source, samples in chain:
        if samples:
            return (
                mean(peak for peak, _ in samples) * ESTIMATE_MARGIN,
                mean(cpu for _, cpu in samples) * ESTIMATE_MARGIN,
                source,
            )
    return None, None, ""
