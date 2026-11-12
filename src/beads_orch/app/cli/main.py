"""The orch main commands (legacy-dissolution P2-13)."""

from __future__ import annotations

import contextlib
import os
import signal
import sys

from ...adapters import strategies
from ...platform import util
from ...platform.config import (
    C,
    ConfigError,
    find_config,
    own_agent_workspace,
)
from ...platform.hooks import load_plugins
from .common import (
    AGENT_RUN_REFUSAL,
    READ_ONLY_COMMANDS,
    REFUSED_ACTIONS_IN_AGENT_RUN,
    REFUSED_IN_AGENT_RUN,
)
from .parser import _complete_on_tab, build_parser


def _read_only(a) -> bool:
    """True for a parsed listing command; `prompts --copy` and `metrics --csv` write files."""
    writes = (a.cmd == "prompts" and getattr(a, "copy", None)) or (
        a.cmd == "metrics" and getattr(a, "csv", None) is not None
    )
    return a.cmd in READ_ONLY_COMMANDS and not writes


def main(argv=None):
    if hasattr(signal, "SIGPIPE"):
        # a vanished reader (`| tee` killed by Ctrl-C) must not kill a state change; only a
        # parsed read-only operation gets the default action (below)
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)
        util.guard_console()
    for stream in (sys.stdout, sys.stderr):  # a redirected Windows stream defaults to cp1252
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = build_parser()
    if "_ARGCOMPLETE" in os.environ:
        _complete_on_tab(parser)
    a = parser.parse_args(argv)
    if hasattr(signal, "SIGPIPE") and _read_only(a):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)  # `orch status | head` prints no traceback
    if getattr(a, "needs_config", True):
        try:
            # load log lines go to stderr when the command prints one JSON document
            quiet = getattr(a, "json", False) and (a.cmd, getattr(a, "action", None)) == (
                "config",
                "show",
            )
            with contextlib.redirect_stdout(sys.stderr) if quiet else contextlib.nullcontext():
                C.load(find_config(a.config))
        except ConfigError as e:
            print(e, file=sys.stderr)
            raise SystemExit(2) from e
        if a.cmd in REFUSED_IN_AGENT_RUN and own_agent_workspace(C.path):
            print(f"orch {a.cmd}: {AGENT_RUN_REFUSAL}", file=sys.stderr)
            raise SystemExit(2)
        if (a.cmd, getattr(a, "action", None)) in REFUSED_ACTIONS_IN_AGENT_RUN and (
            own_agent_workspace(C.path)
        ):
            print(f"orch {a.cmd} {a.action}: {AGENT_RUN_REFUSAL}", file=sys.stderr)
            raise SystemExit(2)
        if not getattr(a, "skip_plugins", False):
            load_plugins()  # hooks also fire for answer and approve
            try:
                strategies.validate_strategies(C)
            except ConfigError as e:
                print(e, file=sys.stderr)
                raise SystemExit(2) from e
    rc = a.f(a)
    if isinstance(rc, int) and rc:
        raise SystemExit(rc)
