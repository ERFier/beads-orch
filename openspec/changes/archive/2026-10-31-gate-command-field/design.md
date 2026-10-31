# Design

## Context

Today the gate command of a ticket is the first description line that starts with `TEST:` (`gitops._test_line_entry`, `gitops.test_line`). It is read in four places: the attempt gate command (`gitops._selected_cmd`), the gate-rule choice (`gitops.run_gate`, rules apply only without a `TEST:` line), the open-tickets list of the replanner prompt (`agents.py`) and the fix candidates (`gitops.FixCandidate`). It is written by planner agents (planner and replanner prompts, created with `bd create -d`) and by orch for the change pipeline's proposal ticket (`pipeline.proposal_text`). The security model of docs/architecture.md names this line as the one exception to "ticket text never becomes code".

Beads 1.3.1 stores custom metadata per issue. The change `state-in-beads` (not yet merged) plans the metadata key `orch` for orch's shared ticket record, teaches the fake `bd`s metadata, guards the `orch` key of the run's ticket and adds a doctor check for `--set-metadata`.

## Goals / Non-Goals

Goals: a quoted `TEST:` line can no longer become the gate command of a ticket orch or a planner created; existing tickets keep working; agents and humans still see the command.

Non-goals: changing how the command runs (`gate_shell`, `gate_setup`, attempt checks, gate rules, backends); ending the description fallback; moving other description lines into metadata.

## Decisions

### Decision 1: The metadata key `test` holds the command as a plain string

A ticket's gate command field is the metadata key `test` with a string value. The value is the command as it would follow `TEST:`, without the prefix. A human sets it with `bd update <id> --set-metadata test=<command>` and removes it with `--unset-metadata test`.

