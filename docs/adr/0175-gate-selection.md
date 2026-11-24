# ADR-0175: Gate selection by scope and component

Status: Accepted · Date: 2026-11-12
Amends: ADR-0028 D1, D2, D3, D8 and the non-goal "Narrowing the attempt gate"
Supersedes: none

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0180](0180-attempt-pass-reuse.md) (D2, D3); [ADR-0185](0185-gate-selection-by-home.md) (D6, D8).

> **Amendment (2026-11-23):** Amended by [ADR-0185](0185-gate-selection-by-home.md) (D6, D8): every integration and e2e test module declares one home component by the marker `component(<name>)` and imports other components only through contract modules (D6); the selector keeps the tests whose home is a changed component instead of every importer of any module of it, and no longer every test that starts `orch` (D8).

Builds on [ADR-0119](0119-target-architecture.md) and [ADR-0168](0168-legacy-dissolution.md)
(layers), [ADR-0163](0163-gitops-gate-split.md) (gate layers),
[ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) (owned checkouts),
[ADR-0061](0061-path-gates.md) (gate rules), [ADR-0095](0095-mechanism-guide.md) (features) and
[ADR-0174](0174-adr-threshold.md) (ADR threshold) without changing them. It amends
[ADR-0028](0028-gate-scope-and-test-debt.md) Decisions 1, 2, 3 and 8 and its non-goal "Narrowing the
attempt gate", and the security requirement REQ-175 (e): the selector narrows the scopes `attempt`,
`integration` and `standalone`, never `full`. Classes 1 (structure), 4 (a project invariant) and 5 (a
narrowed accepted decision) of ADR-0174 Decision 1 apply.

Spec: OpenSpec change `gate-selection`. New capability `gate-selection` (REQ-748 to REQ-751); added
requirements REQ-745 and REQ-746 (`layer-boundaries`) and REQ-747 (`test-harness`); MODIFIED
requirements of `acceptance-gate` ("Merge gate runs the repo's full gate", "Merge gates receive their
scope and changed paths"), `test-harness` ("The suite can select affected tests for the integration
gate") and `run-journal` ("Every gate is journaled and shown"). Candidate `beads-orch-9q8f`.

## Context

ADR-0028 gives every gate one of three scopes from orch's own merge target: `attempt`, `integration`
(ticket merge into a change's integration branch) and `full` (ticket merge into the base branch,
change merge, release). Its Decision 1 rests on "everything that reaches the base branch has passed a
full gate"; only merge and release gates receive the changed paths (Decision 2); only the
`integration` scope gets its own reuse fingerprint (Decision 3); and this repo's selector narrows only
the `integration` scope (Decision 8, REQ-175 (e)), keeping direct importers of a changed module.

Facts that make this costly:

- On 2026-11-01 the full merge gate median was 738 s (460 s on 2026-10-29), p90 768 s; 80 full merge
  gates in 24 h used about 16 h of gate time. Most were standalone tickets (bugs) into the base branch.
- On 2026-11-12 the repo had 609 test files (176k lines); the interactive full gate (14,860 tests)
  took about 22 min in this devcontainer. Thirteen gate-debt rounds between 2026-10-20 and 2026-11-01
  did not stop the median from growing.
- Attempt gates run unit and integration tests whatever the ticket touched (about 290 s, 600 CPU-s on
  2026-11-01), because they get no changed paths.
- Every module is in a layer of ADR-0119, but nothing declares which modules form one part and which
  of them other parts may use. Keeping only direct importers misses a change of a widely used module
  (R-129).

The user decided on 2026-11-01 (notes of `beads-orch-1lgy`): components with contracts; a change inside
one component runs that component's tests plus the contract tests; a contract change runs the full
suite; the full suite still runs at the change merge and the release, plus a periodic full gate on the
base branch that files a P1 bug.

No saving is claimed. Whether the selected gates are faster than the full gate is measured in the
Workflow follow-up of the change, before this repo switches standalone merges to the new scope.

## Decision

1. **A fourth scope `standalone`, opt-in per repo (amends ADR-0028 D1).** A ticket merge into the base
   branch that belongs to no change (not a mini change, bug batch or resolution) gets scope
   `standalone` when the repo configures a standalone command; otherwise `full`, byte for byte as
   today. Change merges, mini changes, bug batches, resolutions and the release keep their scope. The
   scope comes only from the merge spec orch builds from its change records and the merge target; no
   ticket text, label or agent output reaches it. For gate rules (ADR-0061) a standalone merge has the
   stage `base`, as today. An empty standalone command falls back like `full`. The scope is passed to
   the gate and journaled as `standalone`.
2. **A standalone pass is never reused as a full gate (amends ADR-0028 D3).** The reuse fingerprint
   of scope `standalone` carries its own suffix, as `integration` does. Records of `full` and `attempt`
   stay valid; a standalone pass is reused only by a later standalone gate of the same tree and
   command.
3. **The base gate runs after every N standalone merges.** With the standalone command configured,
   orch counts standalone merges per repo (and keeps the latest 50 merged ticket ids). Any full gate
   on the base branch tip (change merge, release, the base gate itself, pass or fail) resets the
   count. When the count reaches the configured interval (integer ≥ 1, default 10), the loop, after
   its merge pass, runs the repo's full command with scope `full` on the base branch tip in a detached
   worktree that orch creates and removes (ADR-0019), with the changed paths since the last full gate.
   It is admitted like a merge gate and journaled with stage `base`. It never merges, moves a branch,
   pushes or tags.
4. **A failed base gate files one P1 bug.** A code failure after the rerun, or a timeout, files one
   Beads bug of priority 1 with the label `base-gate`, naming the commit, the failing test ids (display
   only) and the standalone merges since the last full gate. While such a bug is open, no second one is
   filed. An environment failure files nothing. Merges continue; later gates on a broken base fail and
   name the failing tests.
5. **Attempt gates get the changed paths (amends ADR-0028 D2).** Every attempt gate gets the
   changed-paths file of ADR-0028 Decision 2: the diff of the ticket's merge target (integration branch
   of a member, else the base branch) against the attempt's `HEAD`, as an argument list, `*` on
   failure. The commands an attempt gate runs are unchanged.
