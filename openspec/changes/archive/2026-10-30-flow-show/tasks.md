# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. Run it after the repo's `gate_setup` (`. ~/.venvs/beads-orch-gate/bin/activate && export PYTHONPATH="$PWD/src"`). Keep the reserved ids: the ADDED requirements REQ-399..REQ-408 and the ADR number ADR-0080.

Tests are offline and in process: the definition, drift, validation, renderers and layout are pure functions, and `orch flow show` is called through `cli.main` in process with a `tmp_path` workspace (`orch.toml` only; the command starts no process). No integration or e2e test: nothing needs a real process, git or a fake. No test is weakened.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0080-flow-show.md`.
  - Content: design Decisions 1–9, their rejected alternatives (flow engine, data file, AST derivation, JSON Schema file, two documents, networkx, SVG/PNG, Graphviz program, `grandalf` extra, BPMN without diagram data, build-time rendering), the invariants and the risks; the facts of the proposal's Why (the user input of 2026-10-28 on `beads-orch-skqr`, the flow spread over `pipeline.py`, `kinds.py` and `gitops.py`, the four `[general]` bounds, the hand-written diagrams, the missing document for orch-ui, AGENTS.md and ADR-0058 on runtime tools); the candidate and REQ-399..REQ-408; not BREAKING; the follow-ups `beads-orch-fep` (instance layer), `beads-orch-gej3` (flow-config, reuses `validate`) and `beads-orch-izs` (orch-ui reads `orch-flow` v1).
  - Add the ADR's line at the end of `docs/decisions.md` in the `[ADR-00NN]` style.
  - `docs/security/threat-model.md`: the Requirement index lines REQ-399..REQ-408 with class `spec`; an assessment paragraph: the command is read-only (no state, lock, `bd`, process or write), its strings come from code and validated configuration, every renderer escapes ids and labels (REQ-407), BPMN is marked not executable, and the instance layer's ticket titles will pass through `flow.one_line` when orch-graph fills it.
  - Files: `docs/adr/0080-flow-show.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify (unit): the doc checks and the requirement-index guard (`tests/unit/test_req_index.py`) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. The flow as data

- [ ] 2.1 The definition and `build` (design Decisions 1, 3 and 6; REQ-399, REQ-401, REQ-404).
  - New `src/beads_orch/flowdef.py`: frozen dataclasses `Node`, `Edge`, `Bound`, `Guard`; the ticket and change levels and the guards as module data with the nodes, edges and bounds of Decision 1; the pipeline step templates for the nine built-in step kinds (`command:` and `human:` by prefix); `build(cfg, db, levels=None) -> dict` returning the document of Decision 3 with the effective bound values from `cfg.general` (defaults when unset) and the pipeline level of Decision 6 from `cfg.pipelines`, plugin step kinds looked up in `hooks.STEP_KINDS`.
  - Files: `src/beads_orch/flowdef.py`, `tests/unit/test_flowdef.py`.
  - Verify (unit): `test_req399_…` for the three scenarios; `test_req401_enumerations`; `test_req404_…` for the four scenarios (the plugin step registered in process with `hooks.step_kind` and removed afterwards); `Config` objects built from `tmp_path` `orch.toml` files as the existing config tests do.
  - TEST: `python -m pytest -q tests/unit/test_flowdef.py`

- [ ] 2.2 Drift check (design Decision 2; REQ-400). Depends on 2.1.
  - `flowdef.drift(definition=None) -> list[str]` with the four checks of Decision 2; the definition argument (default: the shipped one) lets tests pass an altered copy. Imports of the referenced modules happen inside `drift`. The template is read with `importlib.resources` from `beads_orch.templates`.
  - Files: `src/beads_orch/flowdef.py`, `tests/unit/test_flowdef.py`.
  - Verify (unit): `test_req400_…` for the four scenarios; "New built-in step kind" registers `deploy` with `builtin=True` in process and restores `hooks.STEP_KINDS` and `hooks.BUILTIN_STEP_KINDS` afterwards; a case that a bound default differing from the template gives a line.
  - TEST: `python -m pytest -q tests/unit/test_flowdef.py`

- [ ] 2.3 Validation (design Decision 4; REQ-402, REQ-403). Depends on 2.1.
  - `flowdef.validate(doc) -> list[str]` with the six rules of Decision 4: shape and enumerations, one start and an end, reachability both ways, the iterative Tarjan check of cycles, the guard table for `moves`, and the instance layer.
  - Files: `src/beads_orch/flowdef.py`, `tests/unit/test_flowdef_validate.py`.
  - Verify (unit): `test_req402_…` for the four scenarios (altered copies of the built document; "Built-in flow is valid" over default configuration and a pipeline with every built-in step kind and a plugin step); `test_req403_…` for the three scenarios; one case per shape rule, parametrized.
  - TEST: `python -m pytest -q tests/unit/test_flowdef_validate.py`

## 3. Output

- [ ] 3.1 Text, Mermaid, DOT and JSON renderers (design Decisions 5 and 8; REQ-405 formats, REQ-407 escaping). Depends on 2.1.
  - New `src/beads_orch/flowrender.py`: `render(doc, fmt) -> str` for `text`, `mermaid`, `dot` and `json` as in Decision 5; one escaping helper per format; labels through `flow.one_line`.
  - Files: `src/beads_orch/flowrender.py`, `tests/unit/test_flowrender.py`.
  - Verify (unit): for each format, the expected output of a small hand-built document (start, task, gate, end, one bounded loop) compared as a string; `test_req407_hostile_label` for `mermaid` and `dot` (the BPMN part is in 3.2).
  - TEST: `python -m pytest -q tests/unit/test_flowrender.py`

