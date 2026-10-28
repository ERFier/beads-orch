# Proposal

## Why

- **Every `REQ-` reservation fails.** On 2026-10-27, `orch-agent ids REQ- --count 1` in beads-orch exited 1 with `ids: no REQ- ids of 6 digits left in beads-orch` (found while working on `beads-orch-y31a.1`). The scan (`gitops.id_scan`, one `git grep -o -w -E` over `docs/adr`, `docs/security` and `docs/decisions.md` on every `refs/heads/*`) counts example ids in the text:
  - `REQ-999999` in `docs/adr/0051-id-allocation.md` (risk table, line 150) and in `docs/security/threat-model.md` (Id-allocation assessment (b) and defect 1, risk R-176);
  - `REQ-999` in `docs/adr/0051-id-allocation.md` (lines 13 and 72).

  The highest number found is therefore 999999, and `state.reserve_ids` refuses the next one. The merge-queue change needed one requirement id; its question `beads-orch-y31a.6` was answered by hand with REQ-292 (ADR-0052).
- **Rewording the docs cannot fix it.** On 2026-10-28, of the 68 local branches, `main`, `develop`, `chore/release-0.35.0`, `chore/release-0.35.1` and every new branch off `develop` (this change's branch) carry `REQ-999999`; release branches keep it as long as they exist. Before 0.35.0 the highest `REQ-` id was REQ-287 (`chore/release-0.34.2`).
- **The pruning has the same fault.** A reservation is dropped once the base branch "has an id at least as high"; with `REQ-999999` on `develop`, every `REQ-` reservation would be dropped at the next call, and its id could be printed again.
- **Only `REQ-` is affected today, but the rule is the same for every prefix.** Measured on 2026-10-28 over all 68 branches in the three configured paths, counting the distinct numbers of each prefix upwards from 0: the largest gap between two consecutive numbers is 3 for `R-` (R-165 → R-168; highest R-177), 1 for `ADR-` (highest ADR-0052), at most 3 for the DFD element ids (`F`, `P`, `D`, `E`) and for every assessment and STRIDE row prefix (`IA`, `CP`, `PI`, …). Only `REQ-` has larger gaps: 292 → 999 → 999999. (`SHA-256` and `ISO-8601` also match the pattern but are no prefixes anyone reserves.)
- **The inflation risk R-176 is real**, as this shows: a single id in the text, written as an example rather than by an attacker, blocks the command for everyone.

This change takes the candidate `beads-orch-ql92`.

Candidates: beads-orch-ql92

## What Changes

- **Ids count only up to the first large gap.** The scan and the reservations together form one set of numbers per prefix. Counting starts at 0 and goes upwards through the sorted numbers; it stops before the first number that is more than 100 above the previous one. Only the counted numbers raise the next id, set its padding, and decide the pruning. `REQ-999` and `REQ-999999` are then ignored, and `orch-agent ids REQ-` prints the id after the highest real one.
- **Live reservations take part in the counting.** A reservation counts like an id on a branch. So reserved ids that are not yet written cannot open a gap, and an id that is ignored today is counted before the next printed id could reach it: a printed id never equals an id found on a branch.
- **Pruning counts the base branch the same way.** A reservation is dropped only once the counted ids of the base branch reach it. An example id on the base no longer drops every reservation.
- The bound of one to six digits, the overflow refusal above 999999, the input checks, the error messages and the output format stay as they are.
- Docs: ADR-0055 (amends ADR-0051 Decisions 2 and 3), its line in `docs/decisions.md`, the treatment of R-176 and the Id-allocation assessment (b) in the threat model, the "Allocating sequential ids" section of `docs/extending.md`, and one `fixed` fragment. The example ids in ADR-0051 and the threat model stay as written.

No new `orch.toml` key, `state.json` field, result-file field, journal field, hook event, kind, label, CLI command, output message, module or dependency. Not BREAKING for `orch.toml`, `state.json`, result files or the journal: existing `ids` entries keep their meaning.

Out of scope:
- Rewording or deleting the example ids in old ADRs, the threat model or on release branches.
- Counting only ids that define a table row or heading, or an explicit example marker in the docs (design Decision 1 rejects them).
- A configurable gap, a warning about ignored ids, or a command to list or drop reservations.
- Scanning other paths or refs than today.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `id-allocation`: ids are counted from 0 up to the first gap of more than 100, over branch ids and live reservations together (REQ-288); pruning compares with the counted ids of the base branch (REQ-289).

## Impact

- **Code:** `state.py` (a pure helper for the counted top of a set of numbers, the constant for the gap, `reserve_ids` taking the scanned numbers instead of maxima), `gitops.py` (`id_scan` returns every distinct number per ref instead of the maxima; `parse_id_lines` likewise), `cli.py` (`cmd_ids` passes the union and the base's numbers).
- **Tests:** offline, temporary git repos; unit tests in `tests/unit/test_ids.py`, integration tests in `tests/integration/test_ids.py`. Existing tests whose call shape changes (the per-ref maxima of `id_scan` and `parse_id_lines`, the `found` argument of `reserve_ids`) keep their inputs and expected ids. `test_req290_command_number_at_the_bound_is_refused_every_time` changes on purpose: a lone `REQ-999999` is now ignored, so the test writes a sequence that reaches the bound. `tests/fakes/` unchanged; no new e2e test.
- **Docs:** ADR-0055, `docs/decisions.md`, ADR-0051 status line, `docs/security/threat-model.md` (R-176 treatment, assessment (b)), `docs/extending.md`, `changelog.d/+id-scan-examples.fixed.md`.
- **Invariants:** no push, no ref created or moved, no shell; hooks never stopping the loop is not touched. The scan still runs outside the state lock, and choosing, recording and pruning still happen in one lock hold. Branch text is still never printed.
