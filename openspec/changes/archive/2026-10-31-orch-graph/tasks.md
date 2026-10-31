# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. Run it after the repo's `gate_setup` (`. ~/.venvs/beads-orch-gate/bin/activate && export PYTHONPATH="$PWD/src"`). Keep the reserved ids: the ADDED requirements REQ-430..REQ-438 and the ADR number ADR-0085.

Tests are offline. The builders of `graph.py`, validation and the renderers are pure functions over hand-built rows, state, question records, journal lines and documents: `tests/unit`. The command is tested in process through `cli.main` with `beads.bd` replaced by a function that returns hand-built rows: `tests/unit`. One `tests/integration` test runs the command against a temporary workspace with the fake `bd`, because only that shows the real `bd list`/`bd show` shapes. No e2e test. No test is weakened; the flow-show tests and the generated docs diagrams stay as they are.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0085-orch-graph.md`.
  - Content: design Decisions 1–9 with their rejected alternatives (a second schema, levels per repo, all closed rows, `--repo`, a key per state machine, `human-approval` for `ready-to-merge`, estimates, wait reasons, an overlay in Mermaid or DOT, no BPMN), the invariants and the risks; the facts of the proposal's Why (the user requests of 2026-10-07 and 2026-10-28 on `beads-orch-fep`, the decision of 2026-10-19 that state-in-beads comes first, ADR-0080 and ADR-0081); the candidate and REQ-430..REQ-438; not BREAKING; the follow-ups `beads-orch-izs` (orch-ui reads `orch graph --format json`) and `beads-orch-esx` (estimates may add a key to `path`).
  - Add the ADR's line at the end of `docs/decisions.md` in the `[ADR-00NN]` style.
  - `docs/security/threat-model.md`: the Requirement index lines REQ-430..REQ-438 with class `spec`; an assessment paragraph: the command is read-only (no lock, no write, reading `bd` calls only), every ticket-derived string is cut and escaped per format, only checked ids reach `bd show`, and the JSON output is untrusted data for its readers (orch-ui).
  - Files: `docs/adr/0085-orch-graph.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify (unit): the doc checks and the requirement-index guard (`tests/unit/test_req_index.py`) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Schema

