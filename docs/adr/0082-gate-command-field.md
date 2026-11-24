# ADR-0082: The gate command field

Status: Accepted · Date: 2026-10-30 · Candidate `beads-orch-ritb` · Spec `openspec/changes/gate-command-field` · Builds on [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency) and the security model of [docs/architecture.md](../architecture.md#security-model); coordinates with ADR-0081 (`state-in-beads`, on its own branch)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0179](0179-closed-set-of-beads-metadata-keys.md) (D9); [ADR-0181](0181-gate-command-only-from-metadata.md) (D2, D3, D4, D5, D7, D8).

## Context

- **A quoted `TEST:` line becomes the gate command.** orch takes a ticket's gate command from the first description line that starts with `TEST:` after stripping spaces, case-insensitively (`gitops._test_line_entry`, returned by `gitops.test_line`). On 2026-10-30, `beads-orch-ovbm.5` (change `language-neutral`) quoted the planner prompt's placeholder format line twice. orch ran the first quote as the gate command, its apostrophe broke bash, two attempts failed and the ticket stopped as `needs-human` until the supervisor prefixed the quotes.
- **It happened before.** On 2026-10-16 a line starting with `Test: tests/...::name` in `beads-orch-08l.27` and `beads-orch-08l.28` became the gate command and both went `needs-human` (project memory `ticket-test-line`). Since then the rule "never start another description line with the gate prefix" lives in project memory, and `pipeline.proposal_text` refuses any second `TEST:` line in the proposal ticket. Changes that edit the `TEST:` format itself (prompts, docs, the threat model) quote that format, so the next case is likely.
- **Today's reader and its four readers.** `gitops._test_line_entry`/`gitops.test_line` is read by: the attempt gate command (`gitops._selected_cmd`); the gate-rule condition of `gitops.run_gate` (rules apply only to tickets without a `TEST:` line); the fix candidates (`gitops.FixCandidate`); and the open-tickets list of the replanner prompt in `agents.py`. The line is written by planner agents (planner and replanner prompts, tickets created with `bd create -d`) and by orch for the change pipeline's proposal ticket (`pipeline.proposal_text`).
- **bd has a separate place for it.** bd 1.3.1 (checked 2026-10-30) has `bd create --metadata <json>`, `bd update --set-metadata key=value` and `bd update --unset-metadata key`. `bd show --json` of an issue without metadata has no `metadata` key (checked on `beads-orch-ritb`).
- **No saving is claimed.** This adds up to two `bd` calls per created ticket (write and read-back) and one `bd show` per gate where orch does not already hold a fresh row.
- **A neighbouring change.** The change `state-in-beads` (ADR-0081, not yet merged) plans the metadata key `orch` for orch's shared ticket record, teaches the fake `bd`s metadata, guards the `orch` key of the run's ticket and adds a doctor check for `--set-metadata`.

This ADR takes the candidate `beads-orch-ritb`.

Goals: a quoted `TEST:` line can no longer become the gate command of a ticket orch or a planner created; existing tickets keep working; agents and humans still see the command. Non-goals: changing how the command runs (`gate_shell`, `gate_setup`, attempt checks, gate rules, the gate backends of ADR-0079); ending the description fallback; moving other description lines into metadata.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5). The ADDED requirements have the reserved ids REQ-416..REQ-420. Their Requirement index lines (class `spec`) live in `docs/security/security-requirements.md`; the guard `tests/unit/test_req_index.py` reads them only there, so this ADR lists them in a plain table.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-416 | The gate command field takes precedence over the description | gate-command-field | ADDED |
| REQ-417 | orch writes the gate command field for tickets it creates | gate-command-field | ADDED |
| REQ-418 | Planners hand gate commands in the result field test_commands | gate-command-field | ADDED |
| REQ-419 | Agent prompts show the gate command | gate-command-field | ADDED |
| REQ-420 | Doctor checks that bd supports issue metadata | workspace-doctor | ADDED |

