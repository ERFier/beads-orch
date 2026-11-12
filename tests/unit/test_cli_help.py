"""Every public subcommand and argument of `orch` has a help text (ADR-0023 Decision 6)."""

from __future__ import annotations

import argparse
from collections.abc import Iterable

import pytest

from beads_orch.app.cli import parser as cli_parser
from beads_orch.app.cli.common import DESCRIPTION, HIDDEN_COMMANDS
from beads_orch.app.cli.parser import build_parser


@pytest.fixture(autouse=True)
def wide_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """argparse wraps help at the terminal width; pin it so the checks do not depend on COLUMNS."""
    monkeypatch.setenv("COLUMNS", "200")


def subparsers_action(parser: argparse.ArgumentParser) -> argparse._SubParsersAction:
    return next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))


def blank(text: object) -> bool:
    return not isinstance(text, str) or not text.strip() or text == argparse.SUPPRESS


def missing_help(parser: argparse.ArgumentParser) -> list[str]:
    """Messages such as `orch approve: ids has no help` for each gap."""
    out: list[str] = []
    for a in parser._actions:
        if isinstance(a, (argparse._HelpAction, argparse._SubParsersAction)):
            continue
        if blank(a.help):
            out.append(f"orch: {a.option_strings[0] if a.option_strings else a.dest} has no help")
    sub = subparsers_action(parser)
    rows = {c.dest: c.help for c in sub._choices_actions}
    for name, child in sub.choices.items():
        if name in HIDDEN_COMMANDS:
            continue
        if blank(rows.get(name)):
            out.append(f"orch {name}: subcommand has no help")
        for a in child._actions:
            if isinstance(a, argparse._HelpAction):
                continue
            if blank(a.help):
                label = a.option_strings[0] if a.option_strings else a.dest
                out.append(f"orch {name}: {label} has no help")
    return out


def test_every_command_and_argument_has_help():
    parser = build_parser()
    assert missing_help(parser) == []

    def check_descriptions(parent: argparse.ArgumentParser, path: str = "orch") -> None:
        for action in parent._actions:
            if not isinstance(action, argparse._SubParsersAction):
                continue
            for name, child in action.choices.items():
                if name in HIDDEN_COMMANDS:
                    continue
                assert not blank(child.description), f"{path} {name}: subcommand has no description"
                check_descriptions(child, f"{path} {name}")

    check_descriptions(parser)


def test_option_without_help_is_named():
    p = build_parser()
    subparsers_action(p).choices["approve"].add_argument("--x")
    assert missing_help(p) == ["orch approve: --x has no help"]


def test_positional_without_help_is_named():
    p = build_parser()
    subparsers_action(p).choices["approve"].add_argument("extra")
    assert missing_help(p) == ["orch approve: extra has no help"]


def test_subcommand_without_help_is_reported():
    p = build_parser()
    subparsers_action(p).add_parser("newcmd")
    assert missing_help(p) == ["orch newcmd: subcommand has no help"]


def test_top_level_option_without_help_is_reported():
    p = build_parser()
    p.add_argument("--top")
    assert missing_help(p) == ["orch: --top has no help"]


def test_suppressed_help_counts_as_missing():
    p = build_parser()
    subparsers_action(p).choices["run"].add_argument("--y", help=argparse.SUPPRESS)
    assert missing_help(p) == ["orch run: --y has no help"]


def test_help_output_has_description_and_flow():
    parser = build_parser()
    text = parser.format_help()
    assert DESCRIPTION.split(";")[0] in text.replace("\n", " ")
    assert "usual flow:" in text
    for name in ("plan", "run", "approve", "status"):
        assert name in text
    assert "record approvals of reviewed work" in text
    assert "record approvals; orch run merges the approved tickets" == next(
        action.help
        for action in subparsers_action(parser)._choices_actions
        if action.dest == "approve"
    )
    assert "==SUPPRESS==" not in text


def test_notify_help_explains_notification_use():
    notify = subparsers_action(build_parser()).choices["notify"]
    assert notify.description is not None
    assert "configured notification channel" in notify.description
    assert "orch run" in notify.description


def test_no_hidden_command_exists_and_hidden_names_are_excluded():
    p = build_parser()
    sub = subparsers_action(p)
    assert HIDDEN_COMMANDS == frozenset()
    assert "__complete" not in sub.choices
    assert set(sub.choices) == {c.dest for c in sub._choices_actions}
    assert missing_help(p) == []
    text = p.format_help()
    assert not any(name in text for name in HIDDEN_COMMANDS)
    assert "==SUPPRESS==" not in text


def test_help_lists_doctor():
    assert "doctor" in [c.dest for c in subparsers_action(build_parser())._choices_actions]
    assert "doctor" in build_parser().format_help()


def test_candidates_command_and_actions_have_help():
    p = build_parser()
    sub = subparsers_action(p)
    assert "rank and batch open OpenSpec candidates" in p.format_help()
    cand = sub.choices["candidates"]
    actions = subparsers_action(cand)
    assert actions.required is False
    assert set(actions.choices) == {"rank", "accept", "pin"}
    assert "--json" in [o for a in cand._actions for o in a.option_strings]
    for name, child in actions.choices.items():
        row = {c.dest: c.help for c in actions._choices_actions}[name]
        assert not blank(row)
        assert [a.dest for a in child._actions if blank(a.help) and a.dest != "help"] == []


