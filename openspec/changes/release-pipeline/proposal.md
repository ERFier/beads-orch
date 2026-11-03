# Proposal

## Why

- **Releases are made by editing `orch.toml` at the right moment.** Since 2026-10-29 (user decision) orch does not release after every change. `release`, `command:install` and `restart-self` are steps of the per-change pipeline (ADR-0026). To release, the supervisor puts the three steps back into `[repos.beads-orch.pipeline] steps` before the chosen change merge and takes them out after that run's release. The `orch.toml` history shows the round trip for each of the last releases:
  - `2eadebe6` / `6f7e76a1` for v0.46.0;
  - `b1e62988` / `17dc212a` for v0.47.0;
  - `1dca44b5` / `83b251e6` for v0.48.0, which was "finished by hand" (comment in `orch.toml`, 2026-11-03).
- **The timing goes wrong.** The candidate reports that 0.47.0 was held for 4 hours at the merge back. Bug `beads-orch-utbq` (2026-10-31): a run started with `command:install` but without `restart-self` held at `follow-up` and stopped `orch run`. A run keeps the step list of its start, so a late edit does not reach a running run.
- **A release cannot be started on its own.** `orch pipeline start <batch>` starts a run at `propose`. There is no way to release what is on `develop` without a change merge.
- **A release hold holds the next change.** One state machine per repo runs the release and the proposal of the next batch one after the other. While `release` is held, `propose` and `plan` wait (the candidate, item 5).
- **User input of 2026-11-02:** a separate release pipeline that can be started at any time. The change pipeline and any merge can trigger it, and a release-after-merge flag on a ticket triggers it. The user expedited the candidate together with `beads-orch-qgqn`.
- **No saving is claimed.** This change claims no time saving and no fewer holds. It gives the release its own state machine and triggers. The Workflow follow-up checks that the next releases need no edit of `orch.toml`.

Candidates: beads-orch-8cs4

This change takes the candidate `beads-orch-8cs4`.

## What Changes

- **A release pipeline per repo (REQ-510).** New optional table `[repos.<db>.release]` with `steps`, `commands`, `human`, `release_branch`, `version_command` and `timeout_s`.
  - Allowed steps: `release` (required), `command:<name>`, `human:<name>`, `restart-self`, `follow-up` and plugin step kinds.
  - The order rules of the change pipeline apply: `command:install` is directly followed by `restart-self`, and `follow-up` comes after `release`.
  - Commands may use only `{version}`, `{tag}` and `{repo}`.
  - It runs in the same loop pass as the change pipeline, one step per pass, with its own state entry, hold ticket and requests.
- **Requests and runs (REQ-511, REQ-512).** A release run is requested by `orch release start`, by the new change-pipeline step `trigger-release`, or by a flagged merge.
  - Requests made before the run starts give one run.
  - A request during an active run gives exactly one more run after it.
  - The run releases the base tip at its start: every fragment merged until then. Without fragments it is done with `nothing to release` and makes no tag (the existing rule of REQ-286).
  - The `release`, `command:` and `restart-self` steps keep their rules (REQ-285, REQ-286, REQ-287, the claim of ADR-0052, the agent hold of REQ-154 (i)).
- **Follow-up versioning across the two pipelines (REQ-513, REQ-520).**
  - A release run's `follow-up` step versions only the recorded `(unreleased)` follow-ups whose change is contained in its tag.
  - The change pipeline's `follow-up` step names a tag that already contains the change instead of `(unreleased)`.
  - A record keeps the run's commit.
- **The release-after-merge flag (REQ-514, REQ-515).** `orch release after <id> [--off]` sets or removes the issue metadata `release_after_merge`. A flagged ticket requests a release once:
  - a direct ticket when its merge into the base is done;
  - a work ticket of a change when the change merge is done;
  - a change ticket right before orch closes it.
- **Separate holds and controls (REQ-516, REQ-517).**
  - `orch release pause|resume|skip <step>` controls only the release pipeline. `orch pipeline` keeps controlling only the change pipeline.
  - A held release names its own hold ticket `Release pipeline of <db> held at <step>`.
  - `orch release` (and `--json`) shows the run, what requested it, a pending request and the last tag.
