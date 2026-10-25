# Proposal

## Why

- **Every base conflict on an integration branch stops the change until a human merges by hand.** `gitops.sync_integration` merges the base branch into `feature/<change>` in an orch-owned temporary worktree. On a conflict it aborts the merge, stores the paths in `rec["conflict"]`, holds every ticket of the change and puts `needs-human` on the epic: "Merging develop into feature/<change> conflicts in: <paths>. Merge it into feature/<change> by hand; orch continues when feature/<change> contains develop." The orch console log of this repo shows three such stops:
  - 2026-10-17, `feature/run-journal`, `docs/decisions.md`: held 19:07:40, resolved 19:21:11 (hand merge `b3132f8`);
  - 2026-10-22, `feature/agent-prompt-rules`, `docs/decisions.md`: held 20:10:24, resolved 21:16:53 (hand merge `1b97283`);
  - 2026-10-24, `feature/review-quality`, `tests/affected.py`: held 23:41:44, resolved 23:43:10 (hand merge `cca8dc2`). Both sides had added one `READERS` line at the same place. The resolution kept both lines, sorted. A supervisor session made it in a temporary worktree.

  All three were mechanical: both sides appended at the same place in a list file. Each needed an outside session (66 minutes of hold in the second case). More parallel work (candidate `beads-orch-dxl`) makes them more frequent.
- **Ticket branches already have an agent path; the integration branch has none.** For a ticket attempt, ADR-0018 leaves the conflicted base merge in progress in the attempt worktree, tells the agent, and fails the attempt when the merge is still unresolved. ADR-0019 listed "a ticket that resolves a base conflict on the integration branch" as out of scope ("for now a human resolves it").
- **The project goal is that orch supervises itself** (`docs/decisions.md`, 2026-10-24). A mechanical merge conflict is listed there as a gap in orch, not a normal human stop.

This change takes the candidates `beads-orch-7gdd`.

Candidates: beads-orch-7gdd

## What Changes

- **New per-repo key `[repos.<db>] integration_conflict_role`** (string, default `""`). Empty keeps today's behaviour. When it names a role, a base conflict on an integration branch no longer goes to the human. orch creates a **resolution ticket** below the change's epic for that role, at most one per conflict.
- **The resolution ticket is a normal work ticket of the change.** It gets its own branch from the integration branch. Every attempt starts with the merge of the base branch into that branch left in progress, with the conflicted paths and both sides' commits in the ticket. This is the ADR-0018 mechanism, with the base branch as the merge source. orch commits the merge as `Merge branch '<base>' into <integration branch>`. After that the ticket goes through the attempt gate and a required review. It then reaches the integration branch through the existing member merge: the affected (integration-scope) merge gate, then `merge_into`. On the next pass the hold clears, as it does today after a hand merge.
- **Only the resolution ticket and its review are exempt from the hold.** The other tickets of the change stay held until the integration branch contains the base.
- **Review against the automatic merge.** The review prompt of a resolution ticket gets a `## Merge resolution` section built by orch. It names a tree with the automatic merge of the two sides, conflict markers included, which orch writes in a worktree of its own. It also lists every path where the branch differs from that tree, split into conflicted paths and paths beyond the conflict. The base's own commits are not under review.
- **The human is needed only when the agent cannot finish.** The resolver asks a question when the two sides change behaviour incompatibly: to the opus answerer when the specs or ADRs decide it, to the human for a product decision. Otherwise the existing per-ticket bounds apply (attempts with `escalate_to`, send-backs, review rounds) and end in `needs-human` on the resolution ticket. A hand merge still works at any time: orch then closes the open resolution ticket. If the resolution ticket is closed without being merged, orch falls back to today's `needs-human` on the epic, once.
- **New bundled prompt `merge-resolver.md`** with the role marker `**merge resolver**`. The fake agent gets a matching behaviour, controlled by `FAKE_RESOLVER`: `union` (default), `leave`, `ask` or `extra`.
- **`orch status`** adds `resolving in <ticket>` to a held change's line.
- **The planner's role catalog** leaves out every `integration_conflict_role`, like the pipeline's `propose_role`.

New `orch.toml` key: `[repos.<db>] integration_conflict_role`. New state field: `conflict_ticket` in an integration record of `s["specs"]`. No new CLI command, kind, result-file field, hook event, label or prompt placeholder. Not BREAKING for `orch.toml`, state or result files.

Out of scope:
- Conflicts of a member ticket's own branch with the integration branch. ADR-0018 already handles them.
- Conflicts in the change merge into the base branch itself. They cannot happen, because `sync_integration` runs first.
- Delegated multi-repo work packages.
- Routing and triage of questions (change `question-triage`, ADR-0037).
- Parallel dispatch (`beads-orch-dxl`).
- Any change to approval rules.

## Capabilities

### New Capabilities

- `integration-conflicts`: an agent resolves a conflicting merge of the base branch into an integration branch through a reviewed resolution ticket. It covers the key, the ticket's lifecycle, the review input and the fallbacks to the human.

### Modified Capabilities

- `change-integration`: "The integration branch follows the base branch". A conflict goes to the human only while `integration_conflict_role` is empty. Otherwise it goes to a resolution ticket.
- `role-catalog`: "Which roles the catalog lists". Roles named by an `integration_conflict_role` are left out.

## Impact

- **Code:**
  - `config.py`: key check and reader; catalog exclusion.
  - `gitops.py`: resolution ticket creation in `sync_integration`; `resolution_of`; hold exemption in `held_change`, `ticket_worktree` and `do_merge`; episode end in `check_changes`; `auto_merge`.
  - `kinds.py`: merge source and commit subject in `process_work`; review section in `review_prompt`.
  - `cli.py`: the `orch status` Changes line.
- **Prompts:** new `src/beads_orch/prompts/merge-resolver.md`. The first lines of all existing prompts are unchanged.
- **Tests:** offline. Unit tests cover config, catalog and review prompt. Integration tests use temporary git repos and the fake `bd` for creation, hold exemption, episode end and `auto_merge`. Prompt tests cover the new first line. The fake agent gets a resolver behaviour. One e2e flow covers conflict, resolution, review, merge and the cleared hold.
- **Docs:**
  - ADR-0038 and its line in `docs/decisions.md`, plus an amendment note in ADR-0019;
  - `docs/architecture.md` (integration branches, security model);
  - `docs/extending.md` (the key and an example role);
  - the `orch init` templates (a commented key);
  - an `added` changelog fragment.
- **Invariants:**
  - No push.
  - Branch moves only through `merge_into`: the resolution reaches the integration branch only by the member merge. `auto_merge` runs in a detached orch-owned worktree and moves no ref.
  - Hooks never stop the loop: no new event.
  - Agent output stays untrusted: it is reviewed, gated, and limited to its own ticket branch.