Modified requirements (names and existing scenarios kept):

- "Attempt gate command" (acceptance-gate): reads the gate command field first.
- "Planners write TEST lines as test selections" (acceptance-gate): the selection moves into the result field `test_commands`.
- "Shipped gate examples name several languages" (bundled-content, REQ-380): applies to the planner's description of `test_commands`.
- "orch restores the run's ticket after an agent run" (ticket-lifecycle-guard): also restores the `test` field.

## Decision

### Decision 1: The metadata key `test` holds the command as a plain string

A ticket's gate command field is the Beads metadata key `test` with a string value. The value is the command as it would follow the `TEST:` prefix, without the prefix. A human sets it with `bd update <id> --set-metadata test=<command>` and removes it with `bd update <id> --unset-metadata test`.

Rejected:

- **A JSON record** such as `{"v": 1, "cmd": ...}` (like the `orch` key of `state-in-beads`). Humans write the field as well as orch; a record makes the hand-written form error-prone.
- **A field inside the `orch` record of `state-in-beads`.** That record is orch's state, read back with counter checks; the gate command is ticket content written by planners and humans.

### Decision 2: The field takes precedence; the description is the fallback (REQ-416)

`gitops.gate_command(i: dict) -> tuple[str, str] | None` returns `(command, source)` with source `"field"` or `"description"`, or `None`:

1. If `i["metadata"]["test"]` is a string, it is the command (source `field`), after stripping spaces and surrounding backticks as `test_line` does today. An empty string is an empty command, like an empty `TEST:` line today. Description `TEST:` lines are then never read.
2. If the key (or the whole `metadata` object) is missing, the first `TEST:` line of the description is the command (source `description`), exactly as today.
3. A `test` value that is not a string is ignored with the log line `<id>: metadata test is not a string, ignored`, and step 2 applies.

The one accessor replaces `_test_line_entry`/`test_line` in all four readers (`_selected_cmd`, the gate-rule condition of `run_gate`, `FixCandidate`, the open-tickets list in `agents.py`), so "a ticket has a gate command" means the same thing everywhere; gate rules still apply only to tickets without one. The attempt gate's log line names the source (`gate command from field` / `gate command from description`). The gate reads `i` from a `bd show --json` row fetched after the agent run; a caller that holds a `bd list`/`bd ready` row without a `metadata` key fetches the row with `bd show` first.

Rejected:

- **Ending the fallback now.** Hand-written tickets, the fake agent and tickets created before the upgrade carry `TEST:` lines; dropping them would silently move those tickets to `attempt_test_command`. The fallback stays until the Workflow follow-up's count shows it is unused for tickets orch or its planners created; a later change ends it with its own ADR.
- **Both sources with a conflict check.** It keeps the very ambiguity this change removes.

### Decision 3: orch writes the field with read-back and a `TEST:` line fallback (REQ-417)

`beads.write_gate_command(db: str, tid: str, cmd: str) -> str` (returns `"field"` or `"description"`):

1. If `beads.metadata_support(db)` is false, go to step 4 with reason `no metadata`.
2. Run `bd update <tid> --set-metadata test=<cmd>`; `test=<cmd>` is one argument-list element, no shell.
3. Read the ticket back with `bd show --json` and check that `metadata.test` equals `cmd` (the same type and the same string). On success return `"field"`.
4. Otherwise (failed write, a value that does not read back identically, for example because bd parses `key=value` values as typed JSON or splits at a later `=`, or no support): unset the key when it was written (`--unset-metadata test`), prepend `TEST: <cmd>` as the first description line, log `<tid>: gate command written as TEST: line (<reason>)` and return `"description"`.

Every failing `bd` call is logged and never stops the loop; a ticket whose fallback write also fails keeps its description and uses the repo's attempt command.