6. **This repo's components are a gate test, not runtime code.** Every module of the runtime package
   belongs to exactly one component (REQ-745); each component declares its contract modules; every
   module of the `core` layer and of the ports is a contract module; a module may import a module of
   another component only when that is a contract module of it (REQ-746). The initial components are
   `core`, `foundation`, `tracker`, `git`, `gate`, `telemetry`, `runner`, `change`, `dispatch` and
   `ops`, mapped onto the ADR-0119 layers from the import graph. The map lives in the test code and,
   as the same table, in the target architecture document; a check compares the two and checks the
   rules on every gate, like the layer map.
7. **Contract tests carry the marker `contract(<component>)` (REQ-747).** A test of either side of a
   component's contract marks itself with the component's name; a check rejects unknown names. The
   existing port contract tests for gate runner, tracker and VCS are the first.
8. **The selector selects by component and never narrows `full` (amends ADR-0028 D8, the non-goal
   "Narrowing the attempt gate", REQ-175 (e)).** This repo's selector narrows the scopes `attempt`,
   `integration` and `standalone`; any other scope or none selects everything. It keeps every rule of
   ADR-0028 Decision 8 and adds: a changed contract module, a changed component map or a source module
   in no component selects everything; otherwise it also keeps every integration or e2e test module
   that imports any module of a changed component and every test marked `contract` for one. The unit
   tier stays whole; the selection stays sorted and deterministic.

## Rejected alternatives

- **Reuse `integration` for standalone merges (D1).** A repo's integration command was written for
  merges a full change merge still guards, and the journal could not tell the two apart.
- **Gate rules with stage `base` (D1).** That stage also covers the change merge, which must stay full,
  and a rule needs every changed path to match, which a code change never does.
- **Store the scope in the gate-pass record (D2).** The fingerprint already separates `integration`;
  one rule for both keeps the reuse check unchanged.
- **A nightly base gate (D3).** The base changes only by merges; a count bounds the unverified
  standalone merges to N whatever the merge rate.
- **An interval of 0 to switch the base gate off (D3).** R-215's argument for the standalone scope
  needs the base gate; leaving the standalone command unset keeps everything as today.
- **Hold standalone merges while the base gate fails (D4).** Every held ticket would wait for an
  unrelated fix, and a full gate on a broken base would fail for all of them.
- **Revert the merges since the last full gate (D4).** orch never rewrites a base branch.
- **Let the repo compute the attempt diff (D5).** The gate command would need the target branch name,
  which only orch knows; passing branch names as arguments is what ADR-0028 Decision 2 avoids.
- **The component map in the runtime package (D6).** It is a fact about this repo's test selection,
  not something orch does at runtime; the layer map lives in a test for the same reason.
- **Per-component test directories (D6).** Moving about 600 test files is a large diff for a property
  that imports already give.
- **A private-name rule in the component check (D6).** The change `debt-boundary-detector` counts
  private cross-module names.
- **Derive contract tests from imports (D7).** A consumer-side test checks the contract through a fake
  and never imports the provider.
- **Keep only direct importers of a changed module (D8).** That is the gap of R-129; widening to the
  component is what "a component's tests" means in the user decision.
