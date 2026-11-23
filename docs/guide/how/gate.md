# The gate
Features: `acceptance-gate`, `gate-backends`

## What it does

The gate is the test command orch runs on a ticket's committed work before it accepts the work, and again on the merge result before it merges. The ticket's gate command (metadata `test`), else `attempt_test_command`, else `test_command`, is the command. A gate that already passed on the same tree is not run again.

## When it acts

After every `done` result of a work ticket (the attempt gate) and when a unit is approved for merge (the merge gate). `gate_setup` runs first in the same shell. A code failure counts an attempt and reopens the ticket; an environment failure adds `needs-human`. A repo's `fix_command` runs before the commit the attempt gate tests: [The fix command](fix-command.md).

## What you see

- The failing tests and an output tail in the ticket's notes.
- A reused result is marked as reused in the journal and the review ticket.
- An attempt pass no longer skips the merge gate: the merge gate runs the full command, and only an earlier full-scope pass on the same tree is reused (ADR-0180).
- `orch gate run` replays the gate orch would run and moves nothing.

## What you can decide

- `test_command` and `gate_setup` set the command and its setup; `gate_rules` choose a command by changed paths; `reuse_gate_results` switches reuse off.
- `general.gate_shell` sets the shell that runs the command; `gate_backends` replaces the shell for a stage.
- `general.gate_hang_idle_s` and `general.gate_hang_factor` tune the hang check: a local gate whose process group uses almost no CPU for `gate_hang_idle_s` seconds, after `gate_hang_factor` times its usual duration (or at once when there is no estimate), is stopped like a timeout; `0` turns it off. A flaky-gate rerun is also stopped, busy or not, once it has run longer than `gate_hang_factor` times its usual duration (at least 60 s); the log and finding then say it ran past its bound instead of naming idle CPU.
- `standalone_test_command` and `base_gate_every` let a ticket merge into the base branch run a cheaper command, with a full base gate after every few such merges: [Gate selection](gate-selection.md).
- Keys: [Configuration](../../reference/configuration.md). Command `gate`: [CLI](../../reference/cli.md).

## Details

[ADR-0011](../../adr/0011-gate-setup-and-gate-shell.md), [ADR-0013](../../adr/0013-gate-stages-reuse-and-rerun.md), [ADR-0079](../../adr/0079-gate-backends.md), [ADR-0108](../../adr/0108-gate-runtime.md) and the specs [acceptance-gate](../../../openspec/specs/acceptance-gate/spec.md) and [gate-backends](../../../openspec/specs/gate-backends/spec.md). Reruns: [Flaky tests](flaky-tests.md).
