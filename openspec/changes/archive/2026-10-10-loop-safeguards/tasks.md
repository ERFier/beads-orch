# Tasks

## 1. Bounded replans

- [ ] 1.1 Add `replans` to `tstate` defaults; `_process_meta` increments it when a replan completes, and nothing resets it. Verify with a unit test: after two simulated replans of one ticket, the state holds `replans == 2`, and loading an old state file without the field yields 0.
- [ ] 1.2 In `kinds.escalate`, when the target role's kind is `replan` and `replans >= C.general.get("max_replans", 1)`, call `needs_human(…, "replan limit reached")` instead of switching the role. Verify with a flow test in `tests/test_flow.py`:
  - an `impl-simple` ticket with `TEST: false` and the default limits ends with `needs-human`;
  - the log shows exactly one "replan done";
  - with `max_replans = 2`, two replans happen;
  - the existing `test_red_gate_escalates_simple_to_complex_to_replan` still passes.
- [ ] 1.3 Document `[general] max_replans` in `docs/extending.md` and in the template `src/beads_orch/templates/orch.toml` (commented, default 1), and add the changelog fragment `changelog.d/+loop-safeguards-replans.changed.md`. Verify: `orch init` in a temp dir writes the key's comment, and `towncrier build --draft --version 0.0.0` lists the fragment.

## 2. Command resolution and failure classification

- [ ] 2.1 Add `util.resolve` and use it in `util.sh` (design Decision 3). Verify with unit tests:
  - a bare name found on PATH is replaced by its full path;
  - a name with a path separator is kept;
  - a missing name raises `FileNotFoundError` naming it;
  - on Windows, a `x.cmd` placed in a temp dir on PATH resolves for the bare name `x` (skipped on other platforms with a stated reason).
- [ ] 2.2 Create `src/beads_orch/failures.py` with `classify_gate` and `classify_agent` (design Decision 2). Verify with table-driven unit tests covering:
  - exit statuses 126/127;
  - the MSYS2/Git Bash "No such file or directory" line;
  - "command not found";
  - a pytest failure output (must be `code`);
  - `OSError`;
  - "error: unexpected argument" with no result file (must be `tool`);
  - the same text after 120 s (must be `agent`).
- [ ] 2.3 Use the classifier in `process_work`, `_process_meta` and the review path. `env`/`tool` call `needs_human` and set the status to `open`, with role, attempts and findings unchanged; `run_agent` catches `OSError` from starting the tool. Verify with flow tests:
  - a ticket with `TEST: . /nonexistent/activate && true` ends with `needs-human` and `attempts == 0`;
  - a role whose tool `cmd` is `["python", "-c", "import sys; sys.stderr.write('error: unexpected argument'); sys.exit(2)"]` ends with `needs-human` naming the tool, without escalation;
  - a role whose tool program does not exist does not crash `orch run`, and the next ticket is processed.
- [ ] 2.4 Make `do_merge` return a failure kind (design Decision 2). `merge_or_hold` and `cmd_approve` keep `ready-to-merge` and add `needs-human` for `env`/`checkout`, and `cmd_approve` accepts a ticket carrying both labels and removes `needs-human` on success. Verify with flow tests:
  - approve while the main checkout is on another branch keeps the ticket `ready-to-merge` with role and findings unchanged;
  - approve after switching back merges it and removes `needs-human`;
  - the existing `test_merge_conflict_on_approve_sends_ticket_back` passes.
- [ ] 2.5 Describe the failure classes and their treatment in `docs/architecture.md`, including how a human retries (remove `needs-human`), and add `changelog.d/+loop-safeguards-env-failures.changed.md`. Verify: the section names every class from design Decision 2.

## 3. Preflight

- [ ] 3.1 Add `preflight.check()` (design Decision 4) and call it in `cmd_run` before the loop, and its shell check in `cmd_approve`. Verify with tests:
  - a config whose role uses a tool program that does not exist makes `orch run` exit 2 before any ticket is touched, naming tool and role;
  - a fake `bash` placed first on PATH that `cd`s to `$HOME` before running its command makes `orch run` exit 2 naming the shell;
  - the normal test workspace starts and logs the resolved bash once.