def test_pipeline_command_and_actions_have_help():
    p = build_parser()
    pipe = subparsers_action(p).choices["pipeline"]
    assert "show and control the change pipeline of each repo" in p.format_help()
    actions = subparsers_action(pipe)
    assert actions.required is False
    assert set(actions.choices) == {"start", "pause", "resume", "skip"}
    assert "--json" in [o for a in pipe._actions for o in a.option_strings]
    for name, child in actions.choices.items():
        row = {c.dest: c.help for c in actions._choices_actions}[name]
        assert not blank(row)
        assert [a.dest for a in child._actions if blank(a.help) and a.dest != "help"] == []
        assert "--repo" in [o for a in child._actions for o in a.option_strings]


def test_release_command_and_actions_have_help():
    p = build_parser()
    release = subparsers_action(p).choices["release"]
    assert "show and control the release pipeline of each repo" in p.format_help()
    actions = subparsers_action(release)
    assert actions.required is False
    assert set(actions.choices) == {"start", "pause", "resume", "skip", "after"}
    assert {"--json", "--repo"} <= {o for a in release._actions for o in a.option_strings}
    for name, child in actions.choices.items():
        row = {c.dest: c.help for c in actions._choices_actions}[name]
        assert not blank(row)
        assert [a.dest for a in child._actions if blank(a.help) and a.dest != "help"] == []
        assert "--repo" in [o for a in child._actions for o in a.option_strings]


def test_queue_command_and_options_have_help():
    queue = subparsers_action(build_parser()).choices["queue"]
    options = {o for a in queue._actions for o in a.option_strings}
    assert {"--repo", "--all", "--json"} <= options
    assert missing_help(build_parser()) == []


def test_prompts_show_action_and_options_have_help():
    prompts = subparsers_action(build_parser()).choices["prompts"]
    actions = next(a for a in prompts._actions if isinstance(a, argparse._SubParsersAction))
    assert not actions.required
    show = actions.choices["show"]
    assert not blank({c.dest: c.help for c in actions._choices_actions}["show"])
    assert {"--repo", "--ticket", "--json"} <= {o for a in show._actions for o in a.option_strings}
    assert [a.dest for a in show._actions if blank(a.help) and a.dest != "help"] == []


def test_gate_run_help_and_completion():
    gate = subparsers_action(build_parser()).choices["gate"]
    actions = next(a for a in gate._actions if isinstance(a, argparse._SubParsersAction))
    run = actions.choices["run"]
    assert not blank({c.dest: c.help for c in actions._choices_actions}["run"])
    assert not blank(run.description)
    assert [a.dest for a in run._actions if blank(a.help) and a.dest != "help"] == []
    assert {"--stage", "--backend"} <= {o for a in run._actions for o in a.option_strings}
    backend = next(a for a in run._actions if "--backend" in a.option_strings)
    assert backend.completer is cli_parser._COMPLETERS["backends"]  # type: ignore[attr-defined]


def test_req378_help_names_what_completion_leaves_out():
    parser = build_parser()
    commands: Iterable[tuple[tuple[str, ...], str]] = (
        (("prompts", "show"), "open tickets with a `role:` label"),
        (("expedite",), "open root tickets that are not expedited"),
        (("unexpedite",), "expedited tickets"),
        (("approve",), "ready-to-merge tickets"),
        (("candidates", "pin"), "open `openspec-candidate` tickets"),
        (("decisions", "accept"), "unregistered decision records"),
    )
    for path, offered in commands:
        command = parser
        for part in path:
            command = subparsers_action(command).choices[part]
        help_text = " ".join(command.format_help().split())
        assert offered in help_text
        assert "at most 20" in help_text
        assert "other tickets" in help_text
        assert "still work when typed" in help_text
        if path == ("prompts", "show"):
            assert "closed ones" in help_text
            assert "tickets beyond the bound" in help_text

    logs = " ".join(subparsers_action(parser).choices["logs"].format_help().split())
    assert "only tickets with journaled runs" in logs


def test_flow_show_action_and_options_have_help():
    flow = subparsers_action(build_parser()).choices["flow"]
    actions = next(a for a in flow._actions if isinstance(a, argparse._SubParsersAction))
    show = actions.choices["show"]
    assert not blank({c.dest: c.help for c in actions._choices_actions}["show"])
    assert {"--repo", "--level", "--format"} <= {o for a in show._actions for o in a.option_strings}
    assert [a.dest for a in show._actions if blank(a.help) and a.dest != "help"] == []
    fmt = next(a for a in show._actions if a.dest == "format")
    assert fmt.default == "text" and "bpmn" in fmt.choices


def test_graph_command_and_options_have_help():
    graph = subparsers_action(build_parser()).choices["graph"]
    options = {o for a in graph._actions for o in a.option_strings}
    assert {"--change", "--format"} <= options
    assert [a.dest for a in graph._actions if blank(a.help) and a.dest != "help"] == []
    fmt = next(a for a in graph._actions if a.dest == "format")
    assert fmt.default == "text" and "bpmn" in fmt.choices
    assert missing_help(build_parser()) == []