For the proposal ticket, which orch creates itself, `pipeline` creates the ticket with `bd create --metadata '{"test": <cmd>}'` (one argument, JSON encoded by orch with `json.dumps`) when metadata is supported, then reads it back the same way; the description has no `TEST:` line. A read-back mismatch takes step 4. Without support the ticket is created as today, with orch's `TEST:` first line. `proposal_text` keeps refusing a description with a `TEST:` line it did not write.

Rejected:

- **Writing only to the field and failing without it.** An older bd would then lose every gate command orch writes.
- **`bd update --metadata <json>`.** It replaces the whole metadata object and would erase the `orch` key of `state-in-beads`.

### Decision 4: Planners hand gate commands in the result field `test_commands` (REQ-418)

The `plan` and `replan` results get an optional field `test_commands`: a JSON object from created ticket id to command. orch processes it after the existing plan checks accepted the created tickets (`specs.accepted_issues`, the replan label check) and before the run's slot is freed. An entry is written with `write_gate_command` only when:

- its key is a ticket id the run created and orch accepted;
- its value is a string of 1 to 2000 characters after stripping, with no line break and no other control character (C0 `\x00`–`\x1f`, DEL `\x7f`).

Any other entry is skipped with the log line `<run ticket>: test_commands entry <id> ignored: <reason>`, without the value (the id is printed through `flow.one_line`). A non-object `test_commands` is ignored with one log line. A skipped entry leaves the ticket as the planner created it: a `TEST:` line it wrote still works through the fallback. Processing the field never stops the loop and never fails the plan.

The planner prompt's ticket format drops the `TEST:` line and tells the planner to put each ticket's test selection into `test_commands` and never to start a description line with the gate prefix. Its result example shows the field; the runner examples (`pytest`, `go test`, `vitest`, `cargo test`, `mvn`), the gate-setup sentence and the documents-only rule move to the field's description. The replanner prompt refers to the same format.

The window between a planner creating a ticket and orch writing its field is the planner's own run. A ticket dispatched in that window without a field and without a `TEST:` line uses the repo's attempt command, the same as a documents-only ticket today.

Rejected:

- **The planner runs `bd create ... --metadata '{"test": ...}'` itself.** It needs a JSON string inside a shell argument, the same quoting hazard that started this candidate, and orch could not check the value before it is stored.
- **Sending the plan back for an invalid entry.** The rest of the plan is valid; one bad command should not cost a planner run, and the merge gate still runs the repo's full gate.

### Decision 5: Agents see the command in a `## Gate command` section (REQ-419)

Where orch renders the ticket into an agent prompt (`# Ticket <id>: <title>` followed by the description), it appends a heading line `## Gate command` followed by exactly one line `TEST: <command>` when `gate_command(i)` returns a non-empty command, from either source. Without a gate command there is no section. `worker.md`, `tester.md` and `proposer.md` say that the `TEST:` command is the line under `## Gate command`, and that a `TEST:` line elsewhere in the ticket text is not the command. The open-tickets list of the replanner prompt shows the same command. The command reaches the prompt as text only.

Humans see the field in `bd show <id> --json` (`metadata.test`) and, as today, in the gate's log line and `Reproduce with:` text; docs/beads.md says so. No orch command is added for it.

The fake agent recognises roles by the first line of each bundled prompt; those lines do not change. The new heading is not one of the spec-input headings (`## Spec Kit input`, `## OpenSpec input`, `## Changes since the last plan`).

Rejected:

- **Rewriting the description shown to the agent** (inserting a `TEST:` line into it). The agent would then see text that is not in Beads.

### Decision 6: The run's ticket's `test` field is guarded

`agents.guarded_state` records the run's ticket's `metadata.test` (or its absence) before every agent run, and `agents.restore_ticket` writes it back (`--set-metadata test=<value>`) or removes it (`--unset-metadata test`) when the agent changed it, logging `test field changed` without the values. No role keeps a change to its own ticket's field (replan runs keep only their `role:*` changes, as today); planners set the field of the tickets they create through `test_commands`. Tickets other than the run's ticket stay unguarded, as their descriptions are today.