- [ ] 3.2 Warn in preflight when an agent tool resolves to a `.cmd` or `.bat` file, and document the reason in `docs/architecture.md` (security model). Verify with a unit test using a temp `.cmd`-named file on PATH (Windows only; skip elsewhere with a reason).

## 4. Shutdown, lock and recovery

- [ ] 4.1 Extend `util.sh` with `group=True`: start in a new process group/session, use `Popen` + `communicate(timeout=…)`, and stop the whole tree on timeout or interrupt (design Decision 5). Use it in `run_agent`, `run_gate` and `archive._run`. Verify with a unit test: a child that starts a grandchild sleeping 60 s is gone, including the grandchild, after a timeout of 1 s, on both Windows and POSIX.
- [ ] 4.2 Add the instance lock `<data>/orch.lock` with stale-PID takeover (design Decision 6). Verify with tests:
  - a second `orch run --once` while a lock with the test's own live PID exists exits 2 naming the PID;
  - a lock naming a dead PID on this host is taken over with a warning;
  - the lock file is gone after `orch run --once` returns.
- [ ] 4.3 Add the running marker and startup recovery (design Decision 7), and list possibly orphaned `in_progress` tickets in `orch run` and `orch status`. Verify with tests:
  - a state with a marker for ticket T and a dead PID, plus T `in_progress`, gives T `open` with unchanged attempts after `orch run --once`, and the log shows "recovered interrupted run";
  - a second `in_progress` ticket with a role label is listed, not changed.
- [ ] 4.4 Add interrupt handling in `loop.run` for SIGINT/SIGBREAK, with the poll sleep replaced by an event wait (design Decision 5). Teach the fake agent to sleep when its ticket description contains `FAKE_SLEEP: <seconds>`. Verify with flow tests that start `orch run` in its own process group:
  - one interrupt during a `FAKE_SLEEP: 5` ticket: the ticket's result is processed and orch exits 0 without starting the next ready ticket;
  - two interrupts: the fake agent process is gone, the ticket is `open` with `attempts == 0`, and orch exits 130.
- [ ] 4.5 Document start, stop, lock and recovery in `docs/architecture.md` and the README's run section, and add `changelog.d/+loop-safeguards-lifecycle.added.md`. Verify: the README describes the two-step Ctrl+C.

## 5. State consistency and config reload

- [ ] 5.1 Implement merging, locked, atomic `save_state` with a base snapshot from `load_state` (design Decision 8). Verify with unit tests:
  - two states loaded from the same file, one adding ticket A and one adding ticket B, saved one after the other, leave both A and B in the file;
  - a removed entry is removed;
  - `notified` is the union;
  - a stale `state.lock` older than 30 s is taken over;
  - after a simulated crash between writing the temp file and replacing, the old file is intact.
- [ ] 5.2 Add a flow test for the reported race: `orch run` processes a `FAKE_SLEEP: 5` ticket while `orch approve` merges another ticket. Verify: afterwards the state holds both results, and a change's archive ticket is created once.
- [ ] 5.3 Reload `orch.toml` between loop passes and merge pending `ready-to-merge` tickets of repos without required approval (design Decision 9). Verify with flow tests:
  - with `require_approval = true`, a ticket ends `ready-to-merge`; switching the config to `false` while `orch run` polls merges it within the next pass, and the log shows "config reloaded";
  - writing invalid TOML logs an error and the loop keeps running.

## 6. Integration

- [ ] 6.1 Run the full gate on Windows and Linux/WSL: `ruff check . && ruff format --check . && pytest`. Verify: green on both, with no new skips except the platform-specific ones from 2.1 and 3.2.
- [ ] 6.2 Exercise the whole change once by hand against a throwaway workspace (`orch init` in a temp git repo with the fake tools on PATH, or the test fixture's workspace):
  - start `orch run`, press Ctrl+C once, then twice;
  - start a second `orch run`;
  - break and fix the gate's venv path;
  - change `require_approval` while running.

  Verify: every behaviour in the three specs is observable, and the observations are recorded in the ticket's close reason.

## Workflow follow-up

- Plan with `orch plan --change loop-safeguards`. The new configuration key in design Decision 1 makes the planner create an `arch` ticket for an ADR first.
- Archive the change after merge, creating the main specs `escalation`, `environment-failures` and `dispatcher-lifecycle`.
