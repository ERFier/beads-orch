"""Linear-growth checks that need no absolute CPU-time limit.

CPU time is not immune to contention (shared cores, caches, hyperthreads), so a test
that guards against super-linear behaviour compares the cost at two input sizes, best
of a few samples, instead of asserting a number of seconds.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from functools import partial
from typing import Any

SAMPLES = 3
ROUNDS = 5  # alternating small/large batch pairs in `assert_linear`
FLOOR = 1e-3  # CPU seconds below which a cost is noise
MEASURABLE = 1e-2  # CPU seconds a timed batch should cost, well above timer resolution


def best_cpu(fn: Callable[[], Any], samples: int = SAMPLES) -> tuple[float, Any]:
    """Smallest CPU time of `samples` calls of `fn` and the result of the last call."""
    best, out = float("inf"), None
    for _ in range(samples):
        t0 = time.process_time()
        out = fn()
        best = min(best, time.process_time() - t0)
    return best, out


def _batch(fn: Callable[[], Any], reps: int) -> Any:
    out = None
    for _ in range(reps):
        out = fn()
    return out


def calibrate(fn: Callable[[], Any]) -> int:
    """Repetitions of `fn` that make one timed batch cost at least `MEASURABLE`."""
    reps = 1
    while reps < 1 << 20 and best_cpu(partial(_batch, fn, reps), 1)[0] < MEASURABLE:
        reps *= 2
    return reps


def assert_linear(
    run: Callable[[Any], Any],
    make: Callable[[int], Any],
    small: int,
    large: int,
    *,
    rounds: int = ROUNDS,
) -> Any:
    """Assert `run(make(large))` costs far less than quadratic growth over `run(make(small))`.

    Repetitions are calibrated once per size so a batch is measurable. Then `rounds`
    alternating pairs (small batch, large batch) are timed and the minimum per-call cost of
    each size is kept. Interleaving matters: a contention burst (shared cores, host
    preemption, which `process_time` includes on WSL2) lasts longer than one batch, so
    sampling all small batches and then all large ones lets one burst inflate every sample
    of one size, while alternating pairs leave each size an undisturbed sample.
    For ratio r, linear growth is r times the small cost and quadratic growth r**2; the
    limit r**1.5 is the geometric middle (1000x for r = 100). Returns the result of `run`
    on the large input so the caller can check it.
    """
    small_in, large_in = make(small), make(large)
    f_small, f_large = partial(run, small_in), partial(run, large_in)
    reps_small, reps_large = calibrate(f_small), calibrate(f_large)
    c_small = c_large = float("inf")
    out = None
    for _ in range(rounds):
        t, _ = best_cpu(partial(_batch, f_small, reps_small), 1)
        c_small = min(c_small, t / reps_small)
        t, out = best_cpu(partial(_batch, f_large, reps_large), 1)
        c_large = min(c_large, t / reps_large)
    limit = (large / small) ** 1.5 * c_small
    assert c_large < limit, (
        f"cost grew {c_large:.3g}s vs {c_small:.3g}s per call (ratio {c_large / max(c_small, 1e-12):.0f}), limit {limit:.3g}s"
    )
    return out


def assert_not_slower(
    run: Callable[[], Any], baseline: Callable[[], Any], *, factor: int = 100, repeat: int = 50
) -> Any:
    """Assert a crafted input costs within `factor` of a benign one of the same size.

    For inputs a length cap bounds, where only catastrophic backtracking can go wrong.
    """
    c_base, _ = best_cpu(lambda: [baseline() for _ in range(repeat)])
    c_run, out = best_cpu(lambda: [run() for _ in range(repeat)])
    assert c_run < factor * max(c_base, FLOOR), f"crafted input {c_run:.3g}s vs {c_base:.3g}s"
    return out[0]
