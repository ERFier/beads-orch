# Proposal

## Why

- **The candidate and its narrowed scope.** `beads-orch-6p7e` was split from `beads-orch-1lgy` (module-contracts, candidate ranking `beads-orch-ghs6`) on 2026-11-04. Its user decision of 2026-11-01 asked to split `gitops` into a git part and a gate part behind contracts. The architecture rework approved by the user on 2026-11-05 (ADR-0119) narrowed it: move the gate (gate selection, `run_gate`, the wiring of the gate backends) out of `gitops` behind the `GateRunner` port. The merge part was done by the merge-service candidates (ADR-0133, ADR-0137, ADR-0140), and the branch mover by P1 (ADR-0125).
- **Code facts (develop at `00947c3a`, 2026-11-09, `grep`/`wc`).**
  - `gitops.py` has 4368 lines (3615 on 2026-11-01). About 1800 of them (from `SCOPES` to `replay_gate`, plus `release_gate`) are gate code: the gate command (`gate_command`, `test_cmd`, `_selected_cmd`, `attempt_check`), the rule choice (`glob_match`, `choose_rules`, `compose`, `gate_plan`), the gate script and data files, the stage run (`_gate_once`, `_execute_gate`, `run_command`, `probe_gate`), the reuse fingerprint, the journal lines and flaky records, and `run_gate`, `replay_gate` and `release_gate`.
  - `gatebackends.py` uses 27 names of `gitops`, 16 of them private (`_gate_readings`, `_gate_hang`, `_take_profile`, `_status_word`, `_safe` …). `layers.py` uses `gitops.choose_rules`, `glob_match` and `GATE_STAGES`.
  - `adapters/gate.py` has one class, `GitGateRunner`, which calls the private `gitops._gate_of`. It is the only implementation of `ports.gate_runner.GateRunner`, and `MergeService` uses it.
  - At least 79 test files name a gate function on `gitops`; `gitops.run_gate` alone is named 206 times, mostly to patch it.
  - The security documents name `gitops.run_gate`, `gitops.test_cmd`, `gitops._gate_once`, `gitops.gate_script`, `gitops.probe_gate` and `gitops.run_command` (threat model, DFD, security requirements), and the spec `test-budget` names `gitops.test_cmd`.
- **Measured: the split alone does not shrink the gates.** `tests/affected.select_affected` (the `--orch-affected` selection, ADR-0028 Decision 8) on develop `00947c3a` keeps 278 of the 288 integration and e2e test modules for a diff that touches only `gitops.py`, 267 for `gatebackends.py`, and 264 for `adapters/gate.py` or `services/merge.py`. Modules that hardly anyone imports still select almost everything, so the selection is not driven by importers of `gitops`. Selection by contract is the open candidate `beads-orch-9q8f`.

**No saving is claimed.** This change moves code into checked layers and makes the gate's policy testable in-process; where it saves gate time, keep it, otherwise the gate's behaviour stays as it is. The Workflow follow-up measures the selection again.

Candidates: beads-orch-6p7e

Coverage: beads-orch-6p7e full

## What Changes

- **The gate's policy is a service (REQ-691).** `services/gate.py` (new) holds what a gate decides from data: the stage of a gate, the selected command and the composed attempt check, the rule choice by changed paths (`glob_match`, `choose_rules`, `compose`, `GatePlan`, `plan`), the failing-test readers of gate output and findings (`gate_test_ids`, `finding_test_ids`, `collection_failure`), the gate fingerprint and the reuse decision. It reads no configuration and starts no process; its tests are unit tests.
- **The gate adapter runs gate stages (REQ-692).** The process side moves into `adapters/gate.py`: the gate script and data files, the stage run with admission, rerun, backends, hang watch and resource readings, `run_command`, `probe_gate`, the changed paths and the gate tree, and the collection-failure readers of report files. Its names are public; `gatebackends.py` uses them and no longer imports `gitops`. `pool_need` moves to `pool.py`, which both agent runs and gates use.
- **One gate composition (REQ-693).** `app/gate.py` (new) has `run_gate`, `gate_of`, `replay_gate`, `release_gate`, `test_cmd`, `attempt_check` and the reader of a ticket's gate command (`gate_command`, `test_line`, `gate_row`; the documented `TEST:` exception). It reads the configuration and the ticket, asks the service for the plan and the reuse decision, runs the stage through the adapter, and writes the journal lines, flaky records and the state fields `gate_ok` and `last_gate`, as `gitops` does today. `TicketGate` (moved from `adapters.gate.GitGateRunner`, same constructor) is the `GateRunner` of `MergeService`. `kinds`, `pipeline`, `cli`, `doctor`, `agents`, `layers`, `flowdef` and `app/merge.py` call the new homes.
- **`gitops` holds no gate code (REQ-694).** The moved names are removed from `gitops.py` and not re-exported; each exists in one module. A unit boundary test enforces it. The test patches move to the attribute their caller reads, unchanged in what they check.
- **A contract fake for the gate (REQ-695).** `tests/fakes/gate.py` (new) has `ScriptedGate`, a `GateRunner` that starts no process. One contract suite runs the same cases against `TicketGate` and the fake.
- **Spec wording.** The `test-budget` requirement "The candidate's text cannot inject a gate command" names `app.gate.test_cmd` instead of `gitops.test_cmd`.
- **Docs.** ADR-0163, `docs/architecture.md`, `docs/architecture-target.md`, `docs/extending.md` and the security documents that name the moved functions.