- [ ] 2.1 Validate the optional instance keys (design Decision 7; REQ-438).
  - `flowdef.validate`: the checks of `role`, `loops`, `path` and `queue` when present, one line per problem naming the instance; the `ticket` level's bound ids come from the document.
  - Files: `src/beads_orch/flowdef.py`, `tests/unit/test_flowdef_validate.py`.
  - Verify (unit): `test_req438_…` for the four scenarios, plus one parametrized case per invalid shape (`loops` value `-1`, `path` without `end`, `duration_s` `NaN`, `queue` `0`, `role` `1`); the existing REQ-402 and REQ-403 tests pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_flowdef_validate.py`

## 3. The instance layer

- [ ] 3.1 Classification and the step table (design Decisions 3 and 4; REQ-431, REQ-432). Depends on 2.1.
  - New `src/beads_orch/graph.py`: `instance_id(db, tid)`, `kind_of(...)`, `status_of(row)`, `step_of(...)` as pure functions over a row, the role kinds of `C.roles`, `state.json` sections, question records and the pipeline entries; every rule of the two tables of Decision 4.
  - Files: `src/beads_orch/graph.py`, `tests/unit/test_graph.py`.
  - Verify (unit): `test_req431_…` for the four scenarios; `test_req432_…` for the seven scenarios; one parametrized case per row of the ticket and change step tables, including `Change merged into develop` → `ticket:merged`, a close reason `Merged` without the space → `ticket:closed`, and a question answered by an agent → `ticket:closed`.
  - TEST: `python -m pytest -q tests/unit/test_graph.py`

- [ ] 3.2 Relations and selection (design Decisions 2 and 5; REQ-430, REQ-433). Depends on 3.1.
  - `graph.py`: `relations(...)` with every source of Decision 5, `parent-child` skipped, duplicates dropped, sorted; `select(rows_by_db, mode)` for live work, a ticket's tree and a change, plus the one-hop closure.
  - Files: `src/beads_orch/graph.py`, `tests/unit/test_graph_relations.py`.
  - Verify (unit): `test_req430_…` for the first four scenarios (the fifth is in 4.1); `test_req433_…` for the four scenarios; a review whose `review_of` is not its parent gives no `reviews` relation; a row `parent` that fails the id check falls back to the dotted id; equal inputs in a different order give equal relation lists.
  - TEST: `python -m pytest -q tests/unit/test_graph_relations.py`

- [ ] 3.3 Overlay keys (design Decision 6; REQ-434, REQ-435). Depends on 3.1.
  - `graph.py`: `loops_of(row, local)` from `shared.parse` and the `state.json` record (the larger counter); `path_of(...)` over `journal.read()` lines with the mapping of Decision 6, leaving out lines whose step is not in the document; `queue_positions(order)` from the `(db, candidate)` pairs of `loop.dispatch_order`.
  - Files: `src/beads_orch/graph.py`, `tests/unit/test_graph_overlay.py`.
  - Verify (unit): `test_req434_…` for the three scenarios plus a pipeline line mapped to `pipeline:<n>-<step>` for a change, and a malformed `orch` record that leaves the local counts; `test_req435_same_order_as_orch_queue`: an expedited and a plain ready ticket as in `tests/integration/test_queue_cli.py::test_req300_queue_order`, with `loop.dispatch_order`'s pairs given in process, and the positions equal to that order (the order itself stays proven by REQ-300's tests).
  - TEST: `python -m pytest -q tests/unit/test_graph_overlay.py`

## 4. Command and output

- [ ] 4.1 Renderers (design Decision 8; REQ-436). Depends on 2.1.
  - `flowrender.py`: the instance part of `text` (forest by `parent`, relation and path lines), `mermaid` and `dot` (one cluster per repo, one edge per relation), `bpmn` (one `textAnnotation` and `association` per node with instances, placed above the node, up to ten ids and `+<n> more`); each only when `instances` is not empty; ids and titles through the existing escaping helpers.
  - Files: `src/beads_orch/flowrender.py`, `tests/unit/test_flowrender.py`, `tests/unit/test_flowrender_bpmn.py`.
  - Verify (unit): `test_req436_…` for "Text tree", "Mermaid relations" and "BPMN overlay" on hand-built documents (the BPMN case compares every node shape's bounds with the document without instances); "Flow show unchanged": the existing renderer tests and `tests/unit/test_flow_docs.py` pass unchanged; `test_req437_hostile_title` for `text`, `mermaid`, `dot` and `bpmn`.
  - TEST: `python -m pytest -q tests/unit/test_flowrender.py tests/unit/test_flowrender_bpmn.py tests/unit/test_flow_docs.py`

- [ ] 4.2 `orch graph` (design Decisions 1, 2 and 9; REQ-430, REQ-436, REQ-437). Depends on 3.2, 3.3 and 4.1.
  - `graph.py`: `collect(mode) -> (doc, problems)` reads `all_issues` per repo, `bd show` for dependencies when a row has none (ids checked with `gitops._ID_OK`), `load_state()`, `q_all()`, `journal.read()` and `loop.dispatch_order(..., quiet=True)`; a failing repo becomes a problem line and is skipped.
  - `cli.py`: the subcommand `graph` with the optional positional `ticket`, `--change NAME` (mutually exclusive with it) and `--format {text,mermaid,dot,bpmn,json}`, help for the command and every option; `cmd_graph` checks the change name and the ticket (exit 2), builds, validates (problems on stderr, exit 1), renders, prints, and exits 1 when a repo failed.
  - `README.md`: `orch graph` in the command list. `docs/reference/cli.md`: the command, if that page lists commands by hand (it is checked by `test_docs_reference.py`).
  - Files: `src/beads_orch/graph.py`, `src/beads_orch/cli.py`, `README.md`, `docs/reference/cli.md`, `tests/unit/test_graph_cli.py`, `tests/unit/test_cli_help.py`, `tests/integration/test_req_graph.py`.
  - Verify (unit, `cli.main` in process with a `tmp_path` workspace and `beads.bd` returning hand-built rows): "Unknown ticket" of REQ-430; `test_req437_…` "While orch run runs" (instance lock file present, `state.json` bytes and the data directory's listing equal before and after, a replaced `util.sh` and a `bd` stub that fails the test on any subcommand other than `list`, `show` and `ready`) and "One repo fails". The help and completion tests cover the new command.
  - Verify (integration, fake `bd`, one test): `test_req430_graph_json_with_fake_bd` creates a change ticket, a child, a review child and a `discovered-from` finding with the fake `bd`, runs `orch graph --change <name> --format json`, and checks that `flowdef.validate` returns nothing, the kinds and the `discovered-from` relation.
  - TEST: `python -m pytest -q tests/unit/test_graph_cli.py tests/unit/test_cli_help.py tests/unit/test_docs_reference.py tests/integration/test_req_graph.py`

## 5. Docs

- [ ] 5.1 Graph reference, architecture and the fragment (REQ-401 modified, REQ-436). Depends on 4.2.
  - `docs/reference/flow-graph.md`: `orch graph` fills the instance layer; instance `id` `<repo>:<bead id>`; the optional keys `role`, `loops`, `path`, `queue` with types; the `rel` values and their direction; the kind rules and the step table (or a link to ADR-0085); the validation rule 6 extended by the optional keys; the sentence "orch emits both lists empty" becomes "`orch flow show` emits both lists empty".
  - `docs/architecture.md`: `graph.py` in the module map; a security-model line that `orch graph` is read-only and escapes ticket text.
  - `changelog.d/+orch-graph.added.md`: `orch graph` shows how tickets, changes, reviews, questions and work packages relate across repos, where each stands in the flow, its queue position, loop counts and measured path, as text, Mermaid, DOT, BPMN or the `orch-flow` JSON document.
  - Files: `docs/reference/flow-graph.md`, `docs/architecture.md`, `changelog.d/+orch-graph.added.md`.
  - Verify (unit): the docs reference test and the strict docs build pass; `towncrier build --draft --version 0.0.0` lists the fragment.
  - TEST: `python -m pytest -q tests/unit/test_docs_reference.py tests/unit/test_docs_site.py tests/unit/test_flow_docs.py`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, and `openspec validate orch-graph --strict`.
  - Check that every scenario of both delta specs has a test named in tasks 2.1–4.2, and that `orch flow show` output in every format equals its output on `develop` before this change (the existing renderer and docs tests).
  - Files: none beyond the fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - TEST: `openspec validate orch-graph --strict`

## Workflow follow-up

- The pipeline step `close-candidates` closes candidate `beads-orch-fep` with the change. `beads-orch-izs` (orch-ui) and `beads-orch-esx` (estimates) stay open; they can now read `orch graph --format json`.
- After the release, run `orch graph --change orch-graph` and `orch graph --format json` in this workspace and record the outputs' instance and relation counts on the change epic; a step or relation that does not match `bd show` becomes a bug ticket.
- After the release, measure one `orch graph --format json` run without argument in this workspace: wall time, and the number of `bd` calls (count `bd` starts, for example with a `PATH` wrapper that logs and execs the real `bd`). Record both on the change epic; if the `bd show` calls dominate, file a ticket to read dependencies in one call.
