"""REQ-254: the fake agent session store stays below pytest's basetemp."""

import os
from pathlib import Path

import pytest


def test_req254_suite_sets_the_store_below_basetemp(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    store = Path(os.environ["ORCH_TEST_FAKE_SESSIONS"])
    assert store.is_dir()
    assert store.resolve().is_relative_to(tmp_path_factory.getbasetemp().resolve())