- **Deprecation, not removal (REQ-518, REQ-519).**
  - `release` in `[repos.<db>.pipeline] steps` keeps working, with a deprecation warning at load and in `orch doctor`.
  - Listing it there and also having `[repos.<db>.release]` does not load.
  - `trigger-release` without `[repos.<db>.release]` does not load.
- **Docs.**
  - ADR-0103 (amends ADR-0026, ADR-0050 and ADR-0073).
  - `docs/extending.md`, `docs/architecture.md`, `docs/guide/operations.md` and `docs/guide/candidates.md`; the procedure "edit `orch.toml` before and after a release" is removed from the docs.
  - AGENTS.md: the release widening names both pipelines.
  - The security docs: REQ-510 to REQ-520 and R-202.
  - Fragments: `added` for the release pipeline and `changed` for the deprecation.

New:
- `orch.toml`: the table `[repos.<db>.release]` and its keys, and the step kind `trigger-release`.
- State: the sections `release_pipeline`, `release_requests` and `release_triggers`, and the field `commit` of an `unreleased` record.
- The command `orch release` with `start`, `after`, `pause`, `resume` and `skip`.
- The issue metadata key `release_after_merge`.
- The journal line type `release-pipeline`.
- The Feature `release-pipeline`.

No new result-file field, hook event, label, role or dependency.

Not breaking:
- A configuration without `[repos.<db>.release]` behaves as today, including `release` in the change pipeline (with a warning).
- An old state without the new sections loads unchanged, and an `unreleased` record without `commit` is versioned as today.
- No step is removed.

Out of scope:
- Removing `release` from the change pipeline. That needs its own ADR and a `removed` fragment after the deprecation.
- Pushing releases or tags (ADR-0026 Decision 6 stays).
- A time-based release schedule, or a debounce delay for flagged merges.
- Bug batches with a release (`beads-orch-qgqn`, already merged as ADR-0097). A bug batch merge counts as a change merge, so `trigger-release` and the flags work for it unchanged.
- Updating the supervisor handover file outside this repo. That is in the Workflow follow-up.

## Capabilities

### New Capabilities

- `release-pipeline`: the release pipeline per repo, its requests and runs, the release-after-merge flag, its holds and `orch release` (REQ-510 to REQ-517).

### Modified Capabilities

- `change-pipeline`: ADDED "The trigger-release step requests a release" (REQ-518), "Release steps in the change pipeline are deprecated" (REQ-519) and "A follow-up names the release that already contains its change" (REQ-520). No existing requirement changes its text.

## Impact

- **Code:**
  - `src/beads_orch/pipeline.py`: the state machine runs one entry per pipeline kind. The release pipeline adds the section, requests, triggers, the step `trigger-release`, the follow-up containment and the restart per pipeline.
  - `src/beads_orch/config.py` and `src/beads_orch/confkeys.py`: the table, the checks and the catalog entries.
  - `src/beads_orch/gitops.py` (`do_merge`) and `src/beads_orch/specs.py` (`_finish`): the flag writes a trigger.
  - `src/beads_orch/beads.py`: the metadata key.
  - `src/beads_orch/cli.py`: `orch release`, refusals in agent runs, help and completion.
  - `src/beads_orch/state.py`: the dict sections.
  - `src/beads_orch/loop.py`: the tick and the restart.
  - `src/beads_orch/journal.py`: the line type.
- **Tests:** unit tests for the configuration, the state entry, requests and triggers, the containment and the CLI; integration tests with temporary git repos and the fake `bd` for a release run, a flagged merge and a held release beside a change run; one e2e flow (the loop releases after a flagged merge while the change pipeline proposes).
- **Invariants:** no push and no tag move are added. Branches move only through `merge_into` and the release step's existing compare-and-swap rules. Hooks and pipeline ticks never stop the loop. The flag is never executed; it only requests a run of steps the operator configured.
