# Proposal

## Why

- **Small risks started chains of work.** Security reviews of the loop-safeguards lock code started three threat-model updates (`beads-orch-8mn`, `pbw`, `6xn`), three planning tickets and the epic `beads-orch-xgb` for a same-host stale-lock race in a local single-user tool (candidate `beads-orch-bc2`, user input 2026-10-08). All of them are closed now. Up to 2026-10-26, orch filed 9 "Update threat model" tickets from `new_threats`, 16 "Plan security measures" tickets from `new_mitigations`, and 39 tickets with `role:security-arch` in this repo (`bd list --all`).
- **The scope rules are interim and live only in this repo.** On 2026-10-08 the user merged these rules into `docs/security/threat-model.md` ("Scope and risk acceptance"), `docs/agents/security-architect.md` and `docs/agents/security-reviewer.md`:
  - no threats from a local actor with the operator's privileges;
  - likelihood and impact 1–4;
  - likelihood ≤ 2 and impact ≤ 2 is accepted without new work;
  - correctness bugs are defects, not threats.

  The bundled prompts that every workspace gets do not contain them. `security-architect.md` asks for "Security requirements (REQ-*) … security test cases" on every run and says "keep IDs stable, mark removed items obsolete", so nothing is ever merged. `system-security-architect.md` rates risks 1–5 and lets the agent accept any score below 12.
- **The requirement table grew into a test registry.** Measured on `develop` at `ac5941b`, 2026-10-26:
  - `docs/security/threat-model.md` is 1,360,914 bytes;
  - its "Security requirements" section is 451,291 bytes with 224 `REQ-*` rows (ids up to REQ-254);
  - its risk register is 155,770 bytes with 170 `R-*` rows (ids up to R-165).
  - `tests/` holds 1,616 `test_req<n>` functions over 231 distinct ids. 23 of these ids have no row at all (REQ-208 to REQ-230, the spec requirements of later changes). 17 rows have no test named after them (REQ-1, 2, 3, 5–9, 23, 54, 63, 84, 92, 151, 152, 159, 169).

  The candidate cites a read-only audit of REQ-1 to REQ-191, judged from row titles. It classified about 83 rows as security requirements and 67 as real but not security. 25 were duplicates (e.g. REQ-110/116/134/147/173/181/190, "agent text reaches the terminal only cleaned and on one line"), 10 were edge cases of another REQ, and 6 were superseded or out of scope (REQ-7, 8, 9 and 191 are locks or races). The audit is approximate. The target of roughly 80–85 security requirements is a hypothesis; task 5.1 measures the real counts before and after.
- **The register mixes old and new scope.** Under the interim rules, 73 rows are "Accepted (L ≤ 2, I ≤ 2)" and 27 are "Accepted (owner: maintainer)". 7 rows are "Accepted (score < 12 …)", accepted by an agent under the old rule. R-3 (PATH hijack) is a local-actor threat. R-4, R-6 and R-7 are concurrency defects.

The fewer threat-model tickets per change and the smaller model are expected effects, not measured ones, and no requirement depends on them. They are checked after the release (Workflow follow-up in `tasks.md`).

This change takes the candidate `beads-orch-bc2`.

Candidates: beads-orch-bc2

## What Changes

- **The scope rules become permanent and ship in the bundled prompts.**
  - `security-architect.md`, `system-security-architect.md` and `security-review.md` state who is in scope: attackers who reach orch only through untrusted channels. A local actor with the operator's privileges or higher is out of scope, and correctness bugs are defects.
  - The prompts give the 1–4 likelihood and impact levels and the acceptance band.
  - Each prompt keeps its first line.
  - `docs/agents/security-*.md` keep only this repo's specifics and point to the bundled rules.
