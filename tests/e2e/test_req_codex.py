"""Security test cases REQ-90 (c) and the opt-out edge case: codex never resumes (ADR-0016 D4).

Offline: the real `orch` runs against the fake `bd` and the fake agent; a FAKE_HOOK script
records each argv and prints a codex-style `session id:` line.
"""

from __future__ import annotations

import re

import pytest

from beads_orch.app import agents
from tests.e2e.test_req_free_rerun import _prompt, _runs, _setup, _state, _ticket

pytestmark = pytest.mark.component("runner")

OTHER = "0f8c1a2b-1111-4222-8333-444455556666"
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
BODY = f"print('session id: {OTHER}')\n"


def test_req90_c_codex_rerun_never_resumes_nor_reads_stdout(workspace, tmp_path):
    """REQ-90 (c): stdout's session id is ignored; the rerun is a fresh start with a note."""
    ws, hook, dump = _setup(workspace, tmp_path, "codex", body=BODY)
    tid = _ticket(ws, hook, "FAKE_FAIL: unfinished")
    ws.orch("run", "--max", "1")
    runs = _runs(dump, tid)
    assert len(runs) == 2
    for r in runs:
        argv = r["argv"]
        assert OTHER not in " ".join(argv)
        assert "resume" not in argv and "--last" not in argv
        assert "--resume" not in argv and "--session-id" not in argv
    second = _prompt(runs[1]["argv"])
    first = _prompt(runs[0]["argv"])
    assert second.startswith(first)
    assert "\n\n## Previous run\n\n" in second
    tail = second[len(first) :]
    assert tail.startswith("\n\n## Previous run\n\n")
    assert not UUID_RE.search(tail)
    st = _state(ws, tid)
    assert st["session"]["id"] is None


def test_codex_agent_key_generic_keeps_generic_and_own_provider(workspace, tmp_path):
    """Edge: `agent = "generic"` on a codex tool opts out of the migration (provider = name)."""
    from beads_orch.adapters import strategies
    from beads_orch.platform import config
    from beads_orch.platform.config import Config

    ws, hook, dump = _setup(workspace, tmp_path, "generic")
    cfg = Config().load(ws.sys / "orch.toml")
    cfg = cfg if cfg is not None else config.C
    cfg.tools["cx"] = {"cmd": ["codex", "exec", "{prompt}"], "agent": "generic"}
    old = config.C
    config.C = cfg
    try:
        assert config.tool_strategy("cx", cfg) == "generic"
        assert strategies.provider_of("cx") == "cx"
        assert strategies.family_of("cx") is None
    finally:
        config.C = old
    assert agents.REPAIR_MSG  # the module under test is importable
