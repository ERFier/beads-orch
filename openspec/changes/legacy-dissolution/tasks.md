# Tasks

Every step group is one branch off develop. It ends with the full gate, a merge into develop by compare-and-swap, and the closing of its Beads ticket with the check named (ADR-0168 Decision 7). The "Plan" task of each group writes "Cut of P2-n" into design.md before any code moves. The user is asked only when the cut raises a question (user decision 2026-11-12); otherwise the code step follows directly.

## 1. Decision record and tooling

- [x] 1.1 Decision record: ADR-0168 is the record and stays unedited. Record the refinements of design Decision 4 (`pool` → platform, `agentcli` → app, the `state` and `decisions` splits) as notes on tickets `beads-orch-gvnro.6`, `.8` and `.9`. Verified by `bd show` of each ticket.
- [x] 1.2 Add `scripts/layer_cut.py`, the dependency classifier of design Decision 2. It reports each top-level name with the outer modules it reaches transitively, and whether it starts a process. Verified by a unit test in `tests/unit` on a small fixture module, plus ruff and mypy.
- [x] 1.3 Add the layer test of REQ-722 in report-only form: it lists modules outside the layers and reads the legacy list as allowed. Verified by a unit test that fails for a fixture `extra.py` (tests/unit).

## 2. P2-6: beads, shared, state, decisions (beads-orch-gvnro.6)

- [x] 2.1 Plan: write "Cut of P2-6". It covers the names of `beads`, `shared`, `state` and `decisions`, their targets (`adapters/beads/`, `store/state.py`, `store/decisions.py`, `app/state_text.py`, `app/decisions.py`), and the edges broken: `state` → beads and shared, `decisions` → beads, `adapters.gatebackends` → `take_remote_run`, `adapters.reviewreq` → `OID_RE` and `approval_of`. Verified by the cut section in design.md listing every top-level name; open questions go to the user.
- [x] 2.2 Turn `adapters/beads.py` into the package `adapters/beads/` and move `beads` and `shared` into it with the codemod. Verified by the import check and `from beads_orch.adapters.beads import BeadsTracker` still importing (tests/unit).
- [x] 2.3 Split `state` and `decisions` into store and app, as in design Decision 4. Bind the shared-record writer and the decision-map loader from app (design Decision 3), and make the store functions refuse loudly when unbound. Verified by a unit test of the binding and the unbound refusal (tests/unit), and by the full suite.
- [x] 2.4 Break the adapter edges into `state`: pass `take_remote_run` into the gate backends from `app.gate`, move `OID_RE` to core, and move `_read_approval` to `app.reviewreq`. Verified by the import check.
- [x] 2.5 Update the docs: `docs/architecture.md` rows, the `docs/extending.md` imports (`beads.bd_close` and others) and the changelog fragment. Update the ratchet with `python tests/unit/test_legacy_ratchet.py --write`. Verified by `test_docs_labels`, the ratchet test, and executing the `extending.md` imports (REQ-724).
- [x] 2.6 Run the full gate. Merge into develop by compare-and-swap, and close `beads-orch-gvnro.6` with the check named. Verified by the gate log (EXIT 0) and an identical tree on develop.

## 3. P2-7: gitops (beads-orch-gvnro.7)

- [ ] 3.1 Plan: write "Cut of P2-7" from the classifier output. Name the modules of the `adapters/git/` package (design Decision 5) and of the app target. Name the edges broken: `adapters.specs` → `needs_human` and `_ID_OK`, `adapters.reviewreq` → `approval_tip`, `adapters.gate` → `_head`. Verified by the cut section in design.md listing every top-level name; open questions go to the user.
- [ ] 3.2 Turn `adapters/git.py` into the package `adapters/git/` and move the git-only mechanics into it. Move the orchestration into app, as the cut says. Verified by the import check and the full suite.
- [ ] 3.3 Point the REQ-596 gate test (no `update-ref` or `commit-tree` outside the git adapter) at the package. Verified by the test failing for a planted `update-ref` call in an app module (tests/unit).
- [ ] 3.4 Update the docs (architecture rows, extending.md gitops helpers) and the ratchet. Run the full gate, merge, and close `beads-orch-gvnro.7` with the check named. Verified by the gate log and the identical tree.

## 4. P2-8: agents and agentcli (beads-orch-gvnro.8)

- [ ] 4.1 Plan: write "Cut of P2-8". The process part of `agents` (wrapper files, install check, strategy environment and call, run classification) goes to adapters, conforming to `ports.agent_runner` where it fits. Prompt assembly, `ticket_context` and `run_agent` go to `app/agents.py`. `agentcli` goes to `app/agentcli.py`. Verified by the cut section in design.md listing every top-level name; open questions go to the user.
- [ ] 4.2 Move the code with the codemod. Verified by the import check, mypy (port conformance), and prompts rendered byte-identical for the fake tickets (REQ-726, tests/integration).
- [ ] 4.3 Update the docs and the ratchet. Run the full gate, merge, and close `beads-orch-gvnro.8` with the check named. Verified by the gate log and the identical tree.