- [ ] 3.2 BPMN and the layout (design Decision 7; REQ-406). Depends on 3.1.
  - `flowrender.layout(level) -> (positions, waypoints)` with the five steps of Decision 7; `render(doc, "bpmn")` with `xml.etree.ElementTree`, the BPMN 2.0 and BPMNDI namespaces, one participant and non-executable process per level, the shape and edge elements, pools stacked.
  - Files: `src/beads_orch/flowrender.py`, `tests/unit/test_flowrender_bpmn.py`.
  - Verify (unit): `test_req406_…` for the three scenarios (parse with `xml.etree.ElementTree`, count shapes and edges; render twice and compare; check the two named edges' coordinates); every id is a valid NCName; `test_req407_hostile_label` for `bpmn`. A layout of every level of the built document has no two shapes overlapping.
  - TEST: `python -m pytest -q tests/unit/test_flowrender_bpmn.py`

- [ ] 3.3 `orch flow show` (design Decisions 5 and 8; REQ-405, REQ-407). Depends on 2.3, 3.1 and 3.2.
  - `cli.py`: the subcommand group `flow` with `show`, options `--repo DB`, `--level {pipeline,change,ticket}`, `--format {text,mermaid,dot,bpmn,json}`, help for the command and every option; `cmd_flow_show` loads the configuration like `orch prompts show`, checks the repo (exit 2 naming it), builds, validates (problems on stderr, exit 1), renders and prints. No lock, no state, no `bd`.
  - `README.md`: `orch flow show` in the command list. `docs/reference/cli.md`: the command, if that page lists commands by hand (it is checked by `test_docs_reference.py`).
  - Files: `src/beads_orch/cli.py`, `README.md`, `docs/reference/cli.md`, `tests/unit/test_flow_cli.py`, `tests/unit/test_cli_help.py`.
  - Verify (unit, `cli.main` in process with a `tmp_path` workspace): `test_req405_…` for the four scenarios plus `test_req401_json_document`; `test_req407_no_side_effects` with the instance lock file present, `beads.bd` and `util.sh` replaced by functions that fail the test, and the data directory's listing equal before and after. The help and completion tests cover the new command.
  - TEST: `python -m pytest -q tests/unit/test_flow_cli.py tests/unit/test_cli_help.py tests/unit/test_docs_reference.py`

## 4. Docs

- [ ] 4.1 Generated diagrams, the graph reference and the fragment (design Decisions 3 and 9; REQ-408). Depends on 3.3.
  - `docs/architecture.md`: in "Flow", the subsection "The flow as data" with the three generated blocks and their markers, the example pipeline steps named above the pipeline block, a link from "A ticket's life" to the ticket block; `flowdef.py` and `flowrender.py` in the module map; a security-model line that the command is read-only.
  - `docs/guide/ticket-life.md`: a link to the generated ticket diagram.
  - New `docs/reference/flow-graph.md`: the `orch-flow` v1 document (every key, type and enumeration of Decision 3), the instance layer and its `step` link, the validation rules of Decision 4, the compatibility rule; add it to the reference toctree of `docs/index.md`.
  - New `tests/unit/test_flow_docs.py`: builds the three blocks with `flowdef.build` and `flowrender.render` in process for a `tmp_path` config with the example steps and default `[general]`, and compares them with the blocks between the markers; on a difference its message holds the regenerated block.
  - `changelog.d/+flow-show.added.md`: `orch flow show` prints the change and ticket flow as text, Mermaid, DOT, BPMN or the `orch-flow` JSON document.
  - Files: `docs/architecture.md`, `docs/guide/ticket-life.md`, `docs/reference/flow-graph.md`, `docs/index.md`, `changelog.d/+flow-show.added.md`, `tests/unit/test_flow_docs.py`.
  - Verify (unit): `test_req408_…` for both scenarios ("Stale diagram" alters a copy of the built document in process); the docs reference test and the strict docs build pass; `towncrier build --draft --version 0.0.0` lists the fragment.
  - TEST: `python -m pytest -q tests/unit/test_flow_docs.py tests/unit/test_docs_reference.py tests/unit/test_docs_site.py`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, and `openspec validate flow-show --strict`.
  - Check that every scenario of the delta spec has a test named in tasks 2.1–4.1, and that `flowdef.drift()` and `flowdef.validate` of the built document return nothing.
  - Files: none beyond the fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - TEST: `openspec validate flow-show --strict`

## Workflow follow-up

- The pipeline step `close-candidates` closes candidate `beads-orch-skqr` with the change. `beads-orch-fep`, `beads-orch-gej3` and `beads-orch-izs` stay open; they can now build on `orch-flow` v1.
- After the release, run `orch flow show --format bpmn --level ticket > /tmp/ticket.bpmn` in this workspace and ask the human (`orch-agent ask --answerer human`) to open it in bpmn.io or Camunda Modeler and say whether the diagram is readable; a layout problem becomes a bug ticket.
- After the release, run `orch flow show` for this repo and check that its pipeline level lists the steps of this repo's `[repos.beads-orch.pipeline] steps` in order; record the output on the change epic.
