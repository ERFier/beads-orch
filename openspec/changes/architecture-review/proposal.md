# Proposal

## Why

- **The candidate.** `beads-orch-uavf1` (user input 2026-11-06) asks for a periodic, read-only review of the whole repo's architecture, started by orch on deterministic triggers. The user wants to review its result personally: by default it waits for a human.
- **No role asks the global question today.** The `arch` role runs only when a planner files a `role:arch` ticket, for one decision of one change. Reviewers judge diffs. The debt checks that exist measure one thing each: gate time (ADR-0028, `gate-debt`), the test budget of a change (ADR-0029, `test-debt` candidates) and flaky tests (ADR-0113, `flaky-debt`). None of them looks at the structure.
- **The cost of not asking.** The architecture debt behind ADR-0119 (accepted 2026-11-05) was found by one interactive session in about 5 minutes once someone asked. By then `cli.py` had 4158 lines and `gitops.py` 3615 (2026-11-01). Six bugs with one root cause had each been fixed locally (`beads-orch-lrgb`, `hfyu`, `rbf5`, `axhm`, `5bu2`, `x6g9`). The rework took 17 candidates.
- **What exists to build on.** Domain events with an outbox and subscribers in `app/reactions.py` (REQ-581 to REQ-607): a change merge publishes `UnitMerged` and a release publishes the run event `released`. A ticket record's `human_approval` field makes a unit wait for `orch approve` whatever the repo's approval mode (ADR-0026, used by `approve-proposal`). `ensure_ticket` with an orch-key creates a ticket once.

Candidates: beads-orch-uavf1

Coverage: beads-orch-uavf1 partial: the bug-cluster trigger and the inputs of detectors not built yet (duplicate code paths, module boundary violations) join through the trigger function and the input of this change when `beads-orch-9gxbb` and `beads-orch-ypmp` land; the per-operator review level comes with `beads-orch-njiqa`

## What Changes

- **Settings (REQ-696).** A new per-repo table `[repos.<db>.architecture_review]`. Unset, the review is off. It turns on with `every` (a review after that many change merges) or `on` (`"release"`, `"debt"`).
- **Triggers (REQ-697).** The subscriber `architecture-review` counts change merges into the base and records release events. One function `request_review(db, reason)` records a debt signal. The gate-debt, flaky-debt and test-debt checks call it when they create a ticket. Later detectors and bug clustering call the same function.
- **One review ticket at a time (REQ-698).** Once per pass, orch files `Architecture review of <repo>` when a trigger is due and at least one change merged since the last review. The ticket has the labels `architecture-review`, `branch:docs` and `role:<role>`. With `approval = "human"` (the default) it waits for `orch approve`.
- **Prepared input (REQ-699).** orch writes the input into the ticket as one escaped JSON block, with a fixed cap per part: file sizes, gate and flaky trends, open debt tickets, ADRs and decision records of the period, closed bugs, and the structural-debt candidates already filed. The agent reads the code itself in its worktree.
- **A bundled prompt (REQ-700).** `architecture-review.md` is rendered for tickets with the label `architecture-review`, whatever the role's prompt. Its first line is new, and the fake agent recognises it.
- **Read-only apart from one file (REQ-701).** The agent may change only the target document (default `docs/architecture-target.md`). Any other changed path fails the attempt. A review that changes nothing still ends in one commit, so the human sees it in `orch pending`.
- **Structural-debt candidates after approval (REQ-702).** The result field `structural_debt` (at most 5 findings) is validated and shown in the ticket's notes. orch files each finding as a candidate labelled `openspec-candidate` and `structural-debt` only when the review ticket merges. A rejected review files nothing.
- **Never stops the loop (REQ-703).** Every step catches and logs its errors.
- **Docs.** ADR-0164, the guide page `docs/guide/how/architecture-review.md` with the feature `architecture-review`, the configuration, label, result-file and prompt references, `docs/architecture.md` and `docs/extending.md` (how a detector requests a review), and a changelog fragment.

New:
- `orch.toml` keys: `repos.*.architecture_review.every`, `.on`, `.role` (default `arch`), `.target` (default `docs/architecture-target.md`), `.approval` (`"human"` default, or `"repo"`);
- state: the section `architecture_review` (per repo: change count, requests, the last ticket and its time) and the ticket record field `structural_debt`;
- Beads labels: `architecture-review`, `structural-debt`;
- result-file field: `structural_debt` (list of `title`, `details`, `files`);
- bundled prompt: `architecture-review.md`;
- feature: `architecture-review`;
- modules: `services/archreview.py`, `app/archreview.py`.

No new CLI command, hook event or dependency. No saving is claimed.

Out of scope:
- Clustering bugs and new debt detectors (`beads-orch-9gxbb`, `beads-orch-ypmp`). They call `request_review` and add their results to the input when they land.
- Reserving change slots for structural debt (`beads-orch-qy169`). This change only sets the `structural-debt` label it will read.
- Per-operator review levels (`beads-orch-njiqa`). Until then `approval` is a repo setting.
- Sandboxing the agent by profile (`beads-orch-lho5`). The path check is the only enforcement.
- A command to start a review by hand.
- Reviews of the system repo or across repos. Each repo is reviewed alone.

## Capabilities

### New Capabilities

- `architecture-review`:
  - The architecture review is configured per repo (REQ-696).
  - Change merges, releases and debt signals request a review (REQ-697).
  - orch files one review ticket at a time (REQ-698).
  - The review ticket carries bounded, escaped input (REQ-699).
  - The review has its own bundled prompt (REQ-700).
  - The review changes only the target document (REQ-701).
  - Structural-debt findings become candidates when the review merges (REQ-702).
  - The architecture review never stops the loop (REQ-703).

### Modified Capabilities

(none)

## Impact

- **Code:**
  - `services/archreview.py` (new): the trigger decision, the input from given values with its caps, the validation of `structural_debt`, and the description texts. Pure.
  - `app/archreview.py` (new): `request_review`, filing the ticket each pass, reading the input data, filing candidates. It registers the feature and is listed in `hooks.BUILTIN_FEATURE_MODULES`.
  - `app/reactions.py`: the subscriber `architecture-review`.
  - `config.py`, `confkeys.py`: the table and its validation.
  - `kinds.py`: prompt selection by label, the path check, the empty commit and the stored findings.
  - Callers of `request_review`: the gate-debt check in `loop.py`, `flakydebt.py`, the test-debt filing in `gitops.py`.
  - `prompts/architecture-review.md` (new); `tests/fakes/agent` recognises it.
- **Tests:** unit tests for the service, config and feature; integration tests for the triggers, the filing, the path check and the candidates; one e2e test of the whole flow with the fakes.
- **Invariants:** no push, no tag. The base branch moves only through the normal merge of the review ticket (`merge_into`). The subscriber never stops the loop (REQ-583). Agent output becomes ticket text only as escaped JSON, and only orch sets labels (design "Invariants").
