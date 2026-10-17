"""Tier selection, the serial partition and the req marker, proved through `pytest --collect-only`."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TIERS = ("unit", "integration", "e2e")

pytestmark = pytest.mark.serial  # several full collections: keep them off the parallel workers

_ID = re.compile(r"^tests/\S+?\.py::\S")


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
    )


def _collect(*args: str) -> list[str]:
    r = _run(*args)
    assert r.returncode == 0, f"collect {args} failed:\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}"
    return [ln.strip() for ln in r.stdout.splitlines() if _ID.match(ln)]


def _tier_of(test_id: str) -> str | None:
    parts = test_id.split("::")[0].split("/")
    return parts[1] if len(parts) > 2 and parts[1] in TIERS else None


def _partition_problems(ids: list[str]) -> list[str]:
    return [f"{i} is not under tests/<tier>/" for i in ids if _tier_of(i) is None]


@pytest.fixture(scope="module")
def all_ids() -> list[str]:
    ids = _collect()
    assert ids, "no tests collected"
    return ids


def test_partition_helper_names_the_offending_id():
    ids = ["tests/unit/a.py::t", "tests/fakes/x.py::t2", "tests/test_top.py::t3"]
    problems = _partition_problems(ids)
    assert len(problems) == 2
    assert "tests/fakes/x.py::t2" in problems[0]
    assert "tests/test_top.py::t3" in problems[1]
    assert _partition_problems(["tests/e2e/a.py::t"]) == []


def test_every_id_is_in_exactly_one_tier(all_ids):
    problems = _partition_problems(all_ids)
    assert not problems, "\n".join(problems[:20])


@pytest.mark.parametrize("tier", TIERS)
def test_marker_selects_exactly_the_tier_directory(tier, all_ids):
    selected = set(_collect("-m", tier))
    expected = {i for i in all_ids if i.startswith(f"tests/{tier}/")}
    assert expected, f"no tests under tests/{tier}"
    assert selected == expected, (
        f"-m {tier}: extra {sorted(selected - expected)[:5]}, "
        f"missing {sorted(expected - selected)[:5]}"
    )


def test_tiers_cover_all_ids_without_overlap(all_ids):
    sets = [set(_collect("-m", t)) for t in TIERS]
    assert sum(len(s) for s in sets) == len(set().union(*sets)), "a test is in two tiers"
    assert set().union(*sets) == set(all_ids)


def test_serial_partition_is_complete_and_disjoint(all_ids):
    parallel = set(_collect("-m", "not serial"))
    serial = set(_collect("-m", "serial"))
    assert serial, "no serial tests"
    assert not parallel & serial, sorted(parallel & serial)[:5]
    assert parallel | serial == set(all_ids)
    assert len(parallel) + len(serial) == len(set(all_ids))


def test_not_e2e_keeps_fast_unit_tests_and_drops_e2e():
    ids = _collect("-m", "not e2e")
    assert not [i for i in ids if i.startswith("tests/e2e/")]
    for f in ("test_gate.py", "test_config.py", "test_prompts.py"):
        assert any(i.startswith(f"tests/unit/{f}::") for i in ids), f


def test_req_marker_comes_from_the_name():
    # The file lives under tests/unit, not tests/integration.
    want = "tests/unit/test_req_output_matching.py::test_req66_c_many_lines_is_none"
    assert want in _collect("-m", "req")
    r = _run("--req-report", "-m", "req")
    assert r.returncode == 0, r.stdout[-1500:]
    assert re.search(r"^REQ-66 [1-9]\d*$", r.stdout, re.M), r.stdout[-1500:]