- **Who may accept a risk.** A security agent accepts a risk itself only when likelihood ≤ 2 and impact ≤ 2. It records the risk as Accepted with a one-line reason and adds no `new_mitigations`. Any other acceptance is a human decision, asked once per run through `orch ask --answerer human`. The register row records who accepted the risk (band, question id or ADR). `system-security-architect.md` drops its 1–5 scale and its "score ≥ 12" rule.
- **The architect assesses, it does not have to add.** "No new requirement; covered by REQ-x (case y)" and "accepted risk, rated L/I" are complete outcomes.
  - A new REQ only for a new trust-boundary crossing or a new class of untrusted input; otherwise a lettered case of an existing REQ.
  - Functional, UX, logging, configuration-validation and correctness rules go to the OpenSpec specs.
  - Full STRIDE rows only for a DFD element or flow the change adds; otherwise a short assessment entry.
- **Reviews do not chain.** `security-review.md` reports `new_threats` only for in-scope threats rated above the band, with the rating in the text. Low risks go into `notes` as accepted. A correctness bug is a blocking finding. A risk the change mitigates is not reported again unless the mitigation is clearly broken.
- **This repo's model is consolidated once.**
  - The "Scope and risk acceptance" section becomes binding and is no longer marked interim. It names the actors per deployment, examples per level, the authority and where decisions live.
  - The REQ table keeps only security requirements. Every other id gets one line in a new "Requirement index": spec capability and requirement, merged into REQ-x, case of REQ-x, or obsolete.
  - The long "Binds …" function lists become capability references.
  - The register is re-rated under the scope.
  - Test names and REQ ids stay; no test is renamed or removed.
- **A guard keeps ids resolvable.** A unit test fails when a test's REQ id has neither a row nor an index line, or when an index line points at a missing REQ row or spec capability.

No new `orch.toml` key, state field, result-file field, journal field, hook event, kind, label, placeholder, CLI command, module or dependency. Not BREAKING for `orch.toml` or result files. The prompt changes alter what security agents of every workspace record; that is a `changed` fragment.

Out of scope:
- A deployment profile in `orch.toml` (design Decision 1).
- Rating fields in the result file, or orch filtering `new_threats` by rating (design Decision 6).
- A REQ count or size budget per change (design Decision 10). The candidate made it optional.
- Splitting `docs/security/threat-model.md` into several files, and rewriting the existing per-change STRIDE sections.
- Writing new spec requirements for REQ rows whose behaviour no spec states yet. Such rows stay in the table, marked, and are listed for a follow-up candidate.
- Containers for agents and gates (`beads-orch-yjj`).

## Capabilities

### New Capabilities

- `threat-modelling`: the scope, rating scale, acceptance authority, assessment outcomes and review rules that the bundled security prompts carry, and the shape of this repo's requirement table, index and risk register.

### Modified Capabilities

- `test-harness`: a guard test keeps every requirement id of a test resolvable to a REQ row or an index line.

## Impact

- **Prompts:** `src/beads_orch/prompts/security-architect.md`, `system-security-architect.md`, `security-review.md` (first lines unchanged; `tests/fakes/agent` unchanged).
- **Docs:** ADR-0044 and its line in `docs/decisions.md`; `docs/security/threat-model.md` (scope section, requirement index, consolidated table, re-rated register); `docs/agents/security-architect.md`, `docs/agents/security-reviewer.md`; README "Security assumptions" (one paragraph); `changelog.d/+threat-model-scope.changed.md`.
- **Tests:** offline, unit only. Prompt-wording tests in `tests/unit/test_prompts.py`, and the new guard `tests/unit/test_req_index.py`. `tests/unit/test_req_prompt_rules.py` passes unchanged. No `test_req<n>` test is renamed or removed.
- **Code:** none in `src/beads_orch` besides the prompts. `kinds._plan_mitigations` and `kinds._file_new_threats` are unchanged.
- **Invariants:** no push, branch moves only through `merge_into`, and hooks never stopping the loop are not touched. Agent output stays untrusted data. A rating in a `new_threats` text is free text that orch never parses.
