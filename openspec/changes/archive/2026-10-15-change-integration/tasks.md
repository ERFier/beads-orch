# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0019-integration-branches-and-merges-outside-the-checkout.md` with design Decisions 1–7 and the rejected alternatives (an orch-owned worktree with `git merge`; `merge-tree`). Add its line to `docs/decisions.md`. Verify: the ADR follows the format of ADR-0015.

## 2. Merges without a working copy

- [ ] 2.1 Add `gitops.merge_into(db, branch, target)` (design Decision 1) and use it in `do_merge` instead of `git merge` in the main checkout. Remove the "main checkout on another branch" check.
  - Verify with tests on temporary repos, covering every merge-mechanics scenario:
    - the main checkout is on another branch with changes, and the target moves while the checkout stays byte-identical;
    - on the base branch and clean, the checkout is fast-forwarded;
    - on the base branch with tracked changes, the merge is held as `checkout`;
    - a concurrent commit makes the ref update fail;
    - only `refs/heads/<base>` and orch's integration branches are ever updated (assert on the git calls).
- [ ] 2.2 Update the environment-failures behaviour and its tests (a main checkout on another branch is no longer a hold), and the existing flow tests that set up the main checkout.
  - Verify: the full suite passes.

## 3. Integration branches

- [ ] 3.1 Add the per-repo key `integration_branches` (bool, default false), `ticket_base`, and `integration_branch` with a ref-format check (Decisions 2 and 3). Set `rec["integration"]` at `record_plan` when the key is on.
  - Verify with unit tests: config validation, membership by the record and by the epic prefix, and a ticket without a change.
- [ ] 3.2 Use `ticket_base` for the worktree start point, `ensure_base`, `send_back`, `commit_subject`, `$BASE` and the merge target. Create the integration branch on first use.
  - Verify with flow tests using the fake agent:
    - the first ticket of a change creates `feature/<name>`;
    - its reviewed ticket merges into it without `orch approve` in a repo with `require_approval = true`;
    - `develop` is unchanged;
    - `$BASE` in the rendered worker prompt is the integration branch.
- [ ] 3.3 Add `sync_integration` before worktree creation and before ticket merges, with the conflict hold on the epic and its clearing (Decision 3).
  - Verify with flow tests:
    - another change landed on `develop`, and the integration branch contains it before the next ticket;
    - on a conflict, no ticket of the change is dispatched or merged, the epic gets `needs-human` with the paths, and after a manual merge the hold clears.

## 4. Change merge

- [ ] 4.1 Make the epic the merge unit after the archive ticket (Decision 4): `ready-to-merge` on the epic, the merge gate on the integration branch, `merge_into` into the base, deleting the branch and closing the epic. Update `sync_specs`/`_finish` for the modified spec-planning requirement.
  - Verify with an end-to-end flow test: a planned change with two tickets and its archive ticket ends with one change merge into `develop` after one `orch approve <epic>`; the epic closes only then. A failing change merge gate holds the epic with `needs-human`.
- [ ] 4.2 Add the "Changes:" block to `orch status` (Decision 6).
  - Verify with a status test showing a change with open tickets, a change waiting for approval and a held change.

## 5. Docs

- [ ] 5.1 Document `integration_branches` and the change merge in `docs/extending.md` and `docs/architecture.md` (a ticket's life, merging, security model: no writes to the human's checkout except a clean fast-forward). Add a commented example to both templates. Add `changelog.d/+change-integration.added.md` and `changelog.d/+merge-mechanics.changed.md`.
  - Verify: `orch init` output loads, and `towncrier build --draft --version 0.0.0` lists both fragments.

## 6. Integration

- [ ] 6.1 Run the full gate `ruff check . && ruff format --check . && python -m pytest -q` and `openspec validate change-integration --strict`.

## Workflow follow-up

- After the release, the human sets `integration_branches = true` for `beads-orch` in this repo's `orch.toml`. The first change planned after that runs on `feature/<change>`.
- After archive, close `beads-orch-6ld` and `beads-orch-27o`.
