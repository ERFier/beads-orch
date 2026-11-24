# ADR-0181: The gate command comes only from the metadata key `test`

Status: Accepted · Date: 2026-11-14 · Candidate `beads-orch-tis1u` · Ticket `beads-orch-tis1u.1` · User decision `beads-orch-aqeys` (2026-11-13)
Amends: ADR-0082 D2, D3, D4, D5, D7, D8; ADR-0011 D2, D4; ADR-0026 D8; ADR-0029 D7; ADR-0033 D2, D4; ADR-0038 D1; ADR-0040 D1; ADR-0078 D1; ADR-0113 D5; ADR-0164 D4; ADR-0166 D4
Supersedes: none

## Context

ADR-0082 moved a ticket's gate command into the Beads issue metadata key `test` and kept the description line starting with `TEST:` as a fallback in both directions: the gate reads the first `TEST:` line when the key is missing, and the gate-command writer prepends a `TEST:` line when the key cannot be written or does not read back. ADR-0082 left "ending the description fallback" to a later change with its own ADR, after a count showed the fallback unused.

The count is in. Of 225 open tickets in this repo on 2026-11-13, one carries a `TEST:` line, and that ticket also has the key `test`, so the line is never read. On 2026-11-13 the user decided (`beads-orch-aqeys`) that the gate command is the metadata key `test` only, and that still reading or writing a `TEST:` line is a bug.

The fallback is not free. Because any description line starting with `TEST:` (any case) could become a command that runs in the gate shell, several accepted decisions carry guards whose only purpose is that no line orch writes starts with `TEST:`:

