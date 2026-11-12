"""The orch parser commands (legacy-dissolution P2-13)."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import stat
import sys
import time
from datetime import UTC, date, datetime
from importlib import resources
from pathlib import Path

from ... import __version__
from ...adapters import strategies
from ...adapters.beads import tracker
from ...adapters.beads.bd import (
    has_label,
    open_issues,
    role_of,
)
from ...core import candidates as core_candidates
from ...core.dispatch import check_change_name
from ...platform import hooks, journal, secrets, util
from ...platform.config import (
    CONFIG_NAME,
    C,
    all_dbs,
    find_config,
    repo_path,
)
from ...store import decisions
from ...store.questions import questions as question_repo
from ...store.ranking import ranking as ranking_repo
from ...store.ranking import thaw
from ...store.state import (
    load_state,
    pause_entries,
)
from .. import candidates, doctor
from .. import decisions as app_decisions
from .approve import cmd_approve, cmd_notify, cmd_pending
from .candidates import cmd_candidates
from .checks import cmd_doctor, cmd_gate_run, cmd_secret
from .common import (
    _COMPLETION_VALUE,
    COMPLETE_CACHE_MAX_BYTES,
    COMPLETE_CACHE_MAX_IDS,
    COMPLETE_CACHE_TTL,
    COMPLETE_MAX_TICKETS,
    COMPLETE_MAX_TITLE,
    COMPLETION_HINT,
    DESCRIPTION,
    EPILOG,
    GATE_STAGES_REPLAY,
    HIDDEN_COMMANDS,
    PATH_ARGUMENTS,
)
from .control import (
    _marks,
    cmd_drain,
    cmd_expedite,
    cmd_pause,
    cmd_undrain,
    cmd_unexpedite,
    cmd_unpause,
)
from .metrics import cmd_metrics
from .pipeline import _run_view, cmd_pipeline, cmd_release
from .questions import cmd_answer, cmd_ask, cmd_backlog, cmd_decisions, cmd_ids, cmd_questions
from .setup import cmd_init
from .show import cmd_config, cmd_flow, cmd_graph, cmd_prompts, cmd_skills
from .status import cmd_logs, cmd_queue, cmd_status
from .work import cmd_plan, cmd_run, cmd_spec_constitution, cmd_spec_context


def _complete_none(**_kwargs):
    return {}


def _completes(action: argparse.Action, kind: str) -> argparse.Action:
    """Declare what Tab offers for a value argument (ADR-0077 Decision 2).

    `kind` is a value kind (a key of `_COMPLETERS`), `none` (nothing) or `path` (file names, the
    only kind that falls back to argcomplete's default completer).
    """
    if kind == "path":
        PATH_ARGUMENTS.add(action)
    elif kind == "none":
        # fixed choices complete through argcomplete's own ChoicesCompleter
        if action.choices is None:
            action.completer = _complete_none  # type: ignore[attr-defined]
    else:
        action.completer = _COMPLETERS[kind]  # type: ignore[attr-defined]
    return action


def _arg(
    parser: argparse.ArgumentParser | argparse._ArgumentGroup, kind: str, *args, **kwargs
) -> argparse.Action:
    return _completes(parser.add_argument(*args, **kwargs), kind)


def add_ask_args(x: argparse.ArgumentParser, *, free_text_required: bool = True) -> None:
    # free_text_required=False (orch-agent) leaves the free-text options unset (None) so that
    # agentcli can tell "absent" from "empty" before it reads them from stdin (ADR-0008).
    text_default = "" if free_text_required else None
    _arg(x, "none", "--blocks", required=True, help="ticket the question blocks")
    _arg(x, "none", "--question", required=free_text_required, help="the question")
    _arg(x, "none", "--context", default=text_default, help="background for the answerer")
    _arg(
        x,
        "none",
        "--option",
        action="append",
        default=[] if free_text_required else None,
        help="a possible answer as KEY=TEXT (repeatable)",
    )
    _arg(x, "none", "--suggest", default=text_default, help="the asker's suggested answer")
    x.add_argument(
        "--answerer",
        choices=["opus", "human", "system"],
        default="opus",
        help="who answers: opus, human or system",
    )
    _arg(x, "repos", "--db", help="repo of the ticket (default: found by id)")


def add_ids_args(x: argparse.ArgumentParser) -> None:
    _arg(x, "none", "prefix", help="id prefix, e.g. ADR-, REQ- or R-")
    _arg(x, "none", "--count", default="1", help="how many ids to reserve (1–20)")


def add_backlog_args(x: argparse.ArgumentParser, *, free_text_required: bool = True) -> None:
    _arg(x, "none", "--title", required=free_text_required, help="ticket title")
    _arg(
        x,
        "none",
        "--details",
        default="" if free_text_required else None,
        help="ticket description",
    )
    _arg(x, "none", "--from", dest="from_", help="ticket the finding was discovered in")
    _arg(
        x,
        "none",
        "--file",
        dest="files",
        action="append",
        default=None,
        help="repo-relative path the finding concerns (repeatable, at most 20)",
    )
    _arg(
        x,
        "none",
        "--affects",
        type=lambda v: v.split(","),
        default=None,
        help="comma-separated: adr, architecture, setting, contract",
    )
    x.add_argument(
        "--type",
        default="task",
        choices=["task", "bug", "feature", "chore"],
        help="ticket type",
    )
    _arg(x, "repos", "--db", help="repo to file it in (default: found by --from)")


def build_parser():
    p = argparse.ArgumentParser(
        prog="orch",
        description=DESCRIPTION,
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _arg(
        p,
        "path",
        "--config",
        help=f"path to {CONFIG_NAME} (default: $ORCH_CONFIG or search upward)",
    )
    p.add_argument(
        "--version",
        action="version",
        version=f"orch {__version__}",
        help="show orch's version and exit",
    )
    sub = p.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    x = sub.add_parser("init", help=f"write a template {CONFIG_NAME} here")
    x.add_argument("--force", action="store_true", help="overwrite an existing orch.toml")
    x.add_argument(
        "--workspace", action="store_true", help="write the multi-repo workspace template"
    )
    x.add_argument(
        "--detect", action="store_true", help="with --json: print what init detects, write nothing"
    )
    x.add_argument("--json", action="store_true", help="with --detect: print JSON")
    x.set_defaults(f=cmd_init, needs_config=False)

    x = sub.add_parser("plan", help="turn a request or a spec into tickets")
    _arg(x, "none", "text", nargs="?", default="", help="the request in plain words")
    _arg(x, "path", "--file", help="read the request from FILE")
    _arg(x, "repos", "--repo", help="repo to plan in (default: the system repo)")
    _arg(
        x,
        "path",
        "--spec",
        help="spec folder in the repo: a Spec Kit feature (specs/003-name) "
        "or an OpenSpec change (openspec/changes/name)",
    )
    _arg(
        x,
        "changes",
        "--change",
        help="OpenSpec change name; short for --spec openspec/changes/NAME",
    )
    x.set_defaults(f=cmd_plan)

    x = sub.add_parser(
        "spec-constitution", help="print a Spec Kit constitution that points to AGENTS.md and ADRs"
    )
    _arg(x, "repos", "--repo", help="repo to write the constitution for (default: the system repo)")
    x.set_defaults(f=cmd_spec_constitution)

    x = sub.add_parser(
        "spec-context",
        help="print the agent context of a repo: a Spec Kit constitution or OpenSpec config.yaml",
    )
    _arg(x, "repos", "--repo", help="repo to print the context for (default: the system repo)")
    _arg(
        x,
        "none",
        "--format",
        required=True,
        choices=["speckit", "openspec"],
        help="speckit: the constitution; openspec: the text of openspec/config.yaml",
    )
    x.add_argument(
        "--write",
        action="store_true",
        help="merge the openspec context into openspec/config.yaml of the repo; no commit",
    )
    x.add_argument(
        "--force", action="store_true", help="with --write, replace an existing context and rules"
    )
    x.set_defaults(f=cmd_spec_context)

    x = sub.add_parser("run", help="dispatch ready tickets to agents")
    x.add_argument("--once", action="store_true", help="run one pass, then stop")
    _arg(x, "none", "--max", type=int, help="stop after N tickets")
    x.set_defaults(f=cmd_run)

    x = sub.add_parser("ask", help="ask a question that blocks a ticket")
    add_ask_args(x)
    x.set_defaults(f=cmd_ask)

    x = sub.add_parser("backlog", help="file an out-of-scope finding as a backlog ticket")
    add_backlog_args(x)
    x.set_defaults(f=cmd_backlog)

    x = sub.add_parser("ids", help="reserve the next free ids of a prefix such as ADR-, REQ-")
    add_ids_args(x)
    _arg(x, "repos", "--repo", help="repo to reserve in (default: the only repo)")
    x.set_defaults(f=cmd_ids)

    x = sub.add_parser("questions", help="list open questions for a human")
    x.add_argument("--all", action="store_true", help="include questions for opus and system")
    x.add_argument(
        "--triaged",
        action="store_true",
        help="list questions answered without you (triaged or repeated), newest first",
    )
    x.set_defaults(f=cmd_questions)

    x = sub.add_parser("answer", help="answer an open question")
    _arg(x, "questions", "qid", help="question id")
    _arg(x, "none", "answer", help="the answer text or option key")
    _arg(x, "none", "--note", help="a note kept with the answer")
    x.add_argument(
        "--general", action="store_true", help="also record the answer as a general decision"
    )
    x.set_defaults(f=cmd_answer)

    sub.add_parser("pending", help="list tickets waiting for approval").set_defaults(f=cmd_pending)
    x = sub.add_parser(
        "approve",
        help="record approvals; orch run merges the approved tickets",
        description=(
            "Tab completion offers ready-to-merge tickets (at most 20); other tickets, closed "
            "ones included, still work when typed."
        ),
    )
    _arg(x, "approve", "ids", nargs="+", help="ticket ids to approve")
    x.set_defaults(f=cmd_approve)
    sub.add_parser(
        "notify",
        help="send a notification for open human questions",
        description=(
            "Send a notification for open human questions using the configured notification "
            "channel. Use this to resend or check notifications on demand; orch run sends its "
            "own notifications as questions are filed."
        ),
    ).set_defaults(f=cmd_notify)
    x = sub.add_parser(
        "status", help="show the dispatcher's state, tickets in review and running steps"
    )
    x.add_argument(
        "--json",
        action="store_true",
        help="print the Jobs block as one JSON document, with a parked flag per job",
    )
    x.set_defaults(f=cmd_status)
    x = sub.add_parser(
        "queue", help="show which tickets orch run starts next and, with --all, why others wait"
    )
    _arg(x, "repos", "--repo", metavar="DB", help="only this repo")
    x.add_argument("--all", action="store_true", help="also list the tickets that wait, with why")
    x.add_argument("--json", action="store_true", help="print one JSON document")
    x.set_defaults(f=cmd_queue)
    x = sub.add_parser(
        "logs",
        help="list a ticket's journaled runs or print one run's log",
        description="Tab completion offers only tickets with journaled runs.",
    )
    _arg(x, "run-tickets", "ticket", help="ticket id")
    _arg(x, "repos", "--repo", help="repo of the ticket")
    g = x.add_mutually_exclusive_group()
    g.add_argument("--last", action="store_true", help="the ticket's last agent run")
    _arg(g, "none", "--run", type=int, metavar="N", help="the Nth agent run (1-based)")
    x.set_defaults(f=cmd_logs)
    x = sub.add_parser("metrics", help="sum the run journal per change, ticket, role, tool and day")
    _arg(
        x,
        "none",
        "--since",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="only runs since this day",
    )
    _arg(
        x,
        "none",
        "--host",
        metavar="HOST",
        help="only lines of this host id, or 'unknown' for lines without one",
    )
    _arg(
        x,
        "path",
        "--csv",
        type=Path,
        metavar="DIR",
        help="also write the tables as CSV files into DIR",
    )
    g = x.add_mutually_exclusive_group()
    g.add_argument(
        "--tests",
        action="store_true",
        help="print the slowest tests, files and groups and the full-gate trend instead",
    )
    g.add_argument(
        "--debt",
        action="store_true",
        help="print the debt per repo and detector (filed, reused, last measured and target)",
    )
    x.set_defaults(f=cmd_metrics)
    x = sub.add_parser(
        "unpause",
        help="end a provider pause early; without a provider, every pause and the dispatch pause",
    )
    _arg(x, "paused", "provider", nargs="?", help="provider to unpause (default: all)")
    x.set_defaults(f=cmd_unpause)
    x = sub.add_parser(
        "drain",
        help="start no new work and let the started work finish, until orch undrain",
    )
    _arg(x, "none", "--reason", metavar="TEXT", default="", help="why, shown by orch status")
    x.set_defaults(f=cmd_drain)
    x = sub.add_parser("undrain", help="end a drain: new work starts again")
    x.set_defaults(f=cmd_undrain)
    x = sub.add_parser(
        "pause",
        help="pause one provider, or with --all every new ticket, until orch unpause "
        "or the given end",
    )
    _arg(x, "providers", "provider", nargs="?", help="a provider of a configured tool")
    x.add_argument(
        "--all",
        action="store_true",
        dest="all_",
        help="hold every new ticket and agent run; merges continue",
    )
    g = x.add_mutually_exclusive_group()
    _arg(g, "none", "--for", dest="for_", metavar="DURATION", help="<n>m, <n>h or <n>d")
    _arg(g, "none", "--until", metavar="TIME", help="HH:MM or YYYY-MM-DDTHH:MM, local time")
    _arg(x, "none", "--reason", metavar="TEXT", default="", help="why, shown by orch status")
    x.set_defaults(f=cmd_pause, pause_usage=x.format_usage())
    for name, fn, text in (
        ("expedite", cmd_expedite, "run a ticket tree or an OpenSpec change first"),
        ("unexpedite", cmd_unexpedite, "remove an expedite mark"),
    ):
        offered = (
            "open root tickets that are not expedited"
            if name == "expedite"
            else "expedited tickets"
        )
        x = sub.add_parser(
            name,
            help=text,
            description=(
                f"Tab completion offers {offered} (at most 20); other tickets, closed ones "
                "included, still work when typed."
                + (
                    " An expedited candidate's change ticket is expedited too."
                    if name == "expedite"
                    else ""
                )
            ),
        )
        g = x.add_mutually_exclusive_group(required=True)
        _arg(g, f"{name}-tickets", "ticket", nargs="?", help="root ticket id")
        _arg(g, "changes", "--change", metavar="NAME", help="OpenSpec change name")
        _arg(x, "repos", "--repo", help="repo of the ticket or change")
        x.set_defaults(f=fn)
    x = sub.add_parser(
        "candidates", help="rank and batch open OpenSpec candidates, apply accepted proposals"
    )
    x.add_argument("--json", action="store_true", help="print the ranking as one JSON object")
    cs = x.add_subparsers(
        dest="action", required=False, metavar="ACTION", help="without one: show the ranking"
    )
    cs.add_parser("rank", help="create a ranking ticket unless one is open")
    y = cs.add_parser("accept", help="apply the shown rows with these numbers, or all of them")
    _arg(
        y,
        "candidate-rows",
        "items",
        nargs="+",
        metavar="N|all",
        help="row numbers from orch candidates",
    )
    y = cs.add_parser(
        "pin",
        help="put the batches of these candidates first",
        description=(
            "Tab completion offers open `openspec-candidate` tickets (at most 20); other "
            "tickets, closed ones included, still work when typed."
        ),
    )
    _arg(
        y,
        "candidates",
        "names",
        nargs="*",
        metavar="CANDIDATE",
        help="open candidate ids, in order (batch names work for now, deprecated)",
    )
    y.add_argument("--clear", action="store_true", help="remove all pins")
    x.set_defaults(f=cmd_candidates)
    x = sub.add_parser("decisions", help="import, list, accept and retire decision records")
    ds = x.add_subparsers(
        dest="action", required=True, metavar="ACTION", help="what to do with decision records"
    )
    for name, help_text in (
        ("import", "import a decision log or ADR folder"),
        ("list", "list registered decision records and their states"),
        ("accept", "vouch for existing decision records"),
        ("retire", "take registered decision records out of the prompt"),
    ):
        y = ds.add_parser(
            name,
            help=help_text,
            description=(
                "Tab completion offers unregistered decision records (at most 20); other "
                "tickets, closed ones included, still work when typed."
                if name == "accept"
                else None
            ),
        )
        _arg(y, "repos", "--repo", required=True, metavar="DB", help="the repo database")
        if name == "import":
            _arg(y, "path", "path", help="decision log file or ADR folder")
            y.add_argument("--dry-run", action="store_true", help="show entries without writing")
            _arg(
                y,
                "none",
                "--only",
                action="append",
                default=[],
                metavar="KEY",
                help="import this key",
            )
        elif name == "accept":
            _arg(
                y, "decisions", "ids", nargs="+", metavar="ID", help="existing decision record ids"
            )
        elif name == "retire":
            _arg(y, "none", "ids", nargs="+", metavar="ID", help="registered decision record ids")
            _arg(y, "none", "--by", metavar="ID", help="the decision record that replaces them")
            _arg(y, "none", "--reason", required=True, help="why the records are retired")
    x.set_defaults(f=cmd_decisions)
    x = sub.add_parser("pipeline", help="show and control the change pipeline of each repo")
    x.add_argument("--json", action="store_true", help="print the pipelines as one JSON object")
    ps = x.add_subparsers(
        dest="action", required=False, metavar="ACTION", help="without one: show the pipelines"
    )
    for name, text in (
        ("start", "start a run at propose, or choose the batch of the run before it"),
        ("pause", "stop the pipeline before its next step"),
        ("resume", "continue a paused or held pipeline"),
        ("skip", "pass the current step without running it"),
    ):
        y = ps.add_parser(name, help=text)
        if name == "start":
            _arg(y, "batches", "batch", metavar="BATCH", help="a batch name of orch candidates")
        if name == "skip":
            _arg(y, "steps", "step", metavar="STEP", help="the current step of the run")
        _arg(
            y,
            "repos",
            "--repo",
            metavar="DB",
            help="the repo (default: the only one with a pipeline)",
        )
    x.set_defaults(f=cmd_pipeline)
    x = sub.add_parser("release", help="show and control the release pipeline of each repo")
    x.add_argument("--json", action="store_true", help="print the release pipelines as JSON")
    _arg(x, "repos", "--repo", metavar="DB", help="the repo (default: all with a release table)")
    ps = x.add_subparsers(
        dest="action", required=False, metavar="ACTION", help="without one: show the pipelines"
    )
    for name, text in (
        ("start", "ask for a release run (the source is orch release start)"),
        ("pause", "stop the release pipeline before its next step"),
        ("resume", "continue a paused or held release pipeline"),
        ("skip", "pass the current step of the release run without running it"),
        ("after", "flag a ticket so a release starts after it merges, or remove the flag"),
    ):
        y = ps.add_parser(name, help=text, description=text)
        if name == "skip":
            _arg(y, "steps", "step", metavar="STEP", help="the current step of the run")
        if name == "after":
            _arg(y, "none", "id", metavar="ID", help="the open ticket to flag")
            y.add_argument(
                "--off", action="store_true", help="remove the flag instead of setting it"
            )
        _arg(
            y,
            "repos",
            "--repo",
            metavar="DB",
            default=argparse.SUPPRESS,
            help="the repo (default: the only one with a release table)",
        )
    x.set_defaults(f=cmd_release)
    x = sub.add_parser("secret", help="store and check the secrets orch.toml refers to")
    ps = x.add_subparsers(
        dest="action", required=True, metavar="ACTION", help="what to do with the secret"
    )
    y = ps.add_parser("set", help="store a secret in the keyring (value from stdin or a prompt)")
    _arg(y, "secrets", "name", metavar="NAME", help="the secret name")
    y = ps.add_parser("check", help="show where each secret resolves from, never its value")
    _arg(
        y,
        "secrets",
        "names",
        nargs="*",
        metavar="NAME",
        help="secret names (default: those orch.toml uses)",
    )
    ps.add_parser("list", help="list the secret references of orch.toml and their sources")
    y = ps.add_parser("rm", help="remove a secret from the keyring")
    _arg(y, "secrets", "name", metavar="NAME", help="the secret name")
    x.set_defaults(f=cmd_secret)
    x = sub.add_parser("doctor", help="check this host, the configuration and the tools")
    x.add_argument("--gate", action="store_true", help="also run each repo's gate setup probe")
    x.add_argument("--live", action="store_true", help="also run each agent tool once (uses quota)")
    x.add_argument("--list", action="store_true", help="list the checks and exit")
    _arg(x, "checks", "--only", metavar="NAME", help="run only the check NAME")
    x.set_defaults(f=cmd_doctor, needs_config=False)
    x = sub.add_parser("gate", help="replay a stage's gate for a ticket or branch")
    gs = x.add_subparsers(
        dest="action", required=True, metavar="ACTION", help="what to do with a gate"
    )
    y = gs.add_parser(
        "run",
        help="run the gate orch would run, and move nothing",
        description="Run the gate orch would run for a stage, in the ticket's worktree or a "
        "temporary detached worktree of the branch. It writes no state, journal line, ticket "
        "change or ref. A remote backend runs only when named with --backend. Exit code: 0 "
        "passed, 1 failed, 2 env, timeout or unavailable.",
    )
    _arg(y, "none", "target", metavar="TICKET|BRANCH", help="a ticket id or a branch name")
    y.add_argument(
        "--stage",
        required=True,
        choices=GATE_STAGES_REPLAY,
        help="the gate stage to replay",
    )
    _arg(
        y,
        "backends",
        "--backend",
        action="append",
        metavar="NAME",
        help="run this gate backend instead of the stage's own; repeat to compare",
    )
    _arg(y, "repos", "--repo", metavar="DB", help="the repo of a branch (default: the only one)")
    y.set_defaults(f=cmd_gate_run)
    x = sub.add_parser("completion", help="print a shell completion script")
    x.add_argument(
        "shell", choices=["bash", "zsh", "fish"], help="the shell to print the script for"
    )
    x.set_defaults(f=cmd_completion, needs_config=False)
    x = sub.add_parser("skills", help="list or install the agent skills")
    ks = x.add_subparsers(dest="action", required=True, metavar="ACTION", help="what to do")
    ks.add_parser("list", help="list the resolved skills with source and description")
    y = ks.add_parser("install", help="write the skills into .claude/skills and .agents/skills")
    y.add_argument("--target", choices=["claude", "agents", "all"], default="all")
    _arg(y, "path", "--dir", default=".", metavar="D", help="directory to install into")
    y.add_argument("--force", action="store_true", help="overwrite differing files")
    y.add_argument("--check", action="store_true", help="write nothing; exit 1 if stale")
    x.set_defaults(f=cmd_skills, needs_config=False)
    x = sub.add_parser("prompts", help="list bundled prompts or copy them for customisation")
    _arg(
        x,
        "prompts",
        "--copy",
        nargs="+",
        metavar="NAME|all",
        help="copy these prompts (or all) into the workspace for customisation",
    )
    ps = x.add_subparsers(
        dest="action", required=False, metavar="ACTION", help="without one: list or copy"
    )
    y = ps.add_parser(
        "show",
        help="print the prompt a role or ticket gets, part by part",
        description=(
            "Tab completion offers open tickets with a `role:` label (at most 20); other "
            "tickets, closed ones and tickets beyond the bound included, still work when typed."
        ),
    )
    _arg(y, "roles", "role", nargs="?", metavar="ROLE", help="a role of orch.toml [roles]")
    _arg(y, "repos", "--repo", metavar="DB", help="the repo (default: the only one of the level)")
    _arg(
        y,
        "prompt-tickets",
        "--ticket",
        metavar="ID",
        help="show the next-run prompt of this ticket",
    )
    _arg(
        y,
        "none",
        "--tool",
        metavar="T",
        help="fit to the budget of this tool of the role (default: the ticket's last tool, "
        "else the role's first)",
    )
    y.add_argument("--json", action="store_true", help="print the parts as one JSON object")
    x.set_defaults(f=cmd_prompts)

    x = sub.add_parser("config", help="show the effective configuration with its provenance")
    cs = x.add_subparsers(dest="action", required=True, metavar="ACTION", help="what to do")
    y = cs.add_parser(
        "show",
        help="print each effective key with the scope, file and line that set it",
        description=(
            "Read-only: takes no lock, writes no state, Beads, git, snapshot or hook, and runs "
            "beside `orch run`. --ticket reads the ticket with bd show and the branch with "
            "read-only git."
        ),
    )
    _arg(
        y, "repos", "--repo", metavar="DB", help="only this repo below repos.* (default: the only)"
    )
    _arg(y, "roles", "--role", metavar="ROLE", help="only this role and its tools")
    _arg(y, "none", "--path", metavar="P", help="add the gate rules and command for this path")
    _arg(
        y,
        "prompt-tickets",
        "--ticket",
        metavar="ID",
        help="take repo, role and changed paths from this ticket",
    )
    _arg(y, "config-keys", "--key", metavar="K", help="only this key and the keys below it")
    y.add_argument("--diff", action="store_true", help="only keys that differ from the default")
    y.add_argument("--json", action="store_true", help="print one JSON object")
    x.set_defaults(f=cmd_config, skip_plugins=True)  # reads only; no hook event

    x = sub.add_parser(
        "graph",
        help="print the live tickets, changes and reviews as instances of the flow",
        description=(
            "Read-only: takes no lock, writes no state, journal or file, runs only bd list, "
            "show and ready, starts no agent. Without a selection it shows the open work and "
            "the tickets in review or waiting for approval of every repo."
        ),
    )
    g = x.add_mutually_exclusive_group()
    _arg(g, "none", "ticket", nargs="?", metavar="TICKET", help="only this ticket and its tree")
    _arg(g, "changes", "--change", metavar="NAME", help="only the tickets of this change")
    _arg(
        x,
        "none",
        "--format",
        choices=["text", "mermaid", "dot", "bpmn", "json"],
        default="text",
        help="output format (default: text)",
    )
    x.set_defaults(f=cmd_graph, skip_plugins=True)  # reads only; no hook event (ADR-0085)
    x = sub.add_parser("flow", help="print orch's built-in flow of tickets, changes and pipeline")
    fs = x.add_subparsers(dest="action", required=True, metavar="ACTION", help="what to do")
    y = fs.add_parser(
        "show",
        help="print the flow as text, Mermaid, DOT, BPMN or JSON",
        description=(
            "Read-only: reads orch.toml only, takes no lock, reads no state and starts no "
            "process. Without --level every level prints: pipeline, change, ticket, review, "
            "archive."
        ),
    )
    _arg(y, "repos", "--repo", metavar="DB", help="the repo (default: the system repo)")
    _arg(
        y,
        "none",
        "--level",
        choices=["pipeline", "change", "ticket", "review", "archive"],
        help="print only this level (default: all five)",
    )
    _arg(
        y,
        "none",
        "--format",
        choices=["text", "mermaid", "dot", "bpmn", "json"],
        default="text",
        help="output format (default: text)",
    )
    y = fs.add_parser(
        "drift",
        help="group the recorded flow drift by signature",
        description=(
            "Read-only: reads the run journal only, takes no lock, reads no state and starts "
            "no process. Exits 1 when drift is recorded, 0 when none, 2 for an unknown repo."
        ),
    )
    _arg(y, "repos", "--repo", metavar="DB", help="only this repo (default: all repos)")
    _arg(
        y,
        "none",
        "--format",
        choices=["text", "json"],
        default="text",
        help="output format (default: text)",
    )
    x.set_defaults(f=cmd_flow, skip_plugins=True)  # reads orch.toml only (ADR-0080)

    def set_subcommand_descriptions(parser: argparse.ArgumentParser) -> None:
        for action in parser._actions:
            if not isinstance(action, argparse._SubParsersAction):
                continue
            help_by_name = {choice.dest: choice.help for choice in action._choices_actions}
            for name, child in action.choices.items():
                if child.description is None:
                    description = help_by_name.get(name)
                    if isinstance(description, str) and description.strip():
                        child.description = description
                set_subcommand_descriptions(child)

    set_subcommand_descriptions(p)
    return p


def _argcomplete():
    """The argcomplete module, or None without the `completion` extra (ADR-0077 D1)."""
    try:
        import argcomplete
        import argcomplete.completers
    except ImportError:
        return None
    return argcomplete


def _unknown_subcommand(parser: argparse.ArgumentParser, line: str) -> bool:
    """True when a word before the cursor names no subcommand of the command reached so far.

    argcomplete cannot parse an invalid choice and falls back to the top-level commands, so
    `orch accept <TAB>` would offer `--help --config ... candidates ...` (beads-orch-zj9a).
    The words are split the way argcomplete splits them (quotes kept, the word under the
    cursor left out), so a quoted option value with spaces stays one word.
    """
    from argcomplete.lexers import split_line  # lazy: only with the `completion` extra

    words = split_line(line)[3]
    current, i = parser, 1
    while i < len(words):
        word = words[i]
        i += 1
        if word.startswith("-"):
            action = next((a for a in current._actions if word in a.option_strings), None)
            if action is not None and action.nargs != 0 and "=" not in word:
                i += 1  # the option's value
            continue
        subparsers = next(
            (a for a in current._actions if isinstance(a, argparse._SubParsersAction)), None
        )
        if subparsers is None:
            return False  # positional arguments: nothing to check
        if word not in subparsers.choices:
            return True
        current = subparsers.choices[word]
    return False


def _complete_on_tab(parser: argparse.ArgumentParser) -> None:
    """Answer a Tab (`_ARGCOMPLETE` set); without the extra exit 1 and write nothing."""
    argcomplete = _argcomplete()
    if argcomplete is None:
        raise SystemExit(1)
    line = os.environ.get("COMP_LINE", "")
    try:
        line = line[: int(os.environ["COMP_POINT"])]
    except (KeyError, ValueError):
        pass
    if _unknown_subcommand(parser, line):
        raise SystemExit(0)  # no candidates: the shell offers nothing
    argcomplete.autocomplete(
        parser,
        default_completer=argcomplete.completers.FilesCompleter(),
        always_complete_options="long",
        exclude=sorted(HIDDEN_COMMANDS),
    )


def cmd_completion(a):
    argcomplete = _argcomplete()
    if argcomplete is None:
        print(COMPLETION_HINT, file=sys.stderr)
        return 1
    print(
        argcomplete.shellcode(
            ["orch"], shell=a.shell, complete_arguments=["-o", "nospace"], argcomplete_script="orch"
        ),
        end="",
    )


def _complete_word(values) -> list[str]:
    """Keep only validated words, from every source and every cache (ADR-0077 Decision 5)."""
    return [v for v in values if isinstance(v, str) and _COMPLETION_VALUE.fullmatch(v)]


def _complete_title(text) -> str:
    """A description for zsh and fish: one printable line of at most 80 characters."""
    if not isinstance(text, str):
        return ""
    text = re.sub(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|.)?", "", text)
    text = re.sub(r"[\n\r\t\v\f]", " ", text)
    text = "".join(c for c in text if c.isprintable())
    text = re.sub(r" {2,}", " ", text).strip()
    if len(text) > COMPLETE_MAX_TITLE:
        text = text[: COMPLETE_MAX_TITLE - 1].rstrip() + "…"
    return text


def _complete_titled(titles) -> dict[str, str]:
    """Validated ids with cleaned descriptions; an empty description keeps the id."""
    if not isinstance(titles, dict):
        return {}
    return {i: _complete_title(t) for i, t in titles.items() if _complete_word([i])}


def _cache_read(kind: str, repo: str | None = None) -> dict[str, str] | None:
    """The cached ids of `kind` with their titles when the cache is valid and fresh, else None."""
    path = C.data / f"completion-{kind}.json"
    try:
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > COMPLETE_CACHE_MAX_BYTES:
            return None
        with os.fdopen(fd, "rb", closefd=False) as f:
            d = json.loads(f.read(COMPLETE_CACHE_MAX_BYTES + 1))
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)
    if not isinstance(d, dict) or d.get("v") != 1 or d.get("config") != str(C.path):
        return None
    if d.get("repo") != repo:
        return None
    t, ids = d.get("time"), d.get("ids")
    if isinstance(t, bool) or not isinstance(t, (int, float)):
        return None
    if not 0 <= time.time() - t < COMPLETE_CACHE_TTL:
        return None
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        return None
    titles = d.get("titles")
    titles = titles if isinstance(titles, dict) else {}
    return _complete_titled({i: titles.get(i) for i in ids})


def _cache_write(kind: str, ids: dict[str, str], repo: str | None = None) -> None:
    """Write the cache atomically; only into an existing data directory; errors are ignored."""
    if not C.data.is_dir():
        return
    name = f"completion-{kind}.json"
    body = {
        "v": 1,
        "config": str(C.path),
        "repo": repo,
        "time": time.time(),
        "ids": list(ids)[:COMPLETE_CACHE_MAX_IDS],
        "titles": {i: ids[i] for i in list(ids)[:COMPLETE_CACHE_MAX_IDS] if ids[i]},
    }
    try:
        util.atomic_write(C.data / name, json.dumps(body), mode=0o600)
    except OSError:
        pass


def _complete_dbs(parsed_args) -> list[str]:
    """The repos a ticket completion reads: the typed `--repo` when configured, else all."""
    repo = getattr(parsed_args, "repo", None)
    if repo is None:
        return all_dbs()
    return [repo] if repo in C.repos else []


def _bd_ids(kind: str, parsed_args, rows_of, limit: int = COMPLETE_CACHE_MAX_IDS) -> dict[str, str]:
    """Ids of `kind` with titles from one cached `bd list` per repo: `rows_of(db)` gives
    (priority, id, title)."""
    repo = getattr(parsed_args, "repo", None)
    cached = _cache_read(kind, repo)
    if cached is not None:
        return dict(list(cached.items())[:limit])
    rows: list[tuple[int, str, str | None]] = []
    for db in _complete_dbs(parsed_args):
        rows += rows_of(db)
    out = _complete_titled({i: t for _, i, t in sorted(rows, key=lambda r: r[:2])})
    out = dict(list(out.items())[:COMPLETE_CACHE_MAX_IDS])
    _cache_write(kind, out, repo)
    return dict(list(out.items())[:limit])


def _priority(x) -> int:
    p = x.get("priority")
    return p if isinstance(p, int) and not isinstance(p, bool) else 4


def _completer(needs_config: bool = True, with_args: bool = False):
    """A completer of `kind`: loads the config without plugins, honours a typed `--config`,
    returns validated words and `{}` on any error; it writes nothing to stderr (REQ-125 c)."""

    def wrap(values):
        def completer(prefix="", parsed_args=None, **_kwargs):
            try:
                with (
                    contextlib.redirect_stdout(io.StringIO()),
                    contextlib.redirect_stderr(io.StringIO()),
                ):
                    if needs_config:
                        C.load(find_config(getattr(parsed_args, "config", None)))
                    found = values(parsed_args) if with_args else values()
                    if isinstance(found, dict):
                        return _complete_titled(found)
                    return _complete_word(found)
            except (Exception, SystemExit):  # noqa: BLE001 - never fail a completion
                return {}

        completer.__name__ = values.__name__
        return completer

    return wrap


@_completer()
def _complete_questions() -> dict[str, str]:
    return {q.id: q.question for q in question_repo().questions() if not q.answer}


@_completer()
def _complete_approve() -> dict[str, str]:
    cached = _cache_read("approve")
    if cached is None:
        cached = _complete_titled(
            {
                x["id"]: x.get("title")
                for db in all_dbs()
                for x in open_issues(db)
                if has_label(db, x, "ready-to-merge")
            }
        )
        cached = dict(list(cached.items())[:COMPLETE_CACHE_MAX_IDS])
        _cache_write("approve", cached)
    return dict(list(cached.items())[:COMPLETE_MAX_TICKETS])


@_completer(with_args=True)
def _complete_prompt_tickets(parsed_args) -> dict[str, str]:
    return _bd_ids(
        "prompt-tickets",
        parsed_args,
        lambda db: [(_priority(x), x["id"], x.get("title")) for x in open_issues(db) if role_of(x)],
        limit=COMPLETE_MAX_TICKETS,
    )


@_completer(with_args=True)
def _complete_run_tickets(parsed_args) -> dict[str, str]:
    repos = set(_complete_dbs(parsed_args))
    last: dict[str, str] = {}
    for e in journal.read():
        t = e.get("ticket")
        when = e.get("end") or e.get("start")
        if e.get("type") == "agent" and isinstance(t, str) and isinstance(when, str):
            if e.get("repo") in repos and when >= last.get(t, ""):
                last[t] = when
    ids = sorted(last, key=lambda t: last[t], reverse=True)[:COMPLETE_MAX_TICKETS]
    repo = getattr(parsed_args, "repo", None)
    cached = _cache_read("run-tickets", repo)
    titles = cached if cached is not None else {}
    if cached is None:
        titles = {}
        repos_with_ids = {
            e["repo"]
            for e in journal.read()
            if e.get("ticket") in ids and isinstance(e.get("repo"), str)
        }
        for db in repos_with_ids & repos:
            try:
                rows = tracker(db).all()
                if not isinstance(rows, list):
                    continue
                titles.update(
                    {
                        row["id"]: row.get("title")
                        for row in rows
                        if isinstance(row, dict) and row.get("id") in ids
                    }
                )
            except Exception as exc:  # noqa: BLE001 - a failed repo still offers its journal ids
                util.log(f"completion could not read ticket titles from {db}: {exc}")
                continue
        titles = _complete_titled({i: titles.get(i) for i in ids})
        _cache_write("run-tickets", titles, repo)
    return _complete_titled({i: titles.get(i) for i in ids})


def _open_titles(parsed_args) -> dict[str, str | None]:
    """Titles of the open tickets of the repos a completion reads."""
    return {x["id"]: x.get("title") for db in _complete_dbs(parsed_args) for x in open_issues(db)}


def _expedited_tickets(parsed_args) -> list[dict]:
    repos = set(_complete_dbs(parsed_args))
    return [
        m
        for m in _marks(load_state())
        if isinstance(m, dict) and m.get("kind") == "ticket" and m.get("db") in repos
    ]


@_completer(with_args=True)
def _complete_expedite_tickets(parsed_args) -> dict[str, str]:
    marked = {m.get("id") for m in _expedited_tickets(parsed_args)}
    ids = _bd_ids(
        "expedite-tickets",
        parsed_args,
        lambda db: [
            (_priority(x), x["id"], x.get("title")) for x in open_issues(db) if "." not in x["id"]
        ],
    )
    return dict([(i, t) for i, t in ids.items() if i not in marked][:COMPLETE_MAX_TICKETS])


@_completer(with_args=True)
def _complete_unexpedite_tickets(parsed_args) -> dict[str, str | None]:
    marks = _expedited_tickets(parsed_args)
    ids = list(dict.fromkeys(m.get("id") for m in reversed(marks)))[:COMPLETE_MAX_TICKETS]
    titles = _open_titles(parsed_args)
    return {i: titles.get(i) for i in ids}


@_completer(with_args=True)
def _complete_candidates(parsed_args) -> dict[str, str]:
    return _bd_ids(
        "candidates",
        parsed_args,
        lambda db: [
            (_priority(x), x["id"], x.get("title"))
            for x in open_issues(db)
            if candidates.is_candidate(x)
        ],
        limit=COMPLETE_MAX_TICKETS,
    )


def _candidate_row_label(r: core_candidates.Row) -> str:
    """The short action of a ranking row, as `orch candidates` names it."""
    item = r.item
    if r.key.startswith("batch:"):
        return f"batch {item.get('name')}"
    if r.key.startswith("bugs:"):
        return f"bug batch {item.get('name')}"
    if r.key.startswith("tr:"):
        return f"verdict {item.get('id')}: {item.get('verdict')}"
    return candidates._hk_text(item)


@_completer(with_args=True)
def _complete_candidate_rows(parsed_args) -> dict[str, str]:
    """Row numbers of the shown table `orch candidates` displayed, plus `all`; numbers already
    typed are left out. Numbers follow the shown binding, as `accept` resolves them, not the live
    ranking. Reads state only: no ticket is opened, no state is written."""
    if C.candidates["autonomy"] == 0:
        return {}  # accept refuses everything at autonomy 0
    s = load_state()
    e = ranking_repo(s).ranking()
    shown = e.shown
    if e.ticket is None or shown is None:
        return {}
    if shown.ticket != e.ticket or shown.at != e.at:
        return {}  # accept refuses a stale table
    typed = [t for t in (getattr(parsed_args, "items", None) or []) if isinstance(t, str)]
    if "all" in typed:
        return {}
    by_key = {r.key: r for r in candidates.rows(e, candidates._expedited(s))}
    keys = shown.keys
    if any(k not in by_key for k in keys):
        return {}  # accept refuses a table whose rows changed
    taken = {int(t) for t in typed if t.isascii() and t.isdigit()}
    out = {str(n): _candidate_row_label(by_key[k]) for n, k in enumerate(keys, 1) if n not in taken}
    if not typed:
        out["all"] = "every row shown"  # accept refuses all mixed with row numbers
    return out


@_completer(with_args=True)
def _complete_decisions(parsed_args) -> dict[str, str]:
    s = load_state()

    def rows_of(db: str) -> list[tuple[int, str, str | None]]:
        known = decisions.registry(s, db)
        rows = app_decisions.records(db).items()
        return [(0, r, row.get("title")) for r, row in rows if r not in known]

    return _bd_ids("decisions", parsed_args, rows_of, limit=COMPLETE_MAX_TICKETS)


@_completer()
def _complete_providers() -> list[str]:
    return sorted({strategies.provider_of(t) for t in C.tools})


@_completer()
def _complete_paused() -> list[str]:
    now = datetime.now(UTC)
    return [
        k
        for k, e in pause_entries(load_state(), now).items()
        if e["until"] is None or e["until"] > now
    ]


@_completer(needs_config=False)
def _complete_prompts() -> list[str]:
    names = sorted(
        p.name
        for p in resources.files("beads_orch").joinpath("prompts").iterdir()
        if p.name.endswith(".md")
    )
    return [*names, "all"]


@_completer()
def _complete_changes() -> list[str]:
    names: set[str] = set()
    for db in all_dbs():
        try:
            found = list((repo_path(db) / "openspec" / "changes").iterdir())
        except OSError:
            continue
        for d in found:
            try:
                if d.is_dir():
                    names.add(check_change_name(d.name))
            except (OSError, ValueError):
                pass
    return sorted(names)


@_completer()
def _complete_backends() -> list[str]:
    names = set(hooks.BUILTIN_GATE_BACKENDS)  # local data only: no plugin loading (ADR-0077)
    for db in all_dbs():
        for stage in C.repos[db].get("gate_backends", {}):
            names.update(C.stage_backends(db, stage))
    return sorted(names)


@_completer()
def _complete_repos() -> list[str]:
    return sorted(all_dbs())


@_completer()
def _complete_roles() -> list[str]:
    return sorted(C.roles)


@_completer(needs_config=False)
def _complete_config_keys() -> list[str]:
    from ...platform import confkeys

    return [k.path for k in confkeys.KEYS]


@_completer(needs_config=False)
def _complete_checks() -> list[str]:
    return [c.name for c in doctor.checks()]


@_completer()
def _complete_secrets() -> list[str]:
    return sorted({ref.name for _, ref in secrets.references(C.raw)})


@_completer()
def _complete_batches() -> list[str]:
    return [b["name"] for b in thaw(ranking_repo(load_state()).ranking().batches)]


@_completer(with_args=True)
def _complete_steps(parsed_args) -> list[str]:
    s = load_state()
    out: list[str] = []
    release = getattr(parsed_args, "cmd", None) == "release"
    for db in _complete_dbs(parsed_args):
        if release:
            e = _run_view(s, db, "release") if db in C.releases else None
        else:
            e = _run_view(s, db) if db in C.pipelines else None
        if e and e["state"] != "done" and e["index"] < len(e["steps"]):
            out.append(e["steps"][e["index"]])
    return list(dict.fromkeys(out))


_COMPLETERS = {
    "questions": _complete_questions,
    "approve": _complete_approve,
    "prompt-tickets": _complete_prompt_tickets,
    "run-tickets": _complete_run_tickets,
    "expedite-tickets": _complete_expedite_tickets,
    "unexpedite-tickets": _complete_unexpedite_tickets,
    "candidates": _complete_candidates,
    "candidate-rows": _complete_candidate_rows,
    "decisions": _complete_decisions,
    "providers": _complete_providers,
    "paused": _complete_paused,
    "prompts": _complete_prompts,
    "changes": _complete_changes,
    "repos": _complete_repos,
    "backends": _complete_backends,
    "roles": _complete_roles,
    "config-keys": _complete_config_keys,
    "checks": _complete_checks,
    "secrets": _complete_secrets,
    "batches": _complete_batches,
    "steps": _complete_steps,
}
