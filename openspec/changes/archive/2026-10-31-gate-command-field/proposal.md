# Proposal

## Why

- **A quoted `TEST:` line becomes the gate command.** orch takes a ticket's gate command from the first description line that starts with `TEST:` after stripping spaces, case-insensitively (`gitops._test_line_entry`). On 2026-10-30, `beads-orch-ovbm.5` (change `language-neutral`) quoted the planner prompt's placeholder format line twice. orch ran the first quote as the gate command, its apostrophe broke bash, two attempts failed and the ticket stopped as `needs-human` until the supervisor prefixed the quotes.
- **It happened before.** On 2026-10-16 a `Test: tests/...::name` line in `beads-orch-08l.27` and `beads-orch-08l.28` became the gate command and both went `needs-human` (project memory `ticket-test-line`). Since then the rule "never start another description line with `Test:`" lives in project memory, and `pipeline.proposal_text` refuses any second `TEST:` line in the proposal ticket.
- **Changes that edit the `TEST:` format itself** (prompts, docs, the threat model) quote that format, so the next case is likely.
- **bd has a separate place for it.** bd 1.3.1 (checked 2026-10-30) has `bd create --metadata <json>`, `bd update --set-metadata key=value` and `--unset-metadata key`. `bd show --json` of an issue without metadata has no `metadata` key (checked on `beads-orch-ritb`).
- **No saving is claimed.** This adds up to two `bd` calls per created ticket (write and read-back) and one `bd show` per gate where orch does not already hold a fresh row.

Candidates: beads-orch-ritb

This change takes the candidate `beads-orch-ritb`.

## What Changes

- **The gate command field.** A ticket's gate command is the string in its Beads metadata key `test`. When that key is set, every `TEST:` line of the description is plain text and never runs. When it is not set, orch falls back to the first `TEST:` line of the description, as today, so existing, hand-written and older tickets keep working. The fallback stays; the Workflow follow-up counts how often it is still used before a later change decides its end.
- **One accessor.** The attempt gate, the gate-rule choice, the open-tickets list of the replanner prompt and the fix-candidate comparison all read the gate command through one function, which reports its source (`field` or `description`).
- **orch writes the field for the tickets it creates.** The change pipeline's proposal ticket gets its validate command in the field and no `TEST:` line in its description. orch writes the field, reads it back, and when it does not read back as the same string (or bd lacks metadata), unsets it and writes a `TEST:` first line as today.
- **Planners hand the command in the result.** The planner and replanner results get an optional field `test_commands`, an object from created ticket id to gate command. orch checks each entry (an id the run created and accepted, a single-line string of at most 2000 characters without control characters) and writes it to the ticket's `test` field with the same read-back and fallback. Invalid entries are logged and skipped. The planner prompt's ticket format loses the `TEST:` line and describes the result field instead; the five runner examples move with it.
- **Agents still see the command.** The ticket part of every agent prompt ends with a section `## Gate command` holding exactly one line `TEST: <command>` when the ticket has a gate command from either source. `worker.md`, `tester.md` and `proposer.md` say that this line, not a `TEST:` line elsewhere in the ticket, is the command.
- **The field of the run's ticket is guarded.** Like status, assignee and hold labels, the run's ticket's `test` field is recorded before an agent run and restored after it.
- **Doctor.** `orch doctor` fails when `bd create --help` lacks `--metadata` or `bd update --help` lacks `--set-metadata` or `--unset-metadata`. Without them orch logs once per database and writes `TEST:` lines as today.
- **Docs:** the new ADR-0082, docs/architecture.md (security model: the one exception is now the gate command field, with the description fallback), docs/beads.md (how a human sets, shows and removes the field), docs/security/threat-model.md, docs/security/security-requirements.md, docs/agents/architect.md; an `added` and a `changed` fragment.

New: the Beads issue metadata key `test`; the optional result field `test_commands` of the `plan` and `replan` roles; the prompt section `## Gate command`. No new `orch.toml` key, state field, journal field, hook event, label, CLI command or option, or dependency.

Not breaking: a ticket without the field behaves as before. Changed behaviour (changed fragment): a ticket with the field ignores `TEST:` lines in its description, and planner-created tickets carry their command in the field instead of the description.

Out of scope:
- How the gate command is executed (`gate_shell`, `gate_setup`, attempt checks, gate rules, gate backends of the change `gate-backends`).
- Ending the description fallback, and relaxing the project rule "never start a description line with `Test:`"; both wait for the Workflow follow-up's count.
- Moving other description lines (`Spec:`, `Spec tasks:`, `Files:`) into metadata.
- The `orch` metadata record of the change `state-in-beads`; this change only coordinates with it (design Decision 9).

## Capabilities

### New Capabilities

- `gate-command-field`: the field takes precedence over the description (REQ-416); orch writes the field for tickets it creates (REQ-417); planners hand gate commands in `test_commands` (REQ-418); agent prompts show the gate command (REQ-419).

### Modified Capabilities

- `acceptance-gate`: "Attempt gate command" reads the gate command field first (modified); "Planners write TEST lines as test selections" moves the selection into the result field (modified).
- `bundled-content`: "Shipped gate examples name several languages" applies to the planner's `test_commands` description (modified).
- `ticket-lifecycle-guard`: "orch restores the run's ticket after an agent run" also restores the `test` field (modified).
- `workspace-doctor`: `orch doctor` checks that `bd` supports metadata on create and update (REQ-420, added).

## Impact

- **Code:**
  - `gitops.py`: `gate_command(i) -> tuple[str, str] | None` (command and source) replaces `_test_line_entry`/`test_line` in `_selected_cmd`, `run_gate` and the fix candidates.
  - `beads.py`: `bd_create(..., metadata=)`, `set_metadata`, `unset_metadata`, `metadata_support(db)` (probed once per database and process), and `write_gate_command(db, tid, cmd)` with the read-back and the `TEST:` line fallback.
  - `pipeline.py`: `proposal_text` without the `TEST:` line; the proposal ticket gets the field.
  - `kinds.py`: plan and replan result processing writes `test_commands`.
  - `agents.py`: the `## Gate command` section; the open-tickets list; `guarded_state`/`restore_ticket` include the `test` field.
  - `doctor.py`: the `bd` flag check.
  - Prompts: `planner.md`, `replanner.md`, `worker.md`, `tester.md`, `proposer.md`.
- **Tests:** offline. Both fake `bd`s (Python and Go, binaries rebuilt per ADR-0005) learn `create --metadata`, `update --set-metadata`/`--unset-metadata` and a `metadata` object in `show --json` and `list --json`. The fake agent's planner writes `test_commands` for its tickets and keeps one ticket with a description `TEST:` line for the fallback. `tests/unit` covers the accessor, the entry check and the prompt section; `tests/integration` covers the writes, the read-back fallback, the guard and the doctor check with the fake `bd`.
- **Invariants:** no push, tag or branch move is added; merges still go only through `merge_into`; hooks never stopping the loop is untouched; a failing metadata write never stops the loop. The gate command stays the one piece of untrusted ticket data that runs, through `gate_shell` only; it reaches `bd` only as one argument-list element and the shell only as the gate script, as today.