Rejected: a JSON record such as `{"v": 1, "cmd": ...}` (like `state-in-beads`' `orch` key). The field is written by humans as well as orch, and a record would make the hand-written form error-prone. Rejected: a field inside the `orch` record of `state-in-beads`. That record is orch's state, read back with counter checks; the gate command is ticket content written by planners and humans.

### Decision 2: The field takes precedence; the description is the fallback

`gitops.gate_command(i)` returns `(command, source)` or `None`:

1. If `i["metadata"]["test"]` is a string, it is the command (source `field`), after stripping spaces and surrounding backticks as `test_line` does today. An empty string is an empty command, like an empty `TEST:` line today. Description `TEST:` lines are then never read.
2. If the key is missing, the first `TEST:` line of the description is the command (source `description`), exactly as today.
3. A `test` value that is not a string is ignored with the log line `<id>: metadata test is not a string, ignored`, and step 2 applies.

All four readers use it, so "a ticket has a ticket command" means the same thing everywhere (gate rules still apply only to tickets without one). The gate reads `i` from a `bd show --json` row fetched after the agent run; where a caller holds a `bd list`/`bd ready` row without a `metadata` key, it fetches the row with `bd show` first (task 3.1 checks each caller).

Rejected: ending the fallback now. Hand-written tickets, the fake agent and tickets created before the upgrade carry `TEST:` lines; dropping them would silently move those tickets to `attempt_test_command`. The fallback stays until the Workflow follow-up's count shows it is unused for tickets orch or its planners created, and a later change ends it with its own ADR. Rejected: both sources with a conflict check. It keeps the very ambiguity this change removes.

### Decision 3: orch writes the field with read-back and a `TEST:` line fallback

`beads.write_gate_command(db, tid, cmd)` runs `bd update <tid> --set-metadata test=<cmd>` (one argument-list element, no shell), reads the ticket back with `bd show --json` and checks that `metadata.test` equals `cmd`. If the write fails, the value does not read back identically (for example because bd parses `key=value` values as typed JSON or splits at a later `=`), or `beads.metadata_support(db)` is false, orch unsets the key (when it was written), prepends `TEST: <cmd>` as the first line of the description, and logs `<tid>: gate command written as TEST: line (<reason>)`. A failing `bd` call is logged and never stops the loop.

For the proposal ticket, which orch creates itself, `pipeline` creates the ticket with `bd create --metadata '{"test": <cmd>}'` (JSON encoded by orch) when metadata is supported, then reads it back the same way; the description has no `TEST:` line. `proposal_text` keeps refusing a description with a `TEST:` line it did not write.

Rejected: writing only to the field and failing without it. An older bd would then lose every gate command orch writes. Rejected: `bd update --metadata <json>`, which replaces the whole metadata object and would erase the `orch` key of `state-in-beads`.

### Decision 4: Planners hand gate commands in the result field `test_commands`

The `plan` and `replan` results get an optional field `test_commands`: an object from created ticket id to command. orch processes it after the existing plan checks accepted the created tickets (`specs.accepted_issues`, the replan label check). An entry is written only when:

- its key is a ticket id the run created and orch accepted;
- its value is a string of 1 to 2000 characters after stripping, with no line break and no other control character (C0, DEL).

Any other entry is skipped with the log line `<run ticket>: test_commands entry <id> ignored: <reason>`, without values. A non-object `test_commands` is ignored with one log line. A skipped entry leaves the ticket as the planner created it (a `TEST:` line it wrote still works through the fallback). Processing the field never stops the loop and never fails the plan.

The planner prompt's ticket format drops the `TEST:` line and tells the planner to put each ticket's test selection into `test_commands` and never to start a description line with `TEST:`. Its result example shows the field; the runner examples (`pytest`, `go test`, `vitest`, `cargo test`, `mvn`), the gate-setup sentence and the documents-only rule move to the field's description. The replanner prompt refers to the same format.

Rejected: the planner runs `bd create ... --metadata '{"test": ...}'` itself. It needs a JSON string inside a shell argument, the same quoting hazard that started this candidate, and orch could not check the value before it is stored. Rejected: sending the plan back for an invalid entry. The rest of the plan is valid; one bad command should not cost a planner run, and the merge gate still runs the repo's full gate.

The window between a planner creating a ticket and orch writing its field is the planner's own run; orch processes the result before the run's slot is freed. A ticket dispatched in that window without a field and without a `TEST:` line uses the repo's attempt command, the same as a documents-only ticket today.

### Decision 5: Agents see the command in a `## Gate command` section

Where orch renders the ticket into an agent prompt (`# Ticket <id>: <title>` followed by the description), it appends:

```
## Gate command
TEST: <command>
```

when `gate_command(i)` returns a non-empty command, from either source. `worker.md`, `tester.md` and `proposer.md` say that the `TEST:` command is the line under `## Gate command`, and that a `TEST:` line elsewhere in the ticket text is not the command. The open-tickets list of the replanner prompt shows the same command. The command reaches the prompt as text only. Humans see the field in `bd show <id> --json` (`metadata.test`) and, as today, in the gate's log line and `Reproduce with:` text; docs/beads.md says so. No orch command is added for it.

The fake agent recognises roles by the first line of each bundled prompt; those lines do not change. The new heading is not one of the spec-input headings.

Rejected: rewriting the description shown to the agent (inserting a `TEST:` line into it). The agent would then see text that is not in Beads.

### Decision 6: The run's ticket's `test` field is guarded

`agents.guarded_state` records the run's ticket's `metadata.test` (or its absence) before every agent run, and `restore_ticket` writes it back (`--set-metadata`) or removes it (`--unset-metadata`) when the agent changed it, logging `test field changed` without the values. No role keeps a change to its own ticket's field; planners set the field of the tickets they create through `test_commands`. Tickets other than the run's ticket stay unguarded, as their descriptions are today.

Rejected: no guard. Today a worker can already rewrite its own description's `TEST:` line; the field gives orch a cheap way to close that path for the run's ticket, and the restore mechanism already exists.

### Decision 7: Doctor checks the flags; without them orch keeps today's behaviour

`orch doctor`'s `bd` check also reads `bd create --help` and `bd update --help` and fails, with the hint `install bd 1.3.1 or later`, when `--metadata`, `--set-metadata` or `--unset-metadata` is missing, naming the flag. `beads.metadata_support(db)` makes the same probe once per database and process. Without support orch logs `<db>: bd has no issue metadata; gate commands stay TEST: lines` once and writes `TEST:` lines (Decision 3); reading still falls back to the description.

Rejected: a new `orch.toml` switch. Support is a property of the installed `bd`, not a policy; no Feature is registered because no function of orch stays off without configuration.

### Decision 8: Security model

The single exception of the security model changes from "the ticket's `TEST:` line" to "the ticket's gate command: its metadata key `test`, else the first `TEST:` line of its description". It is still untrusted text, run only through `gate_shell` in the ticket's worktree, never as an argument of another program. Who writes it: orch (from its own configuration for the proposal ticket, and from a checked `test_commands` entry), humans with `bd`, and any agent that runs `bd update --set-metadata` on a ticket other than its run's ticket. That last path has the same reach as an agent editing another ticket's description today: it is recorded in the threat model as unchanged accepted risk, and the merge gate still runs the repo's full gate whatever the field says. Agent output reaches `bd` only as one argument-list element; orch never interpolates it into a command string other than the gate script.

Invariants: no push, tag or branch move is added; merges still go only through `merge_into`; hooks never stopping the loop is untouched; a failing `bd` metadata call never stops the loop.

### Decision 9: Coordination with `state-in-beads`

Both changes teach the fake `bd`s metadata, extend `guarded_state`/`restore_ticket` and probe `bd` flags in `orch doctor`. Whichever change lands second extends the first one's code instead of adding a second copy: one fake implementation of `--metadata`/`--set-metadata`/`--unset-metadata`, one guard tuple element per metadata key, one doctor probe listing all needed flags. The `state-in-beads` requirement "It SHALL write no other metadata key" must allow `test`; that is recorded as a backlog finding for that change, not edited here.

Rejected: putting the gate command into the `orch` record to avoid a second key (Decision 1).

## Risks / Trade-offs

- **bd value typing.** Whether bd 1.3.1 stores `--set-metadata test=true` as the string `"true"` or as JSON `true` is not verified offline. Decision 3's read-back makes either case safe: a value that does not read back identically becomes a `TEST:` line. The fakes store strings; the Workflow follow-up checks the real behaviour on the first proposal ticket after the release.
- **Two sources for a while.** Until the fallback ends, a ticket may carry a `TEST:` line that is silently ignored because the field is set. The `## Gate command` section shows agents the command that runs, and the gate log names the source.
- **More `bd` calls.** One `bd update` and one `bd show` per written field; no saving is claimed.

## Migration Plan

No migration. Existing tickets keep their `TEST:` lines and run as before. New tickets get the field from the first release on. Rollback: an older orch ignores the field and reads the description; planner tickets created by the new version then have no `TEST:` line and use `attempt_test_command` until replanned.

## Open Questions

None.
