# ADR-0185: Gate selection by home component

Status: Accepted · Date: 2026-11-23
Amends: ADR-0175 D6, D8; ADR-0028 D8
Supersedes: none

Builds on [ADR-0119](0119-target-architecture.md) and [ADR-0168](0168-legacy-dissolution.md)
(layers), [ADR-0180](0180-attempt-pass-reuse.md) (an attempt pass never stands in for a full gate) and
[ADR-0174](0174-adr-threshold.md) (ADR threshold) without changing them. It amends
[ADR-0175](0175-gate-selection.md) Decisions 6 and 8 and [ADR-0028](0028-gate-scope-and-test-debt.md)
Decision 8 (with its CLI amendment of beads-orch-g2f5), and the security requirement REQ-175 (g).
Class 5 (a narrowed accepted decision) of ADR-0174 Decision 1 applies: the selector of this repo's
narrowed gates keeps fewer tests than the accepted decisions require.

Spec: OpenSpec change `gate-selection-2`. Added requirements REQ-760, REQ-761 and REQ-762
(`test-harness`); MODIFIED requirement "The suite can select affected tests for the integration gate"
(`test-harness`). Candidate `beads-orch-9q8f`. No new risk id: R-129 and R-215 are updated.

## Context

ADR-0175 gave this repo a component map (10 components over 167 source modules), the rule that a
module uses another component only through its contract modules, the test marker `contract(<name>)`
and a selector that narrows the scopes `attempt`, `integration` and `standalone`. For a change of
non-contract modules it keeps the unit tier, the changed test files, the documentation readers, every
integration or e2e test module that imports a changed module or any module of a changed component, and
(ADR-0028 Decision 8 as amended by beads-orch-g2f5) every module that starts `orch` or a subprocess
when a changed module lies in the CLI import closure.

Measured on `develop` at `d55b74e1` on 2026-11-23:

- **The selector does not narrow.** A one-file change of the only non-contract module of `git` keeps
  324 of the 344 integration and e2e files, of `gate` 325, of every non-contract module of `change`
  326; the median non-contract module of `dispatch` 326 (minimum 87) and of `ops` 315. On 2026-11-09
  a change of the gate service selected 271 of 296.
- **Two rules cause it.** 314 of the 342 integration and e2e test modules start `orch` or a
  subprocess, and the CLI import closure holds 147 of the 167 source modules, so the CLI rule keeps
  them for almost any change. The component rule then adds every module that imports any module of
  the changed component: 80 test modules import a module of `git`, 73 of `gate`, 78 of `dispatch`.
- **Tests reach into other components.** 40 integration and e2e modules import non-contract modules
  of two or three components, 78 of one, 224 of none. A test has no declared component, so the
  selector cannot tell a test of `gate` from a test of `dispatch` that drives a gate.

The user decided on 2026-11-01 (notes of `beads-orch-1lgy`) that a change inside one component runs
that component's tests plus the contract tests. The human's done-when of 2026-11-22: at most 25 % of
the integration and e2e modules per component for a one-file non-contract change, no such test
importing a non-contract module of another component, and the full suite passing at the change merge.

No time saving is claimed. The numbers above count selected modules; the Workflow follow-up of the
change measures gate durations before and after.

## Decision

1. **Each integration and e2e test module declares one home component (REQ-760; amends ADR-0175
   D6).** Every integration or e2e test module carries exactly one module-level marker
   `component(<name>)`, `<name>` a component of the map: the component whose behaviour it tests, not
   the entry point it drives (an e2e test of the change pipeline that runs `orch` is `change`; one of
   merge mechanics is `git`). A unit check reads the markers without importing the modules and fails
   for none, two, a non-literal argument or an unknown name, naming the module. Helper modules, shared
   fixtures and the unit tier need no home. ADR-0175 D6's rejection of per-component test directories
   stands; the components now extend to these test modules by marker.
2. **Integration and e2e tests use other components only through contract modules (REQ-761; amends
   ADR-0175 D6).** The cross-component import rule of the source tree applies to test modules with a
   home: a module may import any module of its home and, of another component, only contract
   modules. Imports inside functions and under type-checking guards count, resolved the same way as
   for source modules. A violation names the test module, the imported module and both components. A
   violating test is fixed, in this order: call the contract module; replace the other component with
   the fake at its contract; split the module so each part has one home; move an in-process case to
   the unit tier. A contract is never widened to fix a test, and every test keeps its assertions and
   requirement ids. During the change a debt table lists the existing violations; the check fails for
   an unlisted violation and for a listed one that no longer occurs, and the last rewrite removes the
   table, so the merged rule has no exceptions.
3. **The selector keeps the home component's tests and stops at contract modules (amends ADR-0175 D8,
   ADR-0028 D8, REQ-175 (g)).** Every case that selects everything today still does (no usable paths,
   a contract module, the component map, a source module in no component, a deleted source file,
   shared test infrastructure, a path outside the known patterns). Otherwise, for the components C of
   the changed source modules, it keeps: the unit tier; the changed test files; every integration or
   e2e module that directly imports a changed module; every one whose home is in C; every test marked
   `contract` for C; the readers of changed documentation paths; and every module whose home marker
   cannot be read (unsure means keep). It no longer keeps every importer of any module of C, nor every
   module that starts `orch` or a subprocess when the CLI closure changed. A change of documentation
   paths only keeps their readers, as before. The result stays sorted and deterministic, and the scope
   `full` is never narrowed (REQ-175 (e), unchanged).
