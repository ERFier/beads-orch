"""A personal user.toml in the real config dir never changes test results (beads-orch-5tlq)."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from tests.conftest import SRC, TESTS

pytestmark = pytest.mark.component("foundation")


@pytest.mark.parametrize("layout", ["xdg", "home-fallback"])
def test_personal_user_toml_does_not_change_config_tests(tmp_path, layout):
    home = tmp_path / "home"
    cfg = home / ".config" if layout == "home-fallback" else home
    (cfg / "orch").mkdir(parents=True)
    (cfg / "orch" / "user.toml").write_text(
        '[notify]\nntfy_url = "secret:ntfy"\n', encoding="utf-8"
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env.update(HOME=str(home), APPDATA=str(home), PYTHONPATH=str(SRC))
    if layout == "xdg":
        env["XDG_CONFIG_HOME"] = str(home)
    else:
        env.pop("XDG_CONFIG_HOME", None)
    env.pop("ORCH_USER_CONFIG", None)
    proc = subprocess.run(
        [
            sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
            str(TESTS / "unit" / "test_config_notify.py"),
            str(TESTS / "unit" / "test_doctor_secrets.py"),
        ],
        env=env, cwd=tmp_path, capture_output=True, text=True, timeout=300,
    )  # fmt: skip
    assert proc.returncode == 0, proc.stdout + proc.stderr