## 5. P2-9: approval, candidates, archive, pool, progress, doctor, preflight, graph (beads-orch-gvnro.9)

- [ ] 5.1 Plan: write "Cut of P2-9". It covers:
  - `pool` and `progress` to platform;
  - the pure names of `approval` (`clean`, `decision_text` and the rest the classifier finds) to `core.approval`;
  - the rest of `approval`, and `candidates`, `archive`, `doctor`, `preflight` and `graph`, to app;
  - the edges broken: `pool` → `state` and `gitops`, and adapters → `approval`.

  Verified by the cut section in design.md listing every top-level name; open questions go to the user.
- [ ] 5.2 Break the `pool` edges: move `gate_waits_with_targets` into `app.admission`, and turn `gate_expedited` into a flag passed by the caller. Verified by the import check for platform and the admission and gate tests.
- [ ] 5.3 Move the modules with the codemod. Verified by the import check and the full suite.
- [ ] 5.4 Update the docs (the `extending.md` doctor checks) and the ratchet. Run the full gate, merge, and close `beads-orch-gvnro.9` with the check named. Verified by the gate log and the identical tree.

## 6. P2-10: kinds (beads-orch-gvnro.10)

- [ ] 6.1 Plan: write "Cut of P2-10", the `app/kinds/` package with one module per kind and a shared module for what several kinds use (`needs_human`, `emit`, `notify_event` and others). Move `PROMPT_RUN_TIME` to core. Resolve the `app.specs` → `kinds` cycle and remove the two lazy imports marked "P2-10 resolves it". Verified by the cut section in design.md listing every top-level name; open questions go to the user.
- [ ] 6.2 Move the code with the codemod. Verified by the import check, `grep "P2-10 resolves it"` finding nothing, and the full suite.
- [ ] 6.3 Update the docs (`extending.md` `kinds.needs_human`) and the ratchet. Run the full gate, merge, and close `beads-orch-gvnro.10` with the check named. Verified by the gate log and the identical tree.

## 7. P2-11: pipeline (beads-orch-gvnro.11)

- [ ] 7.1 Plan: write "Cut of P2-11", the `app/pipeline/` package (`Outcome`, `Kind`, `StepContext`, and the steps by theme). Make public the private names `app.merge` uses, or move the git helpers among them (`_is_ancestor`, `_rev`, `git`) to `adapters/git`. Verified by the cut section in design.md listing every top-level name; open questions go to the user.
- [ ] 7.2 Move the code with the codemod. Verified by the import check and the full suite.
- [ ] 7.3 Update the docs (`extending.md` `pipeline.Outcome`) and the ratchet. Run the full gate, merge, and close `beads-orch-gvnro.11` with the check named. Verified by the gate log and the identical tree.

## 8. P2-12: loop (beads-orch-gvnro.12)

- [ ] 8.1 Plan: write "Cut of P2-12", the `app/loop/` package. Make public the names `app.readmodel` uses (`_until_text` and others), and keep the lazy `preflight` import only if the cut shows a cycle. Verified by the cut section in design.md listing every top-level name; open questions go to the user.
- [ ] 8.2 Move the code with the codemod. Update the docs and the ratchet. Run the full gate, merge, and close `beads-orch-gvnro.12` with the check named. Verified by the import check, the gate log and the identical tree.

## 9. P2-13: cli and the end of the legacy layer (beads-orch-gvnro.13)

- [ ] 9.1 Plan: write "Cut of P2-13", the `app/cli/` package with one module per command group (52 parsers), `main` in `__init__`, and `agentcli` as `app/cli/agent.py`. Verified by the cut section in design.md listing every top-level name; open questions go to the user.
- [ ] 9.2 Record the help texts of `orch` and every subcommand on develop as a test snapshot, before any code moves (design Decision 7). Verified by the snapshot test passing on develop (tests/integration).
- [ ] 9.3 Move `cli` with the codemod. Point `[project.scripts] orch` and `__main__.py` at `app.cli`. Verified by the snapshot test, tab completion offering the same words (tests/unit), and `python -m beads_orch --help` (REQ-725).
- [ ] 9.4 End the legacy layer:
  - remove `legacy` from `LAYERS`;
  - remove the ratchet file and its test;
  - turn the REQ-722 layer test strict;
  - check that the REQ-723 import check rejects store → adapters.

  Verified by the layer and import tests (tests/unit).
- [ ] 9.5 Update `docs/architecture.md` (the module map), `docs/architecture-target.md` (phase 2 done), `docs/extending.md` and the bundled skills that name modules. Verified by executing every `extending.md` import, and by `test_docs_labels`.
- [ ] 9.6 Integration: run the merge gate (`ruff check . && ruff format --check . && mypy && pytest`) and `openspec validate legacy-dissolution --strict`. Merge, and close `beads-orch-gvnro.13` and the epic `beads-orch-gvnro` with the checks named. Verified by the gate log, the validate output and `bd show`.

## Workflow follow-up

- Archive this change by hand after 9.6, without orch (user decision 2026-11-11), so `layer-boundaries` enters `openspec/specs`.
- Ask the user before `orch undrain`.
- The candidate `beads-orch-blh3q` is closed as planned by this change.