4. **A unit test bounds the selection per component (REQ-762).** For each component with a
   non-contract module, the test runs the selector on the real tree for a change of only its largest
   non-contract module other than an `__init__.py` by line count (ties by name) and fails when more
   than 25 % of the integration and e2e test modules are kept, naming the component, the module and
   the count. A change to an `__init__.py` selects everything by design (for example
   `adapters/git/__init__.py` of `git` and `adapters/beads/__init__.py` of `tracker`), so it is never
   the sample. A component of contract modules only is skipped as "contract only", since any change
   of it selects everything. If a component exceeds the bound after homes are assigned, the task asks
   a human instead of loosening the bound or assigning homes against Decision 1.
   Amended 2026-11-23 (beads-orch-mvcry.20): the `__init__.py` exclusion, after the human decision
   on beads-orch-mvcry.16. The same task split the catch-all component `change` into `change`,
   `debt` (the debt detectors) and `review-requests`, moved `app/reactions.py` from `dispatch` into
   `change` (its subscribers are change behaviour) and re-homed the test modules to the component
   whose behaviour each tests. The bound stays at 25 %.

## Rejected alternatives

- **Per-component test directories (D1).** Already rejected by ADR-0175 D6; moving 342 files rewrites
  every reader-table key, test id in docs and flaky record, for the information one marker line gives.
- **Deriving the home from imports (D1).** 120 test modules import nothing but `core`, because they
  drive `orch` as a process; imports cannot place them.
- **A central home table in the component map (D1).** Every new test would edit one shared file; the
  marker sits next to the code it describes, like `contract`.
- **Widening contracts until the tests pass (D2).** It turns every change of those modules into a
  full-suite change and undoes the narrowing.
- **Fixing every violation in one ticket (D2).** 118 modules import non-contract modules; one ticket
  per home group keeps each diff reviewable.
- **Keeping the CLI rule (D3).** It alone keeps 314 of 342 modules, so no selection can stay under
  25 %. A test that starts `orch` runs every component through its contracts; the contract tests and
  the home tests of the changed component check that side, and the full gates check the whole.
- **Keeping the importers of any module of C (D3).** With Decision 2 every importer of a non-contract
  module of C has home C; the remaining importers use C's contract modules, which did not change.
- **One hand-picked sample module per component (D4).** It can be the smallest leaf; the largest
  module is what a typical change touches and cannot be gamed by naming.
- **Checking every non-contract module (D4).** The human asked for one sample per component; 167 runs
  over 342 parsed files would cost the unit tier time for little more information.

## Consequences and risks

- **R-129 and R-215 widen: a regression visible only to a test of another home passes a narrowed
  gate.** Most likely in tests that start `orch` and run the loop across components, which narrowed
  attempt, integration and standalone gates now skip. Controls: the contract tests of C run for every
  change of C; a change of a contract module, the component map, shared test infrastructure or the
  fakes selects everything; attempt and integration passes never stand in for a full gate (ADR-0180);
  the change merge and the release run every test; the base gate of ADR-0175 D3 in repos that set a
  standalone command (this repo has not). The Workflow follow-up measures misses found only by a full
  gate. The security architect records the updated R-129, R-215 and REQ-175 (g).
- **Homes assigned wrongly** narrow too much for one component and too little for another. The import
  rule pins every test that imports internals; the rest are reviewed in the homing ticket.
- **Rewrites can weaken tests.** Each rewrite compares the requirement report before and after (no
  REQ id loses its last test) and keeps assertions; the reviewer checks it.
- **Untouched invariants.** No push and no tag; branches move only through the merge of ADR-0019;
  hooks never stop the loop; no runtime code changes. The selection still reads only the
  changed-paths data file orch writes and parses the tree, markers included, without executing it
  (REQ-175 (c)). Scope `full` is never narrowed; "every merge into the base passed a full gate" is
  unchanged beyond ADR-0175.
- **Compatibility.** Nothing changes for workspaces: no configuration key, state field, command,
  result-file field, event, prompt, label or dependency. In this repo the selection narrows when the
  selector ticket reaches the change's integration branch and, for `develop`, at the change merge.
- **Not done.** `core`, `foundation`, `tracker`, `telemetry` and `runner` have no non-contract module,
  so any change of them still selects everything; narrowing them needs smaller contracts, a later
  candidate. The unit tier stays whole and has no home.

## Implementation notes (2026-11-23)

The plan at this date; the OpenSpec change `gate-selection-2` (`design.md`, `tasks.md`) holds the
details and is not maintained here.

- Marker: `pyproject.toml` registers `component(name): the home component of an integration or e2e
  test module`; every `tests/integration/**/test_*.py` and `tests/e2e/**/test_*.py` adds
  `pytest.mark.component("<name>")` to its module-level `pytestmark` list, keeping other markers.
- Home and import checks: `tests/unit/test_component_boundaries.py` (`test_req760_…`,
  `test_req761_…`), `ast` only, imports resolved by `tests/importgraph.py::resolve_imports`; the
  temporary `TEST_IMPORT_DEBT: dict[str, tuple[str, ...]]` (test module path → imported non-contract
  modules, grouped by home) lives in `tests/components.py` and is deleted by the last rewrite task.
- Selector: `tests/affected.py::select_affected` reads each module's home with `ast`, keeps the rules
  of Decision 3 and drops `_cli_closure` and `_drives_cli`; `tests/conftest.py` changes only if the
  item filter needs the home.
- Bound: `tests/unit/test_affected.py` (`test_req762_…`), parametrized by component, real tree.
- Docs: `docs/architecture-target.md` "Components", `docs/agents/implementer.md` and
  `docs/agents/tester.md` ("Where tests go"), `docs/extending.md`, and the security documents
  (`REQ-175` (g), R-129, R-215, index lines for REQ-760 to REQ-762).
