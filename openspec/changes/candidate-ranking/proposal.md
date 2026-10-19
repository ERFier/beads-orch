# Proposal

## Why

The user asked an interactive session for "the ranked, batched list of open candidates" five times between 2026-10-16 and 2026-10-18. Each time the session read every candidate (label `openspec-candidate`), checked dependencies to other candidates and to closed work, grouped candidates that change the same code or contract into batches (one OpenSpec change each, small work items, little planning overhead), ranked the batches with a reason, and proposed housekeeping: closing candidates that merged work already covers, splitting one that grew too large (approval-policy into rules and review-requests), merging duplicates. That is backlog work a product owner does, and orch has the data for it: the candidates, their links, the closed work, and since 0.13.0 the run journal with time and cost.

This change takes the candidate `beads-orch-jj2c` (backlog-owner). The change pipeline that would act on the ranking (`beads-orch-m62`) stays out of scope.

## What Changes

- **A ranking role:** a new kind `rank` with a bundled prompt. The agent reads the open candidates, their notes and links, recently closed candidates and changes, the expedited roots and the human's pinned order, and `orch metrics` totals, and returns:
  - batches in rank order: name, candidates, size (S/M/L), blocked-by, reason;
  - housekeeping proposals: close (covered by named work), merge (duplicate of), split (into named parts), link (missing dependency), each with a reason.
- **orch keeps the result** in its state and shows it with `orch candidates` (table) and `orch candidates --json`. A new ranking reports what moved since the last one.
- **Triggers, configurable in `[candidates]`:** on request (`orch candidates rank`), after every change merge (`on_change_merged = true`), and every `every_h` hours. A trigger creates one ranking ticket for the `rank` role, dispatched like an archive ticket; a pending one is not duplicated.
- **Autonomy levels** (`[candidates] autonomy`, default 0):
  - **0:** report only.
  - **1:** proposals wait for the human: `orch candidates accept [<action>…]` applies batch labels or housekeeping actions.
  - **2:** orch applies batch labels (`batch:<name>`) and the `link` actions itself; `close`, `merge` and `split` still wait for `orch candidates accept`.
  - **3** is reserved for the change pipeline and rejected by this change.
- **The human wins:** expedited roots (0.12.0) and an order set with `orch candidates pin <batch> …` stay on top of every ranking; the agent sees them as fixed and cannot change them.

## Capabilities

### New Capabilities

- `candidate-ranking`: ranking and batching of open candidates by an agent, the stored result, triggers, autonomy levels, housekeeping proposals and the human override.

### Modified Capabilities

None.

## Impact

- **Code:** a `rank` processor kind and bundled prompt `ranker.md`, result validation, state entry `candidates`, `cli.py` (`candidates` with `rank`, `accept`, `pin`), the loop's trigger checks, config validation of `[candidates]`.
- **Config:** new optional table `[candidates]` (`role`, `autonomy`, `on_change_merged`, `every_h`); the `orch init` templates and `docs/extending.md`.
- **Security:** candidate text and notes are untrusted input for the agent; orch applies only actions of the known types on existing candidate ids, never creates role-labelled (dispatchable) tickets from a ranking, and below level 2 writes nothing to Beads.
- **Docs:** README (`orch candidates`), `docs/architecture.md`, an ADR.
- **Out of scope:** proposing or planning the top batch automatically (level 3, `beads-orch-m62`); the existing `orch backlog` command for agents' out-of-scope findings is unchanged.
