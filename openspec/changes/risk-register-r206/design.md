# Design

## Context

ADR-0108 (gate runtime) introduced risk R-206. The gate-runtime security ticket wrote R-206 into three places: the threat model (section `## gate runtime (ADR-0108)`, surfaces (d) and (e), STRIDE rows GR4 and GR5), the ADR, and the risk register (commit `f8062c5b`). A later commit on another branch, `45f46002` (`beads-orch-0glp.5`), deleted the register row in a merge. Its intended change was one label in `dfd.md`. The threat model and the ADR still cite R-206.

## Goals / Non-Goals

Goals:
- R-206 has its register row again, with its ADR-0108 rating.
- A unit test fails when a risk that the threat model rates has no register row.

Non-goals:
- Changing a rating, a treatment or a measure of any risk.
- Checking ADR texts or other files for `R-` ids.

## Decisions

1. **Restore the original row text and update only the Status cell.** The row from commit `f8062c5b` already carries the rating, measures and residual that ADR-0108 "Consequences and risks" and the threat model (d), (e), GR4, GR5 give. The implementer copies it with `git show f8062c5b:docs/security/risk-register.md`. The Status cell becomes "Implemented", with the date of the check and the evidence: `gatephases.py`, `ORCH_GATE_PHASES`, `GateHung` and `gate_hang_factor` in `src/beads_orch/`, and the test files holding `test_req534_*` to `test_req540_*`. This follows the "Implemented … (checked <date>: …)" form of other rows.
   - Rejected: writing a new row from the threat-model text. That would invent wording where a reviewed row exists, and could drift from the ADR rating.

2. **Guard only the ids that `threat-model.md` writes in bold.** The threat model writes a rated or cited risk as `**R-n**`, for example `→ **R-206** (Accepted (band))`. Unbolded mentions are history, such as the unused draft R-189. The test collects `\*\*(R-\d+)\*\*` from `docs/security/threat-model.md` and the row ids `^\| \*\*(R-\d+)\*\*` from `docs/security/risk-register.md`. It asserts that the first set is a subset of the second, and its failure message names the missing ids. Measured on 2026-11-08: with R-206 restored, the bold set of the threat model has no other missing id, so the guard needs no exception list.
   - Rejected: every `R-\d+` match in the threat model. That would need an exception for R-189 and would also match words like `ADR-0004` unless the pattern is anchored.
   - Rejected: also checking `docs/adr/*.md`. ADRs keep renumbering history (R-164..R-168 in ADR-0051, R-165 → R-168 in ADR-0055) that never became rows.

3. **One sentence in the existing requirement, no new REQ.** "The risk register is rated under the scope" already says no row SHALL be deleted. The new sentence states the link the test enforces. The requirement has no index line in `security-requirements.md` today and gets none, because it is a documentation rule and not a security requirement (rule of "The requirement table holds security requirements only").
   - Rejected: a new ADDED requirement with a REQ number. The rule belongs to the existing register requirement.

## Invariants

The change touches no orch code. No push, branch moves still happen only through `merge_into`, hooks never stop the loop, and agent output stays untrusted data. None of these are affected. No row is deleted or renumbered. R-206 keeps the number ADR-0108 gave it.

## Risks / Trade-offs

- **The guard depends on the bold convention.** A future section that rates a risk without bold would escape the check. Every rated id in the threat model is bold today, and the security-architecture prompts already produce that form. The test's docstring names the convention.
- **A section that cites a risk before its row exists fails the gate.** That is the intended behaviour: the threat model and the register are written in the same security ticket (ADR-0108 tasks 1.1 pattern).
- No new risk id is needed. The change adds no input path, subprocess or file write.