Rejected:

- **No guard.** Today a worker can already rewrite its own description's `TEST:` line; the field gives orch a cheap way to close that path for the run's ticket, and the restore mechanism already exists.

### Decision 7: Doctor checks the flags; without them orch keeps today's behaviour (REQ-420)

`orch doctor`'s `bd` check also reads `bd create --help` and `bd update --help` and reports `fail` with the hint `install bd 1.3.1 or later` when `--metadata`, `--set-metadata` or `--unset-metadata` is missing, naming the flag (`bd lacks --set-metadata`). `beads.metadata_support(db: str) -> bool` makes the same probe once per database and process (cached). Without support orch logs `<db>: bd has no issue metadata; gate commands stay TEST: lines` once and writes `TEST:` lines (Decision 3); reading still falls back to the description.

Rejected:

- **A new `orch.toml` switch.** Support is a property of the installed `bd`, not a policy. No Feature is registered either, because no function of orch stays off without configuration.

### Decision 8: Security model

The single exception of the security model ("ticket text never becomes code or arguments") changes from "the ticket's `TEST:` line" to:

> the ticket's gate command: its metadata key `test`, else the first `TEST:` line of its description

It is still untrusted text, run only through `gate_shell` in the ticket's worktree, never as an argument of another program. Who writes it: orch (from its own configuration for the proposal ticket, and from a checked `test_commands` entry), humans with `bd`, and any agent that runs `bd update --set-metadata` on a ticket other than its run's ticket. That last path has the same reach as an agent editing another ticket's description today; it is recorded in the threat model as unchanged accepted risk, and the merge gate still runs the repo's full gate whatever the field says. Agent output reaches `bd` only as one argument-list element; orch never interpolates it into a command string other than the gate script. The security architect updates `docs/security/threat-model.md` (the trust row of the gate command and row G16) and the Requirement index.

### Decision 9: Coordination with `state-in-beads`

Both changes teach the fake `bd`s metadata, extend `guarded_state`/`restore_ticket` and probe `bd` flags in `orch doctor`. Whichever change lands second extends the first one's code instead of adding a second copy: one fake implementation of `--metadata`/`--set-metadata`/`--unset-metadata`, one guard tuple element per metadata key, one doctor probe listing all needed flags. The `state-in-beads` requirement "It SHALL write no other metadata key" must allow `test`; that is recorded as a backlog finding for that change, not edited here.

Rejected:

- **Putting the gate command into the `orch` record** to avoid a second key (Decision 1).

### Invariants

- **No push, tag or branch move** is added.
- **Merges** still go only through `merge_into`.
- **Hooks never stop the loop:** untouched; no hook event is added.
- **A failing metadata write never stops the loop:** every `bd` metadata call is logged on failure and falls back (Decision 3).
- **Untrusted data:** the gate command stays the one piece of untrusted ticket data that runs, through `gate_shell` only. It reaches `bd` only as one argument-list element and the shell only as the gate script, as today. No `shell=True`.

## Implementation guidance

The tasks of `openspec/changes/gate-command-field/tasks.md` (2–8) cut this into tickets; each names its tests.

