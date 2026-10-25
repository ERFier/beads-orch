"""The linear-growth check separates linear from quadratic work."""

from __future__ import annotations

import pytest

from tests.linearity import assert_linear


def quad(s: str) -> int:
    k = 0
    for i in range(0, len(s), 300):
        k += s.count("b", 0, i)
    return k


def test_quadratic_run_is_rejected():
    with pytest.raises(AssertionError, match="cost grew"):
        assert_linear(quad, lambda n: "a" * n, 3 * 10**3, 3 * 10**5)


def test_linear_run_passes_and_returns_result():
    assert assert_linear(lambda s: s.count("b"), lambda n: "ab" * n, 10**4, 10**6) == 10**6
