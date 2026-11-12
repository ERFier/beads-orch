# ADR-0003: OpenSpec changes, deterministic archiving and delta plans

Status: Accepted · Date: 2026-10-06 · Extends ADR-0002

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0012](0012-change-label-and-ticket-hierarchy.md) (D4): folder finishes only when no descendant of its epic is open; [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) (D4): with integration branches the epic closes after the change merge.

## Context

ADR-0002 added Spec Kit feature folders as planning input. Two needs were not met:

1. **Brownfield, incremental work.** OpenSpec's delta specs and living specs fit changes to existing code better than Spec Kit's feature folders.
2. **Specs change while you learn.** Planning a revised folder again planned everything from scratch, and the coverage check even demanded every task again, so duplicates were inevitable.

There is also a reported OpenSpec bug: the archive skill could move a change to the archive without merging its delta specs.

## Decision

1. **One generic layer.** `specs.py` handles references, format detection on the base branch, coverage, recording and delta plans. Format adapters (`openspec.py`, `speckit.py`) only parse their own files and render their prompt section.
2. **Planning is recorded per folder:** the task texts, the base commit and the task → ticket mapping. Planning a recorded folder again is a delta plan. The planner gets the task delta, the existing tickets and the git diff, and only plans the change. The coverage check applies to the delta.
3. **OpenSpec changes are archived by the dispatcher, never by an agent.** A built-in kind (`openspec-archive`) runs the configured CLI command in a worktree. It checks that the delta specs reached `openspec/specs/` and runs the validator, and the result goes through a branch and the normal approval.
4. **Finished folders close their epic.** For Spec Kit that happens when all tickets are merged; for OpenSpec, after the archive is merged.

## Rejected alternatives

- **Re-plan from scratch and deduplicate afterwards.** Duplicates are only detectable by guessing; recording the mapping is exact.
- **Letting an agent run `/opsx:archive`.** Not deterministic, and exactly where the reported bug lives.
- **Updating the living specs directly on the base branch.** That bypasses review; the archive commit goes through approval like code.

## Consequences

- The dispatcher state now holds per-folder records (`specs` in `state.json`). Losing them turns the next plan of a folder into a full plan again.
- The OpenSpec CLI flags are configuration (`openspec_archive`, `openspec_validate`), so new OpenSpec versions need no code change.
- Prompts for both formats and the delta are overridable fragments. Their section headings are part of the contract with the test fake.
