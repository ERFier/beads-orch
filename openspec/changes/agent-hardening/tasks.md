# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0007-agent-facing-command-and-environment.md`. It records design Decisions 1–4: the generated `orch-agent` wrapper, `ORCH_AGENT_CONFIG`, the scrubbed agent environment, and the refusal guard keyed on the config path. It also records that agents no longer receive `ORCH_CONFIG`. Verify: the ADR follows the format of ADR-0006 and names the rejected alternatives.

## 2. Fakes learn the bd commands the guards use

- [ ] 2.1 Teach both fake `bd`s (`tests/fakes/bd` and `tests/fakes/bd-go/main.go`) four things:
  - `update --assignee <a>` (empty clears) and `update --claim` (sets assignee `fake` and status `in_progress`);
  - `reopen <id>` (status `open`);
  - an `assignee` field in the JSON output;
  - `list --all` and `--label-any a,b`.

  Rebuild the binaries and update `SOURCE.sha256` as described in ADR-0005. Verify: new cases in `tests/test_fake_bd.py` pass against both fakes, and `tests/test_ci_integrity.py` passes.

## 3. Agent-facing command and environment

- [ ] 3.1 Add `src/beads_orch/agentcli.py` with the subcommands `ask` and `backlog`. They load the config from `ORCH_AGENT_CONFIG` and delegate to `cli.cmd_ask`/`cmd_backlog`. Outside an agent run, the command exits non-zero with the "only inside agent runs" message. Verify with unit tests for:
  - ask and backlog with the variable set;
  - an unknown subcommand;
  - a missing variable;
  - a call from a subdirectory.
- [ ] 3.2 Write the wrapper `<data_dir>/bin/orch-agent` (plus `orch-agent.cmd` on Windows) at the start of `orch run` (design Decision 1). Reject interpreter paths containing `'` (POSIX) or `"`/`%` (Windows) with a clear startup error. Verify with tests:
  - the wrapper exists after `orch run --once`;
  - running it with `--help` lists exactly `ask`, `backlog` and `result`;
  - a quote in a fake interpreter path is rejected.
- [ ] 3.3 Render `$ORCH` as `orch-agent`. Add the `scrub` mode to `util.sh` and use it in `run_agent` (design Decision 3): pass `ORCH_AGENT_CONFIG`, stop passing `ORCH_CONFIG`, and prepend `<data_dir>/bin` to `PATH`. Verify with tests:
  - a rendered worker prompt contains `orch-agent` and neither `sys.executable` nor `-m beads_orch`;
  - with `VIRTUAL_ENV` set and the interpreter's scripts directory on `PATH`, an agent that dumps its environment shows no `VIRTUAL_ENV`, `ORCH_CONFIG`, `PYTHONPATH` or scripts directory, and shows the other `PATH` entries in order.
- [ ] 3.4 Change the fake agent to call `orch-agent` from `PATH` instead of parsing `-m beads_orch` out of the prompt. Verify: `tests/test_flow.py` passes unchanged, including the ask/system and backlog flows.
- [ ] 3.5 Add the refusal guard to `cli.main` for `run`, `plan`, `approve`, `answer`, `notify` and `spec` (design Decision 4). Verify with tests:
  - with `ORCH_AGENT_CONFIG` pointing to the workspace's `orch.toml`, `orch approve x` and `orch run --once` exit 2 with the message and change no ticket;
  - `orch status` still works;
  - `orch run --once` in a second temp workspace runs normally.
- [ ] 3.6 Document the agent environment, `orch-agent` and the new value of `$ORCH` in `docs/extending.md` (placeholder table and a new "Agent environment" section). Also update the agent run and the security model in `docs/architecture.md`, and add a threat entry for agent access to the dispatcher in `docs/security/threat-model.md`. Add `changelog.d/+agent-hardening-orch-agent.changed.md` and `changelog.d/+agent-hardening-confinement.security.md`. Verify: the docs name every scrubbed variable and every refused command, and `towncrier build --draft --version 0.0.0` lists both fragments.

## 4. Leftover processes

- [ ] 4.1 Pass `ORCH_RUN_ID` to agent runs and add `util.end_leftovers` after every run in `run_agent`, including normal exits (design Decision 10). Verify with flow tests:
  - a fake agent that starts `setsid sleep 600` with its output redirected and then exits: afterwards the process is gone, and the log names its PID and command (Linux only; skipped elsewhere with a stated reason);
  - a fake agent that starts `sleep 600` in its own process group: it is gone on every platform;
  - a `sleep` the test itself started outside the run keeps running.
- [ ] 4.2 Document the cleanup and its platform limits in `docs/architecture.md` (agent run section), and add `changelog.d/+agent-hardening-leftovers.fixed.md`. Verify: the docs name the marker variable and the macOS and Windows limit, and `towncrier build --draft --version 0.0.0` lists the fragment.

