# Proposal

## Why

After every change, a human or an interactive session works through the same steps by hand. Between 2026-10-15 and 2026-10-19 this happened eight times for orch itself (0.10.0 to 0.16.0): close the covered candidates, run the full gate, build the changelog and release (release branch, merge into `main`, tag, `main` back into `develop`), install the tag, apply the change's `orch.toml` follow-ups, stop orch when idle and restart it on the new version, propose the next batch as an OpenSpec change, `orch plan --change`, write a statistics snapshot. Each round took an hour of session time, waited for the session to be awake, and went wrong twice (an install under a running orch; a skipped `orch.toml` follow-up). With the candidate ranking (0.16.0), orch already knows which batch comes next.

Other projects need the same loop with different steps: deploy to a staging or review environment instead of a release, a human review there, then the next batch.

This change takes the candidate `beads-orch-m62` (change-pipeline). The candidate skill (`beads-orch-b3d`) and deploy/review steps (a new candidate) stay out of scope.

## What Changes

- **A pipeline per repo:** an ordered list of steps in `[repos.<db>.pipeline] steps` that orch runs when a change has been merged into the base branch and nothing of it is open. Absent section: no pipeline, as today.
- **Built-in step kinds:**
  - `close-candidates`: close the candidates the change names (its proposal's candidate ids), with the merge commit.
  - `release`: for towncrier projects, the version from the fragment types (or a configured command), the full gate, a release commit on an orch-owned release branch, merge into the release branch (`main`) and back into the base branch through `merge_into` (compare-and-swap), and a new annotated tag. Never pushes, never moves an existing tag. Opt-in.
  - `command:<name>`: a command from `[repos.<db>.pipeline.commands]`, run through the gate shell in an orch-owned worktree of the base branch, with the placeholders `{version}`, `{change}`, `{tag}` filled by orch only; ticket text never becomes part of a command.
  - `human:<name>`: create a human-task ticket with the step's text and wait until it is closed.
  - `restart-self`: re-execute orch with the same command line when it is idle (for workspaces that develop orch: after an install step).
  - `propose`: take the next batch (see below) and run the `propose` role, which writes the OpenSpec change (or Spec Kit feature) from the batch's candidates on a `docs/` branch; orch validates it with the repo's validate command and merges it like a ticket.
  - `approve-proposal`: wait for `orch approve <proposal ticket>` (default on).
  - `plan`: `orch plan --change <name>` for the merged proposal and a note on the candidates.
- **Plugins can register step kinds;** a failing step holds the pipeline with `needs-human` and never stops the loop.
- **Which batch is next:** with `[candidates] autonomy = 3` (allowed only when a pipeline is configured), the first batch of the stored ranking (pins and expedited first); otherwise the pipeline waits at `propose` until the human runs `orch pipeline start <batch>`.
- **`orch pipeline`** shows the current step per repo, and `start <batch>`, `pause`, `resume` and `skip <step>` control it.

## Capabilities

### New Capabilities

- `change-pipeline`: the configured steps after a change merge, the built-in step kinds, batch selection, holds on failures, and the `orch pipeline` command.

### Modified Capabilities

- `candidate-ranking`: "Autonomy levels" allows level 3 when a pipeline is configured for the repo; level 3 lets the pipeline take the top batch without `orch pipeline start`.

## Impact

- **Code:** a new `pipeline.py` (state machine, step registry, built-in kinds), the loop (one pipeline tick per pass when idle), `gitops` (release branch moves through `merge_into`, tag creation), a `propose` kind with a bundled prompt, `cli.py` (`pipeline`), config validation.
- **Config:** `[repos.<db>.pipeline]` with `steps`, `commands`, `release_branch` (default `main`), `version_command`; `[candidates] autonomy = 3`; templates with a commented minimal pipeline (`close-candidates`, `propose`, `approve-proposal`, `plan`).
- **Rules (ADR, AGENTS.md):** the non-negotiable on branch moves gains the release branch for the `release` step and the creation of new tags; pushing stays forbidden. Must-do 6 (agents ask before tags and releases) is unchanged: only orch's `release` step creates tags.
- **Security:** commands come only from the operator's config, run as argument lists or through the gate shell like the gate, with placeholders filled from orch's own values; the `propose` agent's output is untrusted and goes through validation, review and merge like any ticket.
- **Docs:** README, `docs/architecture.md`, `docs/extending.md`, an ADR, `CONTRIBUTING.md` (releases).
- **Out of scope:** deploy and review-environment steps, statistics snapshots written by an agent, pushing.
