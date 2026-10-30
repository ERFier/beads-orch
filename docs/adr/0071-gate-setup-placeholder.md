# ADR-0071: The worker and tester prompts name the repo's gate setup (`$GATE_SETUP`)

Status: Accepted · Date: 2026-10-29 · Ticket `beads-orch-g0qm` · Builds on ADR-0037 (question triage; its rejected option (b) and follow-up), ADR-0004

## Context

- orch runs the repo's `gate_setup` (`orch.toml` `[repos.<name>]`, for example the activation of a gate venv) in the same shell before every gate command. The agent's own shell does not get it.
- On 2026-10-29 three agents (`beads-orch-cmtm.11`, `beads-orch-kh0z.12`, `beads-orch-kh0z.13`) stopped to ask because their `TEST:` line failed with `No module named pytest`. Each question cost an agent run, an answer run and a restart; each answer was "run the repo's gate_setup first".
- ADR-0037 listed a `$GATE_SETUP` placeholder as a possible follow-up and rejected telling agents to run setup steps from memory, because memory is unreviewed.

## Decision

1. `agents.render_parts` fills a new placeholder `$GATE_SETUP` from the repo's `gate_setup` key. It is operator configuration, like the gate command itself, not agent-controlled text. An unset or empty key renders `(none)`.
2. The bundled `worker.md` and `tester.md` tell the agent to run its `TEST:` line the way the gate runs it: first the gate setup, in the same shell, then the command, from the work tree root; `(none)` means no setup. Their first lines do not change.
3. Prompts that a workspace copied into its own `prompts/` keep working: an unknown placeholder is not substituted in them, nothing else changes. They get the new text only when the workspace takes the bundled prompt.
4. Rejected: an `orch-agent` subcommand that runs the `TEST:` line through the gate shell (a second execution path next to the gate, with environment scrubbing under ADR-0007 and the `TEST:` exception to review); reading setup steps from project memory.

## Consequences

- New: the prompt placeholder `$GATE_SETUP` (documented in `docs/extending.md`). No `orch.toml` key, state field, result-file field, hook event, CLI command, module or dependency; `tests/fakes/` unchanged (the fake agent's `FAKE_HOOK` runs the check). Not BREAKING.
- Migration none. Rollback reverts the prompt text and the placeholder.
- Tests: `tests/unit/test_prompts.py` (configured and unset values render exactly) and `tests/integration/test_gate_setup_prompt.py` (a fake worker takes the setup from its rendered prompt and runs a `TEST:` line that needs it, without asking).