## 5. Install check

- [ ] 5.1 Add `agents.install_fingerprint()` (design Decision 5). Verify with unit tests for each of the three install shapes, using a fake distribution object:
  - a changed `direct_url.json` changes the fingerprint;
  - a touched package file changes it for a non-editable install and not for an editable one;
  - a call costs under 50 ms on the repo's own package.
- [ ] 5.2 Compare the fingerprint around every agent run. Raise `InstallChanged` from `run_agent`, handle it in `loop.run`, and add the `fixed` fragment for the lost-dispatcher incident. Verify with a flow test: when a fake tool changes the fingerprint (the fingerprint function is monkeypatched to change after the run), the ticket ends `open` with `attempts == 0` and the log contains "installation changed during run of <ticket>"; `needs_human` was emitted, and `orch run` exits after that ticket.

## 6. Result command and invalid results

- [ ] 6.1 Add `orch-agent result` (design Decision 7). Verify with unit tests covering:
  - the options form;
  - stdin with role fields kept verbatim;
  - an invalid escape (exit non-zero, message with line, column and excerpt, no file written);
  - a non-object;
  - a missing `status`;
  - control characters from options round-tripping through `json.loads`;
  - a call from a subdirectory writing to the worktree top level.
- [ ] 6.2 Report invalid result files in `run_agent` through `meta["result_error"]`, and use it as the failure reason in `process_work`, `process_review` and `_process_meta`. Verify with a flow test: a fake agent that writes `{"status": "done", "summary": "a\x1fb"}` by hand gives a log line and history entry with `result file invalid:` and line and column, and no `agent run failed`; a hand-written valid file is still processed as done.
- [ ] 6.3 Change every bundled prompt that writes a result to use `$ORCH result <<'EOF' … EOF` with the unchanged JSON shape. Add the shared run rules (design Decision 9): run tests in the foreground, finish only after `$ORCH result` succeeded, never touch `$TICKET`'s status or labels unless told to, and never install outside the worktree. Change the fake agent to write through `orch-agent result`. Verify:
  - a test renders every bundled prompt that mentions `$RESULT_FILE` or `$ORCH result` and asserts that the run rules and `$ORCH result` are present;
  - the first lines and the spec headings of every prompt are unchanged;
  - `tests/test_flow.py` passes.
- [ ] 6.4 Add `changelog.d/+agent-hardening-result.fixed.md`, and describe `orch-agent result` in `docs/extending.md`. Verify: the docs example pipes a JSON object, and running it in a temp directory with the variable set writes the file.

## 7. Ticket lifecycle guard

- [ ] 7.1 Move `HOLD_LABELS` to `beads.py`. Add the snapshot and restore of status, assignee and orch-owned labels to `run_agent`, with `keep_role_labels` (design Decision 6). Report restores through `meta["restored"]` into the log and the ticket history. Verify with flow tests:
  - a fake agent that runs `bd close` and `bd update --claim` on its ticket and writes done ends `ready-to-merge` and open, with the assignee restored, and the log names the restored fields;
  - a fake agent that adds `ready-to-merge` has it removed;
  - the replan flow keeps its role swap;
  - a spec-delta run's close of another ticket stays.
- [ ] 7.2 Add `beads.closed_with_labels`, the closed `ready-to-merge` lines in `cmd_pending`, and the "Closed with unmerged work" block in `cmd_status` (design Decision 8). Verify with tests: a closed ticket labeled `ready-to-merge` appears in both outputs with the closed note; without such tickets, both outputs are byte-identical to before.
- [ ] 7.3 Document the guard in `docs/architecture.md` (agent run section) and `docs/agents/`, including the Beads session hook as the likely source, and add `changelog.d/+agent-hardening-lifecycle.fixed.md`. Verify: the docs list the guarded fields, the orch-owned labels and the replan exception.

## 8. Integration

- [ ] 8.1 Run the full gate `ruff check . && ruff format --check . && pytest` and loop `tests/test_flow.py` ten times. Verify: all green on every run.
- [ ] 8.2 Exercise the change by hand against a throwaway workspace with the fakes on `PATH` (no real agents, no real `bd`):
  - `orch run --once` writes the wrapper;
  - an agent's environment dump shows the scrubbed variables;
  - `orch approve` from inside a fake agent run is refused;
  - an invalid result is named in the log;
  - a fake agent closing its ticket is reverted;
  - a background process the fake agent leaves behind is terminated and logged.

  Record the observations in the ticket's close reason.

## Workflow follow-up

- After planning, supersede or trim the candidate tickets `beads-orch-1ss`, `1zy`, `7l7` and `ksc`. Leave the parts this change excludes to `beads-orch-w0w` (protocol and unfinished classes, repair and resume runs), `beads-orch-yjj` (OS isolation) and `beads-orch-edl` (gate environment).
- Archive the change after the project's review requirements are satisfied.
