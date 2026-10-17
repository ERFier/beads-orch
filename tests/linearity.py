"""Linear-growth checks that need no absolute CPU-time limit.

CPU time is not immune to contention (shared cores, caches, hyperthreads), so a test
that guards against super-linear behaviour compares the cost at two input sizes, best
of a few samples, instead of asserting a number of seconds.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

SAMPLES = 3
FLOOR = 1e-3  # CPU seconds below which a cost is noise
GROWTH = 3  # allowed factor above linear growth; quadratic growth exceeds it by far


def best_cpu(fn: Callable[[], Any], samples: int = SAMPLES) -> tuple[float, Any]:
    """Smallest CPU time of `samples` calls of `fn` and the result of the last call."""
    best, out = float("inf"), None
    for _ in range(samples):
        t0 = time.process_time()
        out = fn()
        best = min(best, time.process_time() - t0)
    return best, out


def assert_linear(
    run: Callable[[Any], Any],
    make: Callable[[int], Any],
    small: int,
    large: int,
    *,
    samples: int = SAMPLES,
) -> Any:
    """Assert `run(make(large))` costs far less than quadratic growth over `run(make(small))`.

    Returns the result of `run` on the large input so the caller can check it.
    """
    small_in, large_in = make(small), make(large)
    c_small, _ = best_cpu(lambda: run(small_in), samples)
    c_large, out = best_cpu(lambda: run(large_in), samples)
    limit = GROWTH * (large / small) * max(c_small, FLOOR)
    assert c_large < limit, f"cost grew {c_large:.3f}s vs {c_small:.3f}s, limit {limit:.3f}s"
    return out


def assert_not_slower(
    run: Callable[[], Any], baseline: Callable[[], Any], *, factor: int = 100, repeat: int = 50
) -> Any:
    """Assert a crafted input costs within `factor` of a benign one of the same size.

    For inputs a length cap bounds, where only catastrophic backtracking can go wrong.
    """
    c_base, _ = best_cpu(lambda: [baseline() for _ in range(repeat)])
    c_run, out = best_cpu(lambda: [run() for _ in range(repeat)])
    assert c_run < factor * max(c_base, FLOOR), f"crafted input {c_run:.3f}s vs {c_base:.3f}s"
    return out[0]