- `src/beads_orch/gitops.py`: `gate_command(i: dict) -> tuple[str, str] | None` (Decision 2) replaces `_test_line_entry`/`test_line` in `_selected_cmd`, the gate-rule condition of `run_gate` and `FixCandidate`; the attempt gate log names the source.
- `src/beads_orch/beads.py`: `bd_create(..., metadata: dict[str, str] | None = None)` (passes `--metadata <json.dumps(metadata)>`), `set_metadata(db, tid, key, value) -> bool`, `unset_metadata(db, tid, key) -> bool`, `metadata_support(db) -> bool` (probe of both `--help` texts, cached per database and process), `write_gate_command(db, tid, cmd) -> str` (Decision 3).
- `src/beads_orch/pipeline.py`: `proposal_text` without orch's `TEST:` line when the field is written; the proposal ticket created with `metadata={"test": cmd}` and read back; the old first line when unsupported or on mismatch.
- `src/beads_orch/kinds.py`: plan and replan result processing reads `test_commands` after acceptance and writes valid entries (Decision 4); the entry check is a pure function (for example `check_test_command(value: object) -> str | None` returning the reason) so unit tests need no `bd`.
- `src/beads_orch/agents.py`: the `## Gate command` section of the ticket part; the open-tickets list through `gate_command`; `guarded_state`/`restore_ticket` with the `test` field.
- `src/beads_orch/doctor.py`: the flag check (Decision 7).
- Prompts: `planner.md`, `replanner.md` (format and result field), `worker.md`, `tester.md`, `proposer.md` (the section is the command). First lines unchanged.
- Fakes: both fake `bd`s (`tests/fakes/bd`, `tests/fakes/bd-go/main.go`, binary rebuilt per ADR-0005) learn `create --metadata`, `update --set-metadata`/`--unset-metadata` and a `metadata` object in `show --json` and `list --json` (absent when empty), with switches for a bd without metadata and for typed values. The fake agent's planner writes `test_commands` for its tickets and keeps one ticket with a description `TEST:` line for the fallback.
- Tests, offline: `tests/unit` for the accessor, the entry check, the prompt section and the doctor parse; `tests/integration` for the writes, the read-back fallback, the proposal ticket, plan result processing, the guard and the doctor check with the fake `bd`. The existing end-to-end flow with the fake agent keeps passing and exercises both sources. No test is weakened.
- Docs: `docs/architecture.md` (security-model exception, the four readers), `docs/beads.md` (how a human sets, shows and removes the field), `docs/extending.md` (result field `test_commands`, prompt section), `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `docs/agents/architect.md`; fragments `added` and `changed`.

## Consequences

- **Contract changes for workspaces:** the Beads issue metadata key `test`; the optional result field `test_commands` of the `plan` and `replan` roles; the prompt section `## Gate command`. No `orch.toml` key, state field, journal field, hook event, label, CLI command or option, or dependency is added.
- **Not breaking:** a ticket without the field behaves as before. **Changed behaviour** (`changed` fragment): a ticket with the field ignores `TEST:` lines in its description, and planner-created tickets carry their command in the field instead of the description.
- **Customised prompts:** workspaces with their own planner, replanner, worker, tester or proposer prompts should take over the new wording (the `test_commands` field and the `## Gate command` section). A customised planner that keeps writing `TEST:` lines still works through the fallback.
- **Risks and trade-offs.**

  | Risk | Mitigation |
  |---|---|
  | bd value typing: whether bd 1.3.1 stores `--set-metadata test=true` as the string `"true"` or as JSON `true` is not verified offline. | The read-back of Decision 3 makes either case safe: a value that does not read back identically becomes a `TEST:` line. The fakes store strings, with a switch for typed values; the Workflow follow-up checks the real behaviour on the first proposal ticket after the release. |
  | Two sources for a while: until the fallback ends, a ticket may carry a `TEST:` line that is silently ignored because the field is set. | The `## Gate command` section shows agents the command that runs, and the gate log names the source. |
  | More `bd` calls: one `bd update` and one `bd show` per written field, one `bd show` per gate where orch holds no fresh row. | Accepted; no saving is claimed. |

- **Migration:** none. Existing tickets keep their `TEST:` lines and run as before; new tickets get the field from the first release on. **Rollback:** an older orch ignores the field and reads the description; planner tickets created by the new version then have no `TEST:` line and use `attempt_test_command` until replanned.
- **Out of scope:** ending the description fallback (a later change with its own ADR after the Workflow follow-up's count) and relaxing the project rule about description lines starting with the gate prefix; moving other description lines (`Spec:`, `Spec tasks:`, `Files:`) into metadata; the `orch` metadata record of `state-in-beads`.