- ADR-0011 D2 (the trust note names the `TEST:` line as the command) and D4 (the merge gate falls back to the ticket's `TEST:` line);
- ADR-0026 D8 (orch writes the proposal ticket's `TEST:` first line and argues that no JSON line can imitate it);
- ADR-0029 D7 ("No `TEST:` line" in the test-debt candidate);
- ADR-0033 D2 (fix candidates match through the `TEST:` line) and D4 (the replan context row shows `TEST: <test>`; the replanner step names the `TEST:` line);
- ADR-0038 D1 (conflicted paths stay inline "so no line starts with `TEST:`");
- ADR-0040 D1 (the attempt check runs before "the `TEST:` line");
- ADR-0078 D1 (the planner's examples, already moved by ADR-0082 D4, still say "omit for documents-only tickets" of a line);
- ADR-0113 D5, ADR-0164 D4 and ADR-0166 D4 (fixed ticket texts state that they have no `TEST:` line).

ADR-0082 D2, D3, D4, D5, D7 and D8 define the fallback itself: the read order, the write fallback, the planner wording, the prompt section's `TEST:` prefix, the behaviour of a bd without metadata, and the security-model exception "else the first `TEST:` line of its description". Agents, the bundled prompts and the fake agent still speak of "the `TEST:` line" and "the `TEST:` command".

ADR-0179 fixes the closed set of metadata keys orch writes; `test` is in it and stays, with the same writers and removers. This ADR does not change that set.

This is a change to accepted ADRs and to the security model's single exception (ADR-0174 Decision 1).

## Decision

### Decision 1: The gate command is the metadata key `test` only

A ticket's gate command is the string value of its Beads metadata key `test`, stripped of spaces and surrounding backticks as ADR-0082 D2 step 1 says. A description line starting with `TEST:` (any case, any indentation) is ordinary text: orch never reads it as a command, never runs it and never treats a ticket as "having a gate command" because of it. Every place that asks whether a ticket has a gate command (the attempt gate, the merge gate's last fallback of ADR-0011 D4, the gate-rule condition, fix-candidate matching of ADR-0033 D2, the replan context of ADR-0033 D4, the prompt section of Decision 5) asks the metadata key through the one gate-command accessor.

A missing key, or a `test` value that is not a string (logged once, as ADR-0082 D2 step 3 says), means the ticket has no gate command: the attempt gate uses the repo's attempt command, and the merge gate is unchanged.

No migration: the one open ticket with a `TEST:` line in this repo also has the key. Workspaces with hand-written tickets that rely on a `TEST:` line set the key with `bd update <id> --set-metadata test=<command>`.

### Decision 2: Writing a gate command writes only the key, with read-back; failure holds the ticket

The gate-command writer, called by the plan step (a checked `test_commands` entry, ADR-0082 D4) and the change pipeline's propose step (the proposal ticket, ADR-0026 D8), writes the key `test` and reads it back as ADR-0082 D3 steps 1–3 say. It never writes, prepends or edits a description line.

If bd has no metadata support, the write fails, or the value does not read back identically, the writer removes its own write when there was one (ADR-0179 D1, unchanged), and the caller holds the ticket visibly: the ticket gets `needs-human` and a note naming the reason (`no metadata`, `write failed` or `value did not read back`), and the step logs `<tid>: gate command not stored (<reason>); held`. Nothing falls back. A held ticket is never dispatched without its command, so its narrow selection is never silently replaced by the repo's attempt command. Holding never stops the loop and never fails the plan or the propose step; a failing hold write is logged.

The proposal ticket's description holds orch's text only, with no gate line. Its gate command is the validate command, written into the key at creation (`bd create --metadata`, ADR-0082 D3) and read back; a mismatch takes the path above.

### Decision 3: A bd without metadata support is a doctor error

`orch doctor`'s bd check reports `fail` when `--metadata`, `--set-metadata` or `--unset-metadata` is missing (as ADR-0082 D7 already probes), and its message says that orch cannot set gate commands. The once-per-database log line "gate commands stay `TEST:` lines" is replaced by "bd has no issue metadata; orch cannot set gate commands". There is no degraded mode that writes description lines.

### Decision 4: Guards that only kept lines from starting with `TEST:` are dropped or reworded

A guard, check or sentence whose only purpose was that no description line orch writes starts with `TEST:` is dropped (code) or reworded to "the ticket has no gate command" (text). This covers the test-debt candidate (ADR-0029 D7), the resolution ticket (ADR-0038 D1), the debt candidate frame (ADR-0166 D4), the flaky-debt and architecture-review ticket texts (ADR-0113 D5, ADR-0164 D4), the change-security review ticket text, and the proposal text's refusal of a second `TEST:` line (ADR-0026 D8).

Escaping that exists for other reasons stays: fenced and escaped JSON blocks (`ensure_ascii`, escaped newlines), the cleaning of inline values (`one_line`, control characters), option-safe arguments, JSON-only data lines and the refusal of `Spec:` lines in the proposal text. Those protect prompts and other line-based readers, not the gate.

### Decision 5: Prompts and the fake agent speak of "the gate command"

The bundled prompts (`worker`, `tester`, `proposer`, `planner`, `replanner`) say "the gate command", meaning the line under the prompt's `## Gate command` section, instead of "the `TEST:` line" or "the `TEST:` command". The rendered section is the heading `## Gate command` followed by exactly one line holding the command without a `TEST:` prefix (amends ADR-0082 D5). The sentence "a `TEST:` line elsewhere in the ticket text is not the command" becomes "only the line under `## Gate command` is the gate command". The replan context row of ADR-0033 D4 shows `gate: <command>` instead of `TEST: <test>`. The planner keeps handing commands in `test_commands`; the sentence "never start a description line with the gate prefix" is dropped (amends ADR-0082 D4, ADR-0078 D1).

Prompts are part of the contract: the first lines of the prompts do not change, so the fake agent still recognises every role, and the fake agent changes in the same change as the prompts. Its planner no longer creates a ticket with a description `TEST:` line as a fallback case; one ticket keeps such a line together with the key, to prove that the line is ignored.

### Decision 6: Security model

The security model's single exception (ADR-0082 D8) becomes:

> the ticket's gate command: its Beads metadata key `test`

It is still untrusted text, run only through the gate shell in the ticket's worktree, never an argument of another program. Who writes it is unchanged from ADR-0082 D8 and ADR-0179 D1: orch (from its configuration for the proposal ticket, and from a checked `test_commands` entry), humans with `bd`, and any agent with bd access that sets `test` on a ticket other than its run's ticket; the lifecycle guard still restores the run's own ticket. That last path is the same accepted class the risk register records for the `TEST:` line today; it moves from the description to the key and does not widen. Editing a ticket's description can no longer create a gate command, which narrows the surface. The security architect updates the threat model rows and the Requirement index (sibling ticket); this ADR does not edit them.

## Rejected alternatives

- **Keep the read fallback, drop only the write fallback.** Every guard of Decision 4 would stay, and a quoted `TEST:` line in a ticket without the key would still run: the hazard that started ADR-0082.
- **Fall back to the repo's attempt command when the key cannot be written.** It silently widens or narrows what the attempt gate checks, and the planner's selection is lost without anyone seeing it. A visible hold costs one human look on a misconfigured bd, which doctor already reports.
- **Migrate `TEST:` lines into the key automatically.** One ticket in this repo would qualify, and it already has the key; an automatic migration would itself read description text as a command source.
- **Keep the `TEST:` prefix in the prompt section for familiarity.** The prefix is what made quoted lines dangerous; agents would keep quoting it into ticket text.

## Consequences and risks

- **Breaking for workspaces with hand-written `TEST:` lines** (`removed` fragment, written by the implementation tickets): such a ticket without the key now uses the repo's attempt command. The merge gate still runs the full `test_command`, so no unchecked code merges; the attempt gate may run more or fewer tests than intended.
- **Breaking for workspaces with a bd without metadata support:** doctor fails, and planner-created and proposal tickets are held with `needs-human` instead of getting a `TEST:` line. bd 1.3.1 or later is required.
- **Customised prompts** that still say "the `TEST:` line" keep working (the section shows the command), but should take over the new wording.
- **Rollback:** an older orch reads the key first (ADR-0082 D2) and so still finds every command written by this version.
- **Risk:** a ticket held by Decision 2 waits for a human. Mitigation: doctor reports the cause before the loop starts; the note names the reason.
- **Risk:** a third-party tool that writes `TEST:` lines into tickets loses its effect silently. Mitigation: the `removed` fragment and docs/beads.md say how to set the key.
- No `orch.toml` key, result-file field, hook event, label or CLI command is added or removed. `test_commands` and the `## Gate command` section stay; only the section's line format changes.

## Implementation notes (2026-11-14)

- `src/beads_orch/app/gate.py`: `gate_command(i: dict) -> tuple[str, str] | None` returns `(command, "field")` or `None`; delete `_test_line_entry`/`test_line` and every description read. The non-string log stays (`<id>: metadata test is not a string, ignored`), then `None`. The merge command docstring and the attempt selection (`metadata test`, `attempt_test_command`, `test_command`) say "gate command" instead of "TEST: line". The source value `"description"` disappears; callers that log the source keep logging `gate command from field`.
- `src/beads_orch/adapters/beads/bd.py`: `write_gate_command(db: str, tid: str, cmd: str) -> str` returns `"field"` or the failure reason (`"no metadata"`, `"write failed"`, `"value did not read back"`); it unsets its own non-matching write (ADR-0179 table) and never calls `bd update --description`. The `metadata_support` log line reads `<db>: bd has no issue metadata; orch cannot set gate commands`.
- Holding: a helper next to the callers (for example in the application layer that both `app/kinds/plan.py` and `app/pipeline/propose.py` already import) `hold_without_gate(db: str, tid: str, reason: str) -> None` adds `needs-human` and the note `Gate command not stored (<reason>). Set it with: bd update <tid> --set-metadata test=<command>`, logs `<tid>: gate command not stored (<reason>); held`, and catches and logs every bd error. The note never contains the command (it is untrusted agent output for plan entries).
- `src/beads_orch/app/kinds/plan.py`: after `write_gate_command` returns a reason, call the hold helper for that created ticket.
- `src/beads_orch/app/pipeline/propose.py`: `proposal_text` writes no `TEST:` line and drops the `gate_line` parameter and the refusal of `TEST:` lines (the refusal of `Spec:` lines stays); the proposal ticket is created with `metadata={"test": cmd}` and read back; on a reason, the hold helper. Remove the `in_field = metadata_support(db)` branch that writes the description form.
- `src/beads_orch/app/agents.py`: the replan context row shows `| gate: {one_line(cmd, 200) or '-'}` through `gate_command`; the `## Gate command` section renders `f"## Gate command\n{cmd}"`.
- `src/beads_orch/services/debt.py`: drop `_TEST_LINE` and the `ValueError` for lines starting with `TEST:`. `src/beads_orch/services/changesecurity.py`: drop "no line starts with `TEST:`" from the ticket-text docstring and any check behind it. Other modules whose texts say "no `TEST:` line" (debt, flaky debt, architecture review) only change wording.
- Doctor (bd check): keep the three flag probes; the `fail` message names the missing flag and adds "orch cannot set gate commands". `app/cli/pipeline.py` and `app/propagation.py` keep their own `metadata_support` uses unchanged.
- Prompts: `worker.md`, `tester.md`, `proposer.md`, `planner.md`, `replanner.md` per Decision 5; first lines unchanged. Templates `orch.toml` and `orch-workspace.toml`: comments "when a ticket has no TEST: line" become "when a ticket has no gate command (metadata `test`)".
- Fakes: `tests/fakes/agent` planner creates its tickets without description `TEST:` lines and hands their commands in `test_commands`; one ticket keeps `TEST: false` in its description together with a `test_commands` entry `true`, so the end-to-end flow proves the line is ignored. The fake `bd`s are unchanged (they already support metadata and the switches for no metadata and typed values).
- Tests, offline: `tests/unit` for the accessor (a ticket with only a `TEST:` line has no gate command; non-string value), the prompt section format, the debt text without the guard; `tests/integration` for the writer's failure reasons and the hold (note, label, no description write) with the fake `bd` switches, the proposal ticket without a gate line; `tests/e2e/test_flow.py` keeps passing with the changed fake agent. Tests that asserted the description fallback are rewritten to assert the hold or the ignored line, not deleted.
- Docs: `AGENTS.md` (non-negotiable "Agent output is untrusted data": the exception is the metadata key `test`; must-do 2 says "the ticket's gate command"), `docs/architecture.md` (security-model exception, gate sections, debt and proposal descriptions), `docs/beads.md` (setting, showing and removing the key; a `TEST:` line is plain text), `docs/extending.md` (prompt section format), `docs/agents/*.md`. Security documents belong to the security-arch sibling ticket. Fragment `changelog.d/+<ticket>.removed.md` by the implementation ticket that removes the read fallback.
- Migration for workspaces: none beyond a bd with metadata support (bd 1.3.1 or later), which `orch doctor` checks. Hand-written tickets with a `TEST:` line and no key: `bd update <id> --set-metadata test=<command>`. After the merge, the Beads memory `ticket-test-line` is obsolete: `bd forget ticket-test-line`.