New:
- modules: `services/gate.py`, `app/gate.py`; `adapters/gate.py` gets the stage run and loses `GitGateRunner`;
- test fake: `tests/fakes/gate.py` (`ScriptedGate`).

No new `orch.toml` key, state field, CLI command, hook event, Beads label, metadata key, result-file field, journal field, log line or dependency. The gate backend interface (`GateBackend`, `RemoteBackend`, `hooks.GATE_BACKENDS`) stays as it is. No user-visible mechanism is added or changed, so there is no guide page, feature registration or changelog fragment (proposer rule 7, AGENTS.md must-do 3).

Out of scope:
- Selecting tests by component or contract, and running the full suite only on a contract change or at a release (`beads-orch-9q8f`, which needs an ADR amending ADR-0028).
- The rest of `gitops`: worktrees, base sync, send-backs, `target_red`, the test budget (`_test_budget`), the `Candidates:`/`Coverage:` readers, integration branches and `push_review_branch`. `target_red` and `_shared_fix` call the new gate homes.
- Moving `gatebackends.py`, `gatephases.py`, `failures.py` or `flakydebt.py`: plugin backends import `beads_orch.gatebackends`, and the others are already their own modules.
- Changing the `GateRunner` port's request or outcome, or `MergeService`.
- Any change of behaviour: commands, scopes, rule choices, reuse, reruns, kinds, messages, journal lines and state fields stay as they are (migration rule 2).

## Capabilities

### New Capabilities

- `gate-layers`:
  - The gate's policy is a pure service (REQ-691).
  - Gate stages run in the gate adapter (REQ-692).
  - One composition runs every gate (REQ-693).
  - gitops holds no gate code (REQ-694).
  - The GateRunner port has a contract fake (REQ-695).

### Modified Capabilities

- `test-budget`: "The candidate's text cannot inject a gate command" names `app.gate.test_cmd`; its behaviour is unchanged.

## Impact

- **Code:**
  - `services/gate.py` (new): the gate policy.
  - `adapters/gate.py`: the stage run; `GitGateRunner` removed.
  - `app/gate.py` (new): the gate composition and `TicketGate`.
  - `gitops.py`: the gate code is removed; `target_red` and `_shared_fix` call the adapter and the service.
  - `gatebackends.py`: imports `adapters.gate`, `config` and `util` instead of `gitops`.
  - `pool.py`: `pool_need`.
  - Callers: `kinds.py`, `pipeline.py`, `cli.py`, `doctor.py`, `agents.py`, `layers.py`, `flowdef.py` (guard texts) and `app/merge.py`.
- **Tests:**
  - New: `tests/unit/test_gate_service.py`, `tests/unit/test_gate_boundary.py`, `tests/integration/test_contract_gate.py`, `tests/fakes/gate.py`.
  - The test files that name a moved gate function on `gitops` move their imports and patches to the new home, unchanged in what they check. No test is weakened or removed.
- **Invariants:** the gate still runs only through the configured gate shell, now from one module (`adapters/gate.py`). The `TEST:` line stays the only ticket text that becomes a command, read in one place (`app.gate.gate_command`). No push, branch move, tag or hook changes (design "Invariants").
