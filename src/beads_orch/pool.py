"""Worker-pool resource estimates from the run journal (ADR-0046)."""

from __future__ import annotations

from pathlib import Path
from statistics import mean

from . import journal

ESTIMATE_WINDOW = 10
ESTIMATE_MARGIN = 1.25
SAMPLE_INTERVAL_S = 2.0
SWAP_GROWTH_MB = 64


def estimate(
    lines: list[dict], work: str, repo: str, tool: str
) -> tuple[float | None, float | None]:
    """Estimate memory (MB) and CPU (cores) from the last ten measured runs of a key."""
    samples: list[tuple[float, float]] = []
    for line in reversed(lines):
        if line.get("repo") != repo:
            continue
        if line.get("type") == "agent":
            if line.get("kind") != work or line.get("tool") != tool:
                continue
        elif line.get("type") == "gate":
            if line.get("stage") != work or tool != "":
                continue
        else:
            continue
        peak, cpu, duration = (line.get(k) for k in ("peak_rss_mb", "cpu_s", "duration_s"))
        if any(isinstance(v, bool) or not isinstance(v, int | float) for v in (peak, cpu)):
            continue
        if isinstance(duration, bool) or not isinstance(duration, int | float) or not duration > 0:
            continue
        samples.append((peak, cpu / duration))
        if len(samples) == ESTIMATE_WINDOW:
            break
    if not samples:
        return None, None
    return (
        mean(peak for peak, _ in samples) * ESTIMATE_MARGIN,
        mean(cpu for _, cpu in samples) * ESTIMATE_MARGIN,
    )


class Estimates:
    """Reuse journal lines across keys until the file's size or nanosecond mtime changes."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path if path is not None else journal.path()
        self._stamp: tuple[int, int] | None = None
        self._loaded = False
        self._lines: list[dict] = []

    def estimate(self, work: str, repo: str, tool: str) -> tuple[float | None, float | None]:
        """Read changed history through the journal reader and estimate one key."""
        try:
            stat = self.path.stat()
            stamp = (stat.st_size, stat.st_mtime_ns)
        except OSError:
            stamp = None
        if not self._loaded or stamp != self._stamp:
            self._lines = journal.read(self.path)
            self._stamp = stamp
            self._loaded = True
        return estimate(self._lines, work, repo, tool)
