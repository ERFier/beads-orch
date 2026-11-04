# Design

## Context

This design fits the following code facts (develop at 8bda880e):
- `gatebackends.run_stage` reruns a failed code stage once with `rerun_tests=result.failed_tests`. When the rerun passes, it returns `flaky = (backend, first output tail[-2000:], failed_tests)`. `failed_tests` holds at most 10 ids from `gitops.gate_test_ids`, and each id fullmatches `_ID_OK` and does not start with `-`. They are display only (REQ-6).
- `gitops._journal_run` writes one gate line per run. A rerun is stage `rerun` with `rerun_of` set, and `flaky = run.rerun and run.outcome == "passed"`. The line has no test ids. `gitops._record_flaky` logs, appends the history entry, increments `flaky_gates`, emits `gate_flaky`, sends `gate-flaky` and calls `beads.flaky_note`.
- `beads.flaky_note` creates or reuses `Flaky tests in the <db> gate` (orch-key `flaky:<db>`, priority 3, `bug`, label `backlog`, no role) and appends one entry. The open change `prompt-budget` (Decision 8, REQ-530) rewrites these notes as a bounded summary.
- `loop._gate_debt(s)` runs after each merge pass. It skips when the journal file's size and mtime and the config's mtime are unchanged (`_debt_seen`), reads the journal once and calls `_gate_debt_one` per repo, catching every error. `_gate_debt_one` files through `beads.ensure_ticket(..., closed_ok=False, create=bd_create)` and records `s["gate_debt"][db] = {"ticket", "filed"}`.
- `beads.ensure_ticket` appends `orch-key: <key>` as the last description line and returns an open ticket with that key instead of creating a second one. `beads.key_part(text)` is a 16-hex-digit digest.
- `gitops._selected_cmd`: an attempt gate without a `TEST:` line uses `attempt_test_command`, else `test_command`.
- `config._check_gate_target` validates the gate-target keys and the role (kind `work`) only when `gate_target_s` is set. `doctor._gate_target` warns when the target is set and the journal is off.
- `config.NOTIFY_EVENTS` holds the event catalogue with its groups.

The measurements in the proposal's Why come from the workspace journal `runs.jsonl` on 2026-11-04.

