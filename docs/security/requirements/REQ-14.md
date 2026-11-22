# REQ-14: (`orch-agent` ask/backlog and outside a run — *agent-confinement*)

- Class: security
- Risks: R-8, R-35, R-141, R-153, R-176, R-177
- Blocks release: yes

## Requirement

`agentcli` MUST load the config only from `ORCH_AGENT_CONFIG` and delegate to
`cli.cmd_ask`/`cmd_backlog` (argument lists to `bd`, no `shell=True`; `backlog` keeps its reuse of
an existing finding). With `ORCH_AGENT_CONFIG` unset or empty, every subcommand MUST exit non-zero
with a fixed message pointing to `orch ask`/`orch backlog` and make no `bd` call and write no file.
An unknown subcommand MUST exit non-zero listing `ask`, `backlog`, `ids`, `result` and change
nothing *(list amended by ADR-0051)*. *(Amended by ADR-0033, beads-orch-5x0p.2; the security part of
the planned REQ-195.)* (e) The question deferral in `cli.cmd_ask` (run by `orch-agent ask` in the
agent's process) MUST only read `state.json` (`load_state`), MUST NOT call `tstate` or `save_state`,
set a role or change a ticket beyond today's question ticket and dependency, and MUST write only the
question file it writes today (with `notify_deferred`). `state.questions_since_replan` MUST count an
absent or malformed `questions_at_replan` (not an `int`, a `bool`, negative) and a state read error
(`OSError`, `ValueError`) as 0 and MUST never raise. (f) *(Added by ADR-0051.)* `orch-agent ids`
MUST check the prefix (full match `[A-Z]{1,8}-?`) and `--count` (integer 1–20) before any git call
or state read; MUST take the repo only from `ORCH_DB` and exit 2 for one not in `C.repos`; MUST pass
the prefix to git only as the argument of `-e` in an argument list, refs only as full `refs/heads/…`
names and the configured paths only after `--`; MUST use from branch content only digit strings of
1–6 digits and MUST NOT print, log or pass on any branch text (git stderr only through
`one_line(clean(...))`); and MUST change in `state.json` only entries of the `ids` section, under
`state_lock()`, with no `tstate` call and no other section or ticket state changed. Without
`ORCH_AGENT_CONFIG` it writes nothing, as (a).

Offline:

Yes

## Security test cases

- (a) variable unset → `orch-agent ask --question q` and `orch-agent result --status done` exit
      non-zero with the message; fake `bd` call log empty, no `.orch-result.json`;
- (b) `orch-agent frobnicate` → non-zero, lists the four subcommands;
- (c) variable set → `backlog --from T --title="-x; rm -rf ~"` creates exactly one finding whose
      title is that literal string, a second identical call creates none;
- (d) called from a subdirectory of the worktree → works the same.
- (e) `tests/integration/test_req_question_replan.py`: three `orch-agent ask --answerer human` calls
      → `state.json` byte-identical, the ticket's role label unchanged; `tests/unit/test_state.py`:
      `questions_at_replan` absent, `"x"`, `-1`, `True`, `2.0` → counted as 0; an unreadable
      `state.json` → the question is still created, no exception.
- (f) `tests/unit/test_ids.py`, `tests/integration/test_ids.py`,
      `tests/integration/test_agentcli.py`, `tests/integration/test_req_agentcli.py`: prefixes
      `--open-files-in-pager=touch x`, `-e`, `REQ-;x` and count `21` → exit 2, `state.json`
      unchanged, no file `x`; a branch file with `REQ-1234567` and `\x1b[31mREQ-5` → output only
      `REQ-6`, no ESC on stdout or stderr; after a call, every top-level key of `state.json` but
      `ids` equals its value before; `ORCH_DB=nope` → exit 2, state unchanged; variable unset → exit
      2, no `state.json` write. A branch file with `\x1b[31mREQ-5` is counted, and allocation prints
      `REQ-6`; CSI sequences are permitted immediately before an id while ordinary ASCII word
      boundaries remain enforced (ADR-0051, amended by beads-orch-xz53).
