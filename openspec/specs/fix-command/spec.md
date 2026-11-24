# fix-command Specification

## Purpose
TBD - created by archiving change fix-command. Update Purpose after archive.

## Requirements

### Requirement: A repo's fix command runs before the agent's commit
When `[repos.<db>] fix_command` is a non-empty string, orch SHALL run it in the ticket's worktree after each work-ticket agent run whose result orch commits (`done`, or a tester's `defect`), after the unresolved-merge check and before the commit, through the gate shell after `gate_setup`. The files it changes SHALL be part of that commit. Without the key, or with `""`, no command SHALL run. (REQ-684)

#### Scenario: Formatter changes are committed with the agent's work
- **WHEN** `fix_command` is `sed -i 's/  *$//' a.txt` and the agent writes `a.txt` with trailing spaces and reports `done`
- **THEN** the commit orch makes for the run contains `a.txt` without trailing spaces, and the attempt gate runs on that commit

#### Scenario: Setup applies to the fix command
- **WHEN** `gate_setup` is `export FIX_MARK=1` and `fix_command` is `test "$FIX_MARK" = 1 && touch fixed`
- **THEN** the run's commit contains the file `fixed`

#### Scenario: Key missing or empty
- **WHEN** a repo has no `fix_command`, or sets it to `""`
- **THEN** no fix command process starts and the run's commit is the same as before this change

#### Scenario: Defect result
- **WHEN** `fix_command` is set and a tester reports `defect`
- **THEN** the fix command runs before the commit of the tester's tests

#### Scenario: Resolution ticket
- **WHEN** `fix_command` is set and a conflict resolution ticket's agent resolves the base merge and reports `done`
- **THEN** the fix command runs after the unresolved-merge check passed and before the merge commit

#### Scenario: Failed result
- **WHEN** `fix_command` is set and the agent reports `failed`
- **THEN** the fix command does not run

### Requirement: A failing fix command never fails the run
When the fix command exits non-zero, times out or its `gate_setup` fails, orch SHALL log `<ticket>: fix command failed (<cause>)`, add the same text to the ticket history, and go on to the commit and the attempt gate with the worktree as the command left it. It SHALL NOT count an attempt, set a label or hold the ticket for it. (REQ-685)

#### Scenario: Fixer exits non-zero
- **WHEN** `fix_command` is `touch partial && exit 3` and the agent reports `done` with work that passes the ticket's gate command
- **THEN** orch logs `fix command failed (exit 3)`, the commit contains `partial`, and the attempt gate passes

#### Scenario: Fixer setup fails
- **WHEN** `gate_setup` exits 1 and `fix_command` is set
- **THEN** orch logs `fix command failed (gate_setup failed)` and the run reaches the attempt gate without a counted attempt for the fixer

### Requirement: fix_command is validated, probed and registered
The per-repo key `fix_command` SHALL be optional. A value that is not a string SHALL be rejected at config load with a message naming the repo and the key. `orch doctor --gate` SHALL probe its first program like the other gate commands of the repo. orch SHALL register the opt-in feature `fix-command` with this key. Older orch versions ignore the key. (REQ-686)

#### Scenario: Non-string value
- **WHEN** a repo sets `fix_command = ["ruff", "format", "."]`
- **THEN** every `orch` command that loads the config exits non-zero naming the repo and `fix_command`

#### Scenario: Doctor probes the fix command
- **WHEN** a repo sets `fix_command = "sh -c true"` and `orch doctor --gate` runs
- **THEN** the gate line of that repo covers `fix_command`

#### Scenario: Feature registered
- **WHEN** the built-in features are listed
- **THEN** `fix-command` is among them with the key `repos.*.fix_command`, not default-on, and `docs` starting with `docs/guide/how/fix-command.md`
