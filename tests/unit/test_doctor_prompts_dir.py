"""The prompts-dir doctor check detects stale workspace prompt copies."""

from __future__ import annotations

import os

import pytest

from beads_orch import __version__
from beads_orch.app import doctor
from beads_orch.app.doctor import Context, Result


def _ctx(prompts_dir):
    from types import SimpleNamespace

    cfg = SimpleNamespace(prompts_dir=prompts_dir)
    return Context(cfg=cfg, config_error=None, repos=(), tools=())


def _bundled_worker():
    from importlib import resources

    return (
        resources.files("beads_orch").joinpath("prompts", "worker.md").read_text(encoding="utf-8")
    )


@pytest.mark.parametrize(
    "scenario",
    ["Stale copy", "Matching copy and own prompt", "Unreadable copy", "No prompts_dir"],
)
def test_req333_prompts_dir(tmp_path, scenario):
    prompts_dir = tmp_path / "prompts"
    prompts_dir.mkdir()
    worker = prompts_dir / "worker.md"

    if scenario == "Stale copy":
        worker.write_text(_bundled_worker() + "\nEdited copy.\n", encoding="utf-8")
        stale = doctor._prompts_dir(_ctx(prompts_dir))
        assert len(stale) == 1
        assert stale[0].status == "warn"
        assert "worker.md" in stale[0].message
        assert __version__ in stale[0].message
        assert "no bundled changes" in stale[0].message
        assert "worker.md" in stale[0].hint
        assert stale[0].hint.endswith("delete the copy to use the bundled prompt")
        # Warnings do not make doctor fail; only a fail result produces a nonzero exit.
        assert all(result.status != "fail" for result in stale)
    elif scenario == "Matching copy and own prompt":
        worker.write_text(_bundled_worker(), encoding="utf-8")
        (prompts_dir / "custom.md").write_text("custom", encoding="utf-8")
        assert doctor._prompts_dir(_ctx(prompts_dir)) == [
            Result("ok", "1 copies match the bundled prompts")
        ]
    elif scenario == "Unreadable copy":
        if not hasattr(os, "mkfifo"):
            pytest.skip("FIFO files are not supported on this platform")
        os.mkfifo(worker)
        assert doctor._prompts_dir(_ctx(prompts_dir)) == [
            Result("warn", "prompts_dir file worker.md is not a readable regular file")
        ]
    else:
        assert doctor._prompts_dir(_ctx(None)) == [Result("ok", "no prompts_dir")]
