# Proposal

## Why

- **Every standalone merge pays the full suite.** On 2026-11-01 the full merge gate median was 738 s (460 s on 10-29), p90 768 s; 80 full merge gates in 24 h used about 16 h of gate time. Most of those merges were standalone tickets (bugs) into `develop`, which ADR-0028 Decision 1 gives scope `full` because "everything that reaches the base branch has passed a full gate" (candidate `beads-orch-9q8f`, split from `beads-orch-1lgy` of ranking `beads-orch-ghs6`).
- **The suite keeps growing.** On 2026-11-12 the repo had 609 test files (176k lines); the interactive full gate (`pytest -n auto`, 14,860 tests) took about 22 min in this devcontainer. Per-ticket gate-debt rounds ran 13 times between 10-20 and 11-01, yet the median still grew (candidate notes, 2026-11-01).
- **Attempt gates run unit and integration tests whatever the ticket touched** (about 290 s, about 600 CPU-s on 2026-11-01): orch gives an attempt gate no changed-paths file (ADR-0028 Decision 2), so the repo's selector cannot narrow it.
- **The layers hold; components do not exist yet.** Every module is in one of the layers of ADR-0119 (REQ-722, REQ-723; legacy layer emptied by ADR-0168). Inside a layer and across `app` (69 modules, 33.8k lines on 2026-11-12) nothing declares which modules form one part and which of them other parts may use. The selector (`tests/affected.py`) keeps only direct importers of a changed module, so a change of a widely used module is not recognised as a contract change (R-129).
- **What the user decided (2026-11-01, notes of `beads-orch-1lgy`).** Components with contracts (foundation, tracker, git, gate, telemetry, runner, change, dispatch, ops); a change inside one component runs that component's tests plus the contract tests; a contract change runs the full suite; the full suite still runs at the change merge and the release, plus a periodic full gate on `develop` that files a P1 bug. The layer map and the git/gate split (ADR-0163) are done, so this change adds the rest.

No saving is claimed. Whether the selected gates are faster than the full gate is measured in the Workflow follow-up before this repo switches standalone merges to the new scope.

Candidates: beads-orch-9q8f

Coverage: beads-orch-9q8f partial: rewriting existing cross-component tests so they fake other components at their contracts, and moving test files into per-component directories, remain; this change derives each test's components from its imports instead

## What Changes

- **Standalone scope (REQ-748).** A repo may set `standalone_test_command`. A ticket merge into the base branch that belongs to no change (kind "ticket into base", not a mini change, bug batch or resolution) then runs it with scope `standalone` instead of `test_command`. Without the key the merge stays `full`, byte for byte as today. A `standalone` pass is never reused as a full gate.
- **Base gate (REQ-749, REQ-750).** With `standalone_test_command` set, orch runs `test_command` with scope `full` on the base branch tip after every `base_gate_every` (default 10) standalone-scope merges, in a detached worktree it owns. A failure files one P1 bug with the label `base-gate`, naming the failing tests and the standalone merges since the last full gate. Nothing is merged, moved or blocked by it.
- **Keys and feature (REQ-751).** Both keys are validated on load and reload, `orch doctor --gate` probes `standalone_test_command`, and the feature `gate-selection` is registered with the guide page `docs/guide/how/gate-selection.md`.
- **Changed paths for attempt gates.** Every attempt gate gets `ORCH_GATE_CHANGED`, the diff against the ticket's merge target (MODIFIED acceptance-gate requirement).
- **This repo's components (REQ-745, REQ-746).** `tests/components.py` assigns every module of `src/beads_orch` to one component and declares its contract modules; every port and every `core` module is a contract module. A gate test fails when a module imports a non-contract module of another component. `docs/architecture-target.md` shows the same map.
- **Contract tests (REQ-747).** The marker `contract(<component>)` marks the tests of either side of a component's contract, starting with `tests/integration/test_contract_gate.py`, `test_contract_tracker.py` and `test_contract_vcs.py`.
- **Selection by component (MODIFIED test-harness requirement).** `--orch-affected` narrows the scopes `attempt`, `integration` and `standalone`, never `full`. A changed contract module, the component map or a module in no component selects everything. Otherwise it keeps today's set plus every integration or e2e module that imports any module of a changed component and every test marked `contract` for it.
- **Docs.** ADR-0175 (amends ADR-0028), the guide page, `docs/extending.md` "Gate scopes", the configuration and label references, `docs/architecture.md`, `docs/architecture-target.md`, the security documents, the workspace templates and a changelog fragment.

