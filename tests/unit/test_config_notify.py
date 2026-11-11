"""Notification catalogue and workspace settings checks (ADR-0067)."""

from __future__ import annotations

import re

import pytest

from beads_orch.platform.config import NOTIFY_EVENTS, Config, ConfigError

BASE = """
[workspace]
system_repo = "sys"
[repos.sys]
path = "sys"
[roles]
"""


def test_req342_catalogue():
    assert set(NOTIFY_EVENTS) == {
        "question",
        "human-task",
        "needs-human",
        "ready-to-merge",
        "merge-blocked",
        "merge-blocked-env",
        "approval-void",
        "provider-paused",
        "pipeline-close-check",
        "message",
        "pipeline-started",
        "pipeline-finished",
        "pipeline-step",
        "release-started",
        "released",
        "restarted",
        "change-merged",
        "ranking",
        "batch-chosen",
        "provider-resumed",
        "gate-flaky",
        "flaky-debt",
    }
    assert not {"action", "info"} & NOTIFY_EVENTS.keys()
    for name, (group, title) in NOTIFY_EVENTS.items():
        assert re.fullmatch(r"[a-z][a-z0-9-]{0,39}", name)
        assert group in ("action", "info")
        assert title.strip() and title.splitlines() == [title]


@pytest.mark.parametrize(
    "settings,problem",
    [
        ("[notify.events.merge-blokced]", "notify.events.merge-blokced: unknown event"),
        (
            '[notify.events.info]\npriority = "loud"',
            "notify.events.info.priority: expected one of min, low, default, high, urgent",
        ),
        (
            '[notify]\nchannels = ["ntfy", "chat"]\n'
            '[notify.events.merge-blocked]\npriority = "high"\nrepeat_minutes = 60',
            None,
        ),
        ("[notify.events.info]\nother = true", "notify.events.info.other: unknown key"),
        ('[notify.events.info]\nenabled = "yes"', "notify.events.info.enabled"),
        ('[notify.events.info]\nchannels = ["ntfy", "ntfy"]', "notify.events.info.channels"),
        ('[notify.events.info]\nchannels = ["Chat"]', "notify.events.info.channels"),
        ("[notify.events.info]\nrepeat_minutes = -1", "notify.events.info.repeat_minutes"),
        ("[notify.events.info]\nrepeat_minutes = 10081", "notify.events.info.repeat_minutes"),
        ('[notify]\nchannels = "ntfy"', "notify.channels"),
        ('[notify]\nevents = "info"', "notify.events: expected a table"),
        ('[notify.events]\ninfo = "off"', "notify.events.info: expected a table"),
        ("[notify.events.info]\nrepeat_minutes = true", "notify.events.info.repeat_minutes"),
    ],
)
def test_req344_checks(tmp_path, settings, problem):
    path = tmp_path / "orch.toml"
    path.write_text(BASE + settings, encoding="utf-8")
    if problem is not None:
        with pytest.raises(ConfigError) as caught:
            Config().load(path)
        assert problem in str(caught.value)
    else:
        cfg = Config().load(path)
        assert cfg.notify == {
            "channels": ["ntfy", "chat"],
            "events": {"merge-blocked": {"priority": "high", "repeat_minutes": 60}},
        }


def test_req344_other_keys_unchecked(tmp_path):
    path = tmp_path / "orch.toml"
    path.write_text(BASE + '[notify]\nstray = "still allowed"', encoding="utf-8")
    assert Config().load(path).notify["stray"] == "still allowed"