- **Narrow the unit tier (D8).** No measurement shows it pays, and unit tests are the cheapest check
  of a contract's other side.

## Consequences and risks

- **Invariant narrowed: "every merge into the base branch passed a full gate" (ADR-0028).** In a repo
  that configures the standalone command, a standalone merge passes that command only; the full suite
  runs on the base tip after at most N of them, at every change merge and at every release.
- **R-215: a cross-component regression reaches the base branch through a standalone merge.**
  Controls: a contract change selects the full suite (D6, D8); the base gate after at most N
  standalone merges with a P1 bug naming the tests and the merged tickets (D3, D4); full change merge
  and release gates; opt-in per repo. The security architect records R-215 in the risk register.
- **Untouched invariants.** No push and no tag; branches move only through the merge of ADR-0019, the
  base gate moves none and runs only in a checkout orch owns; hooks never stop the loop (no new event,
  the base gate job catches and logs every exception); commands run only through the gate shell, and
  changed paths reach a gate only through the data file.
- **Integration gates may get slower:** a changed contract module now selects everything where it
  selected direct importers. Measured in the Workflow follow-up.
- **A broken base fails the next unrelated gates** until the bug is fixed; their findings name the
  failing tests, and the base-gate bug names the candidate causes.
- **Compatibility.** Without the standalone command every gate, fingerprint, journal line and
  environment stays as before, except that attempt gates also get the changed-paths variable. Older
  journal lines and state without the base-gate counter read as before. This repo switches only in the
  Workflow follow-up, after the release and a measurement.
- **Not done (candidate `beads-orch-9q8f`, partial).** Rewriting cross-component tests so they fake
  other components at their contracts, and moving test files into per-component directories, remain;
  this change derives each test's components from its imports instead.

## Implementation notes (2026-11-12)

The plan at this date; the OpenSpec change `gate-selection` (`design.md`, `tasks.md`) holds the
details and is not maintained here.

- Configuration, per repo: `standalone_test_command` (string; unset: off) and `base_gate_every`
  (integer ≥ 1, default 10; read only with `standalone_test_command`), validated on load and reload in
  `platform/config.py` and `platform/confkeys.py`; `orch doctor --gate` probes the standalone command
  (`app/doctor.py`).
- Scope: `core/merge.py` `GATE_SCOPES` gains `standalone`; `app/merge.py` chooses it for the
  ticket-into-base spec; `services/gate.py` `plan` accepts it with rule stage `base` and `fingerprint`
  appends `"standalone"`; `platform/journal.py` `SCOPES` gains `standalone` and the stage `base`;
  `ORCH_GATE_SCOPE=standalone`.
- Attempt changed paths: `app/gate.py` and `adapters/gate.py` write `ORCH_GATE_CHANGED` for attempt
  gates with the diff of `refs/heads/<ticket_base>` against the attempt worktree's `HEAD`, removed in
  the same `finally` as for merge gates; no report directory.
- Base gate: new module `app/basegate.py` (component `gate` if the import graph allows it without
  widening a contract, else `change`): state section `base_gate.<db>` (`count`, `since` with at most
  50 ids, last run), the job run by `app/loop/` after the merge pass, ticket `base:<db>` in the
  journal, the bug title `Full gate fails on <base> at <short sha>`, failing ids from
  `services/gate.py::gate_test_ids`, log line `base gate failed again; open bug <id>`; registers the
  feature `gate-selection` (listed in `platform/hooks.py` `BUILTIN_FEATURE_MODULES`) with the guide
  page `docs/guide/how/gate-selection.md`; label `base-gate` in `docs/reference/labels.md`.
- Components: `tests/components.py` (`Component(modules, contract, reasons)`, `COMPONENTS`), checked
  by `tests/unit/test_component_boundaries.py` with `ast` against the table under
  `<!-- component-map -->` in `docs/architecture-target.md`; `beads_orch/__init__.py` in `core`.
- Contract marker: registered in `pyproject.toml`; first on `tests/unit/test_contract_gate.py`,
  `tests/unit/test_contract_tracker.py` and `tests/unit/test_contract_vcs.py`.
- Selector: `tests/affected.py` (`selection`, `select_affected`) and `tests/conftest.py`
  (`pytest_collection_modifyitems` keeps items with a matching `contract` marker); tests in
  `tests/unit/test_affected.py`.
- Docs: guide page, `docs/extending.md` "Gate scopes", configuration and label references,
  `docs/architecture.md`, `docs/architecture-target.md`, the security documents (R-215, R-129, R-130,
  REQ-169, REQ-175 (e)), the workspace templates and a changelog fragment.