New:
- `orch.toml` keys, per repo: `standalone_test_command` (string; unset: off), `base_gate_every` (integer ≥ 1, default 10; read only with `standalone_test_command`);
- gate scope and `ORCH_GATE_SCOPE` value `standalone`; journal gate scope `standalone` and stage `base`;
- environment: `ORCH_GATE_CHANGED` also for attempt gates;
- state: top-level section `base_gate` (per repo: count, merged tickets, last run);
- label `base-gate`; feature `gate-selection`; module `app/basegate.py`;
- test marker `contract(name)`; repo file `tests/components.py`.

No CLI command, result-file field, hook event, prompt change or dependency is added.

Out of scope:
- Rewriting tests to fake other components, per-component test directories (Coverage line).
- Narrowing the unit tier: every selection keeps all unit tests, as today.
- A component map or boundary check run by orch for other repos; this repo's map is a gate test, like its layer map.
- Private cross-module names: the change `debt-boundary-detector` counts them.
- A time-based (nightly) base gate; the count of merges is the trigger, because only merges change the base under orch.
- Changing the change merge, mini change, bug batch, resolution or release gates: they stay `full`.

## Capabilities

### New Capabilities

- `gate-selection`:
  - A standalone ticket merge can run the repo's standalone command (REQ-748).
  - The base branch gets a full gate after a number of standalone merges (REQ-749).
  - A failed base gate files one P1 bug and never stops the loop (REQ-750).
  - Gate selection is configured per repo and registered as a feature (REQ-751).

### Modified Capabilities

- `layer-boundaries`: ADDED REQ-745 (every module belongs to one component) and REQ-746 (imports across components use only contract modules).
- `test-harness`: ADDED REQ-747 (contract tests are marked); MODIFIED "The suite can select affected tests for the integration gate" (by component and scope).
- `acceptance-gate`: MODIFIED "Merge gate runs the repo's full gate" (standalone scope) and "Merge gates receive their scope and changed paths" (attempt gates too).
- `run-journal`: MODIFIED "Every gate is journaled and shown" (scope `standalone`, stage `base`).

## Impact

- **Code:** `core/merge.py` (`GATE_SCOPES` gains `standalone`); `app/merge.py` (ticket-into-base spec chooses the scope); `services/gate.py` (plan accepts `standalone`, rule stage `base`, fingerprint suffix); `app/gate.py` and `adapters/gate.py` (changed-paths file for attempt gates; scope threading); `platform/journal.py` (`SCOPES`, stage `base`); `platform/config.py`, `platform/confkeys.py` (keys); `app/doctor.py` (probe); `app/basegate.py` (new: counter, base gate job, bug filing, feature); `app/loop/` (calls the base gate after the merge pass); `platform/hooks.py` (`BUILTIN_FEATURE_MODULES`).
- **Repo files:** `tests/components.py`, `tests/affected.py`, `tests/conftest.py`, `pyproject.toml` (marker), `tests/unit/test_component_boundaries.py`.
- **Invariants:** no push and no tag; the base gate moves no branch and runs in a worktree orch creates and removes (ADR-0019); hooks unchanged. The base branch may now receive code that passed only the standalone command: ADR-0175 amends ADR-0028 Decision 1 and the threat model records R-215 with its controls (contract change → full suite, base gate, full change merge and release).
