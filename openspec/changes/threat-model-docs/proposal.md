# Proposal

## Why

- **The threat model is one file that keeps growing.** After the consolidation of threat-model-scope (archive `2026-10-26-threat-model-scope`, design.md "Measurements"), `docs/security/threat-model.md` was 1,218,242 bytes. Measured on `develop` at `c9c8abc` on 2026-10-29, it is 1,458,092 bytes and 5,554 lines. That is 240 KB more in three days. The parts are:

  | Part | Bytes |
  |---|---|
  | "Security requirements" (Requirement index with 245 lines, 99 REQ rows) | 317,078 |
  | "Risk register" (175 `R-*` rows) | 182,060 |
  | 44 change sections | 911,316 |
  | of these, `### Data flow …` subsections | 172,202 |
  | of these, STRIDE subsections | 402,389 |
  | "Data flow diagram — test-fake binaries" | 3,645 |
  | 3 diagrams in assessment sections | 4,720 |
  | Scope, trust boundaries, "Main threats" and the title | 47,638 |

  No agent can read the file whole. Every agent that needs one REQ row, one register row or one diagram has to search a 1.4 MB file.
- **The prompts already name separate files, but this repo does not have them.**
  - `tester.md` tells the tester to find the security test cases in `$SECURITY_DIR/security-requirements.md`, which does not exist in this repo.
  - `system-security-architect.md` names `dfd.md`, `threat-model.md`, `risk-register.md` and `security-requirements.md`.
  - The fake agent (`tests/fakes/agent`) writes the same four names.
  - `security-architect.md` names only `dfd.md`, "or a section in the threat model if that is where it lives".
- **Two rows are not security rows.** threat-model-scope (tasks 5.2 and 5.3) kept two functional rows in the table, each marked `(functional; kept until a spec holds it)`, because no spec stated them yet:
  - REQ-91: the codex resume forms are refused (`agent-strategies`, the codex analogue of REQ-75);
  - REQ-254: the fake agent's sessions stay in the suite's basetemp (test tooling, ADR-0042 D5).

  Both are implemented and tested: REQ-91 in `tests/e2e/test_req_tool_keys.py` and `tests/unit/test_config.py::test_codex_resume_forms_refused`, REQ-254 in `tests/integration/test_fake_agent.py`.

Expected sizes after the split, computed from the sections of the file at `c9c8abc`:

| File | Bytes |
|---|---|
| `threat-model.md` | about 778,000 |
| `security-requirements.md` | about 317,000 |
| `risk-register.md` | about 182,000 |
| `dfd.md` | about 180,000 |

The split makes the requirements, the register and the diagrams readable on their own. It does not make `threat-model.md` readable whole: its STRIDE subsections alone are 402 KB. Task 3.1 records the real numbers before the split and tasks 3.1 to 3.3 record them after it. Whether to split further is a measurement in the Workflow follow-up, not part of this change.

This change takes the candidates `beads-orch-mynt` (split the threat model) and `beads-orch-1nt1` (move REQ-91 and REQ-254 into specs).

Candidates: beads-orch-mynt, beads-orch-1nt1

## What Changes

- **This repo's threat model becomes four files in `docs/security/`.** They use the names the bundled prompts and the fake agent already use:
  - `threat-model.md` keeps the scope section, the trust boundaries, the change sections with their STRIDE and assessment text and mapping lines, and "Main threats and current controls". At the top it lists the other three files.
  - `security-requirements.md` gets the Requirement index and the REQ table.
  - `risk-register.md` gets the risk register.
  - `dfd.md` gets every data-flow diagram with its element and flow tables, grouped under the headings of their change sections.

  The text moves unchanged. Headings keep their text, so their anchors stay the same. No REQ, `R-`, DFD or STRIDE id is renumbered. `orch ids` already scans the whole `security_dir`, so id allocation does not change.
- **The requirement-index guard follows the move.** `tests/unit/test_req_index.py` reads `docs/security/security-requirements.md`. It also fails, naming the file, when another Markdown file in `docs/security/` holds a REQ row or an index line.
- **The bundled `security-architect.md` names the four files** as the layout it expects. A repo that keeps one file keeps it. First line, run rules and result JSON stay. The fake agent does not change.
- **REQ-91 and REQ-254 become spec requirements.** They are ADDED with their ids to `agent-strategies` ("A codex command cannot resume a session") and `test-harness` ("The fake agent keeps its sessions in the suite's basetemp"). Their rows are replaced by `spec` index lines. `pytest --collect-only -q --req-report` lists the same ids, and no test is renamed or removed. One unit test is added for the suite side of REQ-254.
- **Links and navigation.** The docs site's Architecture toctree lists the three new files. Links that point to a REQ row, an `R-` row or a diagram point to the new file: README, `docs/architecture.md`, `docs/extending.md`, `docs/agents/security-*.md`. ADRs stay as written. Their links to `threat-model.md` still resolve, and the file names where the other parts are.

No new `orch.toml` key, state field, result-file field, journal field, hook event, kind, label, CLI command or option, module of `beads_orch` or dependency. `tests/fakes/` does not change. Not BREAKING. The prompt change is a `changed` fragment.

Out of scope:
- Splitting `threat-model.md` further, for example STRIDE per change into its own files. The Workflow follow-up measures whether that is needed.
- Rewriting, condensing or re-rating any moved text.
- New REQ ids or new `security` rows.
- Orch reading or checking the files of a workspace's `security_dir`. orch never parses them.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `threat-modelling`: the repo model is kept in four files, the REQ table lives in `security-requirements.md`, and the architect prompt names the files.
- `test-harness`: the requirement-index guard reads `security-requirements.md` and refuses REQ rows in other files. The fake agent's session store gets a spec requirement (REQ-254).
- `agent-strategies`: a codex command cannot resume a session (REQ-91).

## Impact

- **Docs:**
  - new: `docs/adr/0069-threat-model-docs.md`;
  - ADR line in `docs/decisions.md`, status line of ADR-0044;
  - `docs/security/threat-model.md` (shrinks), and the new `docs/security/security-requirements.md`, `docs/security/risk-register.md` and `docs/security/dfd.md`;
  - `docs/index.md` (toctree), README, `docs/architecture.md`, `docs/extending.md`, `docs/agents/security-architect.md`, `docs/agents/security-reviewer.md`.
- **Prompt:** `src/beads_orch/prompts/security-architect.md`, with its first line unchanged, and `changelog.d/+threat-model-docs.changed.md`.
- **Tests:** offline, unit only.
  - `tests/unit/test_req_index.py` follows the move and gets one more scenario.
  - `tests/unit/test_prompts.py` gets one prompt-wording test.
  - One new unit test for REQ-254's suite side.
  - No `test_req<n>` test is renamed or removed.
- **Code:** none in `src/beads_orch` besides the prompt.
- **Security:** no new flow, store or input. The approval rule `security-dir` covers the new files as before, because it matches the directory.
