"""Tests for gate and agent failure classifiers."""

from __future__ import annotations

import pytest

from beads_orch.core.failures import classify_agent, classify_gate


@pytest.mark.parametrize(
    "returncode,output,expected",
    [
        # exit status 126 / 127 → env regardless of output
        (126, "", "env"),
        (127, "anything", "env"),
        # bash "No such file" on the first line → env
        (1, "bash: line 1: /x/activate: No such file or directory\n", "env"),
        # bash "command not found" on the first line → env
        (1, "bash: python: command not found\n", "env"),
        # pytest failure output, no bash error line → code
        (1, "FAILED tests/test_foo.py::test_bar - AssertionError: assert 0\n", "code"),
        # REQ-6 case a: bash env error on the *second* line — first line is test output.
        # The anchored-first-line rule means we never scan beyond the first non-empty line.
        (
            1,
            "FAILED tests/test_foo.py::test_bar\nbash: line 1: /activate: No such file or directory\n",
            "code",
        ),
        # empty output → code
        (1, "", "code"),
        # success with no output → code
        (0, "", "code"),
        # Windows bash.exe form on the first line → env (\.exe is optional in the pattern)
        (1, "bash.exe: /x: No such file or directory\n", "env"),
        # blank first line skipped; bash error is the first *non-empty* line → env
        (1, "\nbash: line 1: /x: No such file or directory\n", "env"),
    ],
)
def test_classify_gate(returncode: int, output: str, expected: str) -> None:
    assert classify_gate(returncode, output) == expected


@pytest.mark.parametrize(
    "shell,output,expected",
    [
        ("/usr/bin/zsh", "zsh: line 1: x: command not found", "env"),
        ("/usr/bin/zsh", "ok\nzsh: line 1: x: command not found", "code"),
        ("bash.exe", "bash.exe: x: No such file or directory", "env"),
        ("bash.exe", "bash: x: No such file or directory", "env"),
        ("C:\\Git\\bin\\bash.exe", "bash.exe: x: No such file or directory", "env"),
        ("C:\\Git\\bin\\BASH.EXE", "BASH: x: Permission denied", "env"),
        ("/opt/b.sh", "bxsh: x: command not found", "code"),
        ("/opt/b.sh", "b.sh: x: command not found", "env"),
        ("/opt/.*", "anything: x: command not found", "code"),
    ],
)
def test_classify_gate_shell(shell: str, output: str, expected: str) -> None:
    assert classify_gate(1, output, shell=shell) == expected


@pytest.mark.parametrize("returncode", [0, 1])
def test_classify_gate_setup_failed(returncode: int) -> None:
    assert classify_gate(returncode, "", setup_failed=True) == "env"


@pytest.mark.parametrize(
    "exc,returncode,has_result,stderr,seconds,expected",
    [
        # OSError (e.g. executable not on PATH) → tool regardless of other fields
        (OSError("exec failed"), 1, False, "", 5.0, "tool"),
        # usage error pattern "unexpected argument", fast → tool
        (None, 1, False, "error: unexpected argument '--foo'", 5.0, "tool"),
        # same stderr but seconds >= 60 → agent (slow exit is not a tool failure)
        (None, 1, False, "error: unexpected argument '--foo'", 120.0, "agent"),
        # "unrecognized option" pattern → tool
        (None, 1, False, "unrecognized option '--bar'", 5.0, "tool"),
        # "unknown flag" pattern → tool
        (None, 1, False, "unknown flag: --baz", 5.0, "tool"),
        # "usage:" at start of line → tool
        (None, 1, False, "usage: bd <command> [options]", 5.0, "tool"),
        # non-usage stderr → agent
        (None, 1, False, "segmentation fault", 5.0, "agent"),
        # has_result=True: successful agent run with non-zero rc is ambiguous → agent
        (None, 1, True, "error: unexpected argument '--foo'", 5.0, "agent"),
        # returncode 0 → agent (no tool signal)
        (None, 0, True, "", 5.0, "agent"),
        # empty / ambiguous: no exc, rc 0, no result → agent
        (None, 0, False, "", 0.0, "unfinished"),
        # REQ-6 boundary: exactly 60 s is NOT < 60 → agent (verifies the strict < threshold)
        (None, 1, False, "error: unexpected argument '--foo'", 60.0, "agent"),
        # REQ-6: usage error on the *second* stderr line — first line is non-matching output.
        # The first-line rule prevents hostile agent output from steering classification.
        (None, 1, False, "agent output\nerror: unexpected argument '--foo'", 5.0, "agent"),
        # blank first stderr line skipped; usage error is the first *non-empty* line → tool
        (None, 1, False, "\nerror: unexpected argument '--foo'", 5.0, "tool"),
    ],
)
def test_classify_agent(
    exc: object,
    returncode: int,
    has_result: bool,
    stderr: str,
    seconds: float,
    expected: str,
) -> None:
    assert classify_agent(exc, returncode, has_result, stderr, seconds) == expected


class _Failure:
    def __init__(self, cls: str) -> None:
        self.cls = cls


_QUOTA = _Failure("quota")
_NETWORK = _Failure("network")
_USAGE = "error: unknown option '--x'"


@pytest.mark.parametrize(
    "args,kwargs,expected",
    [
        # step 1: a readable result wins over a matched line; OSError stays tool
        ((None, 0, True, "", 1.0), {"failure": _QUOTA}, "agent"),
        ((OSError("x"), 1, True, "", 1.0), {"failure": _QUOTA}, "tool"),
        # step 2: unreadable result file
        ((None, 1, False, "", 1.0), {"result_error": "bad", "failure": _QUOTA}, "protocol"),
        # step 3: strategy classes
        ((None, 1, False, "", 1.0), {"failure": _QUOTA}, "quota"),
        ((None, 1, False, "", 1.0), {"failure": _NETWORK}, "network"),
        # step 4: tool
        ((OSError("x"), 1, False, "", 1.0), {}, "tool"),
        ((None, 2, False, _USAGE, 5.0), {}, "tool"),
        ((None, 2, False, _USAGE, 120.0), {}, "agent"),
        # step 5: open question
        ((None, 0, False, "", 1.0), {"question_open": True}, "agent"),
        # step 6: unfinished
        ((None, 0, False, "", 1.0), {}, "unfinished"),
        ((None, 1, False, "", 1.0), {"timed_out": True, "worktree_changed": True}, "unfinished"),
        ((None, 0, False, "", 1.0), {"timed_out": True}, "agent"),
        # step 7: otherwise agent
        ((None, 1, False, "", 1.0), {}, "agent"),
    ],
)
def test_classify_agent_order(args: tuple, kwargs: dict, expected: str) -> None:
    assert classify_agent(*args, **kwargs) == expected
