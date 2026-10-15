# Proposal

## Why

Two parts of how orch lands work in git get in the way more the more orch does.

- **A change lands in pieces (`beads-orch-6ld`).** Every ticket gets a branch from the base branch and is merged into it on its own. A change planned into 10–20 small tickets lands in `develop` one ticket at a time, over hours. In between, `develop` holds a half-built feature. Each step passes the gate, but the feature is incomplete. With `require_approval`, the human approves every small piece separately (each with a full merge gate) and never sees the feature as a whole. The pieces also run into each other. On 2026-10-14, 6 of the 16 tickets of `4ie` and `79i` that were not first time right were sent back after merging `develop`: their gate failed on code another ticket of the same change had just merged (`docs/run-statistics.md`).
- **orch merges in the human's working copy (`beads-orch-27o`).** `gitops.do_merge` runs `git merge --no-ff` in the repo's main checkout and needs it on the base branch with no uncommitted tracked changes. Today that only works because the human works in `.human-worktrees`. When the human switches the main checkout to another branch, every merge is held with `needs-human` (observed 2026-10-09 with `782.27`). When it is on the base branch, merges land in the middle of the human's session. Before a multi-repo project starts, where people work in several checkouts, orch must stop touching them.

## What Changes

- **Merges without a checkout (all repos, always).** orch builds the merge commit with git plumbing from the ticket branch's tree. The ticket branch already contains its target (`base-sync`). orch then moves the target branch with a compare-and-swap ref update. The main checkout is no longer used, except in one case: when it has the target branch checked out, orch fast-forwards it only if it is clean, and otherwise holds the merge as today. A main checkout on another branch no longer blocks merges.
- **One integration branch per change (opt-in per repo, new key `integration_branches`).** For a ticket that belongs to a planned OpenSpec change or Spec Kit feature, orch:
  - creates the branch `feature/<change>` from the base branch the first time a ticket of the change needs a worktree;
  - starts the change's ticket branches from it, and gives prompts, reviews and gates it as `$BASE`;
  - merges each reviewed ticket into it after the full merge gate, without asking for approval;
  - merges the base branch into it before each ticket worktree is created and before each ticket merge. A conflict there holds the change with `needs-human`.
- **One change merge.** When every ticket of a change, including its archive ticket, is merged into the integration branch, the epic becomes `ready-to-merge` for `feature/<change>` → base. It runs the full merge gate and follows `require_approval`: one `orch approve <epic>` per change, or automatic. orch closes the epic after that merge, not after the archive.
- **Unchanged without the key:** tickets of repos without `integration_branches`, and tickets that belong to no change, are merged into the base branch as today, only now without the checkout.
- **Visibility:** `orch status` lists open integration branches with their change, the number of open tickets and whether the change waits for approval or a human.

## Capabilities

### New Capabilities

- `merge-mechanics`: how orch moves a target branch on a merge without using a working copy, and when it may touch a checked-out target.
- `change-integration`: integration branches per change, how a change's tickets use them, how the base is kept current, and the single change merge.

### Modified Capabilities

- `environment-failures`: a main checkout on another branch is no longer an environment reason. Uncommitted tracked changes count only when the main checkout has the merge target checked out.
- `spec-planning`: with integration branches, a change is finished, and its epic closed, only after the change merge into the base branch.

## Impact

- **Code:**
  - `gitops.py`: the merge commit and ref update replace the `git merge` in the main checkout; `worktree` start point; a ticket's base; integration branch creation and sync; `do_merge` for epics.
  - `specs.py`: change completion waits for the change merge.
  - `kinds.py`/`loop.py`: the epic as a merge unit, and `ready-to-merge` on epics.
  - `agents.py`: `$BASE` is the ticket's base.
  - `cli.py`: `approve <epic>`, status block.
  - `config.py`: the `integration_branches` bool.
- **Config:** new optional per-repo key `integration_branches` (default `false`), documented in `docs/extending.md`, plus a commented example in the templates. Turning it on for this repo is a human follow-up after the release.
- **Docs:**
  - `docs/architecture.md`: a ticket's life, merging, and the security model (no writes to the human's checkout).
  - ADR-0019. It amends ADR-0012 Decision 4, because the epic now closes after the change merge, and records that orch never runs a merge in a checkout it does not own.
- **Behaviour change:** merges no longer need the main checkout on the base branch. With the key set, `develop` receives whole changes, and `require_approval` asks once per change.
- **Out of scope:**
  - risk-based approval rules (`beads-orch-xfl`);
  - a ticket that resolves a base conflict on the integration branch (for now a human resolves it);
  - integration branches for delegated multi-repo work packages;
  - pushing.