Security contracts touched: the security model of `docs/architecture.md` (gate output and test ids are untrusted data; only a ticket's `TEST:` line is executed).

## Goals / Non-Goals

Goals:
- A test that keeps flaking becomes dispatched work, with a role and priority 1, as gate debt does.
- orch counts per test from the journal, not from free text in ticket notes.
- Everything orch writes for this stays bounded: one ticket per test at a time, no appended notes, at most three new tickets per check.

Non-goals:
- The sink's note format (change `prompt-budget`).
- A quarantine list, and placing the ticket in the change that added the test.
- Any saving claim (proposal, Why).

## Decisions

### Decision 1: The journal is the count, through a new field `flaky_tests`

The rerun line of a flaky gate gets `flaky_tests`: the ids the first run's output named, as `gatebackends` already carries them in `flaky`. They are cut to 10 entries of at most 200 characters (`journal._NAME`), each kept only when it fullmatches `_ID_OK` and does not start with `-`. The field is written only when the line is flaky and at least one id is left. `GateRun` gets `flaky_tests: tuple[str, ...] = ()`, and `_journal_run` passes it on.

Rejected: counting from the sink's notes. They are free text that people may edit, and they are written in another form by `prompt-budget`. Also rejected: a per-test counter in `state.json`. It would keep a second copy of journal data, and it could not apply a window to old flakes after a restart.

### Decision 2: A test is its id without a trailing parameter part, and lines are counted

The group of an id is the id with a trailing `[...]` removed (`tests/a.py::t[gitlab]` becomes `tests/a.py::t`). A flaky line counts once for each group it names, however many cases of the group it names. That is the "per test or per small group" of the candidate: the `[gitlab]` cases of 2026-11-01 share one fix, and one gate is one flake.

Rejected: one ticket per parametrized case. It would file several tickets for one cause.

### Decision 3: The window, the recorded time and the open ticket

For each repo with `flaky_debt_threshold`, the check takes that repo's journal lines with stage `rerun`, `flaky` true and `flaky_tests`, whose `start` lies within the last `flaky_debt_window_days` days and after the group's recorded `flaky_debt[db][group].filed`. When a group's count reaches the threshold:
- if no open ticket carries the orch-key `flaky-debt:<db>:<key_part(group)>`, orch creates one through `ensure_ticket(..., closed_ok=False)` and records `{ticket, filed: now}`;
- if one is open, orch creates nothing and sets `filed` to now. Flakes recorded while the fix is in progress therefore never refile at once after it closes.

Each check files at most three tickets per repo, the groups with the highest count first, with ties in order of group id. When the cap held some back, the check does not record the journal signature, so the next tick checks again. State entries whose `filed` lies before the window are dropped, because they no longer change any count. This bounds `flaky_debt` by the number of groups that flaked within the window.

Rejected: a fixed count of gates (like `gate_target_window`) as the window. Flakes are rare events, so a window of gates mixes weeks on a quiet repo with hours on a busy one. Days match the candidate's "within a window". Also rejected: no cap. A loaded host can make ten tests flake in one gate and would file ten P1 tickets at once.

### Decision 4: Priority 1, type bug, a role, opt-in

The ticket has priority 1, type `bug` and the labels `flaky-debt` and `role:<flaky_debt_role>`, so the normal dispatch runs it. This follows the user rule of 2026-11-01 that design-sized bug fixes are P1. The default role is `impl-complex`: the cause may lie in the test or in the code, and the bundled tester never changes production code. A workspace without that role sets `flaky_debt_role`. The role is validated (kind `work`) only when the threshold is set, as `gate_debt_role` is, so no existing workspace fails to load.

The check is off without `flaky_debt_threshold`, so filing priority 1 tickets is an opt-in. The module `flakydebt.py` registers the Feature `flaky-debt`, with `repos.*.flaky_debt_threshold` as its key and the window and role as tunes.

Rejected: on by default. It would file priority 1 tickets in workspaces that never asked for them. Also rejected: the default role `test`, whose prompt forbids production code.

### Decision 5: The rules travel in a fixed ticket text, not in a prompt mode

The description starts with `## Flaky test`. It names the repo, the count, the threshold and the window. It says:
- find the cause in the test or the code and fix it;
- reproduce the flake before and after the fix, for example by running the test repeatedly or under load, as the gate does;
- never skip, mark expected-to-fail, delete or weaken the test;
- report the cause and how the fix was checked.

The data is a fenced JSON block written with `json.dumps(..., ensure_ascii=True, sort_keys=True)`: `group`, `cases` (the ids seen, at most 10), and `flakes`, the newest 10 lines as `{ticket, start, stage, command}`, with `stage` from `rerun_of`. The test id appears outside the block only in the title `Fix flaky test <group>`, cut to 120 characters. There is no `TEST:` line, so the attempt gate uses the repo's attempt or test command. The first-run output tail is not copied: the sink and the log keep it, and the fix starts by reproducing.

Rejected: a flaky-test mode in `tester.md` or `worker.md`, like the tester's gate-debt mode. It changes a prompt contract for rules that fit in the ticket. Also rejected: the test id as the ticket's gate command. Test ids are display only (REQ-6).

### Decision 6: No placement in the change that added the test

The candidate suggests filing the ticket in the change that added the test when the test is new on the integration branch. orch would have to find which change added a test id. That is a mapping from untrusted ids to git history, and the journal does not record it. A flake on an integration branch already lands in the repo. The fix ticket is a normal ticket that can be linked by hand.

Rejected for now. A later candidate can add it when the data shows flakes of new tests.

### Decision 7: No quarantine

A quarantine list for attempt gates would let an agent's attempt pass with a test that orch removed from the gate. That is a rule about which tests the gate runs, and it needs a decision of its own. The rerun already keeps a flaky test from costing an attempt.

### Decision 8: Notification `flaky-debt`, info

When orch files a ticket, it sends the `info` event `flaky-debt` (fixed title `Flaky test ticket`) with the ticket's id, title and database, and logs `<db>: filed <id> (flaky test <group>: <n> flakes in <d> days)`. It is `info` because orch dispatches the ticket itself and needs no human. The per-gate `gate-flaky` event stays.

## Invariants

- No push, no tag, no branch move and no merge: the change only creates Beads tickets and journal fields.
- Hooks never stop the loop: no hook event is added. The check catches and logs every error, as `_gate_debt` does.
- Untrusted data: test ids and gate commands never become a command, an argument, a path or a gate command. They are written only into the title and the escaped JSON block. The orch-key holds a digest, not the id.

## Risks / Trade-offs

- **R-210: forged or noisy test ids file priority 1 tickets.** Code under test controls its output and can name any id that matches `_ID_OK`, which makes orch file fix tickets for tests that never flaked. Mitigations:
  - only lines of a gate that failed and then passed on its rerun count;
  - the threshold and the window apply;
  - at most three tickets per repo per check;
  - one open ticket per group;
  - the id never becomes a command.
  The tickets are visible and closed like any other.
- **A flake that the first run's output does not name is not counted.** Accepted: the line keeps `flaky` true, and the sink and the log still record the gate.
- **Clock and journal gaps.** With the journal off, the check does nothing, and `orch doctor` warns.

## Migration

None. Without `flaky_debt_threshold` nothing changes, apart from the new `flaky_tests` field on flaky rerun lines.
