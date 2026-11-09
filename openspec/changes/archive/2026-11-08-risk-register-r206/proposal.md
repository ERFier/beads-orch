# Proposal

## Why

- **Candidate `beads-orch-wsax` (found while working on `beads-orch-w3re.28`).** `docs/security/threat-model.md`, section `## gate runtime (ADR-0108)`, rates **R-206** in surfaces (d) and (e), in STRIDE rows GR4 and GR5 and in its "REQs touched" outcome. `docs/security/risk-register.md` on `develop` (checked 2026-11-08) has no R-206 row: R-205 is followed by R-207.
- **The row existed and was lost in a merge.** Commit `f8062c5b` (2026-11-03, "Add gate-runtime threat model, REQ-533 to REQ-540 and R-206") added the row. Commit `45f46002` (2026-11-04, "Continue work on beads-orch-0glp.5") deleted it. That commit's intended change was one label in `docs/security/dfd.md`. The deletion breaks the `threat-modelling` rule "No row SHALL be deleted".
- **Only R-206 is missing.** Checked 2026-11-08: every other id that `threat-model.md` writes in bold (`**R-n**`) has a register row. R-189 appears only unbolded, as a duplicate draft that "was never merged and is not used". R-168 appears only in ADR-0051 and ADR-0055, as an example of renumbering.
- **Nothing checks this today.** No test compares the ids that the threat model rates with the rows of the register, so the deletion went unnoticed for four days.
- **gate-runtime is implemented.** `src/beads_orch/gatephases.py` exists. `ORCH_GATE_PHASES`, `GateHung` and `gate_hang_factor` are in `src/beads_orch/`, and `test_req534_*` to `test_req540_*` are in `tests/unit` and `tests/integration`. So the original row's status cell, "Planned (gate-runtime not implemented; checked 2026-11-03 …)", is out of date.

**No saving is claimed.** This change only restores documentation and adds one in-process unit test.

Candidates: beads-orch-wsax

Coverage: beads-orch-wsax full

## What Changes

- **Restore the R-206 row** in `docs/security/risk-register.md`, between R-205 and R-207. The row uses the wording of commit `f8062c5b`, with the same likelihood, impact, score, treatment, measures and requirements: Unlikely (2) × Minor (2) = **4**, `Accepted (band)`. Only the Status cell is updated to the current implementation, with the date of the check and the test files that cover REQ-534 to REQ-540.
- **Guard the link between the threat model and the register.** The `threat-modelling` requirement "The risk register is rated under the scope" gets one sentence: every `R-` id that `threat-model.md` writes in bold has a row in `risk-register.md`. A new unit test, `tests/unit/test_risk_register.py`, enforces it by reading both files.
- **Changelog:** a `fixed` fragment.

New: nothing. No `orch.toml` key, state field, CLI command or option, result-file field, journal field, hook event, Beads label, prompt change or dependency. No new ADR, REQ or `R-` id: R-206 keeps the number ADR-0108 gave it. The feature registrations and `docs/guide/how/` stay unchanged, because no user-visible mechanism changes.

Out of scope:
- **Re-rating R-206.** The rating stays as ADR-0108 and the threat model give it. Tuning `gate_hang_idle_s` from `idle_max_s` belongs to the ADR-0108 Workflow follow-up.
- **The numbering gaps R-198, R-199 and R-203.** No document rates them, so the guard does not need them.
- **A check against ADR texts.** ADRs name ids as history (R-168 in ADR-0051), so the guard reads only `threat-model.md`.
- **Finding out why the `beads-orch-0glp.5` merge dropped the row.** The restored row and the guard close the gap. A review of that merge process would be a separate backlog item.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `threat-modelling`: "The risk register is rated under the scope" adds the rule that every risk the threat model rates has a register row.

## Impact

- `docs/security/risk-register.md` (one row).
- `tests/unit/test_risk_register.py` (new, in-process, reads two Markdown files).
- `changelog.d/` (one `fixed` fragment).
