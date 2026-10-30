# Design

## Context

These facts come from `develop` at `c9c8abc` (2026-10-29): `docs/security/threat-model.md`, `tests/unit/test_req_index.py`, `src/beads_orch/prompts/`, `tests/fakes/agent`, `src/beads_orch/gitops.py` (`id_scan`), `src/beads_orch/approval.py`, `docs/conf.py`, `docs/index.md` and the archive `2026-10-26-threat-model-scope`.

- **Layout of the file.** In order:
  1. title and status;
  2. "Scope and risk acceptance";
  3. "Trust boundaries";
  4. "Data flow diagram — test-fake binaries", with its subsection "Implementation status of the test-fake controls";
  5. 44 change sections (`## <name> surfaces (ADR-n)` or `## <name> assessment (ADR-n)`). Each has `### Data flow of …`, `### STRIDE — …`, `### Requirement ↔ task mapping (…)` or assessment text. 25 of them have a `### Data flow` subsection. Three diagrams sit outside such a subsection: in "Needs-human-triage surfaces (ADR-0048)", "Id-allocation assessment (ADR-0051)" and "Runtime-visibility assessment (ADR-0057)";
  6. "Security requirements", holding `### Requirement index` and the REQ table;
  7. "Risk register";
  8. "Main threats and current controls".

  All 29 diagrams are Mermaid `flowchart LR` blocks.
- **The guard.** `problems(model, test_sources, spec_dirs)` cuts `## Security requirements` out of the model text and finds REQ rows (`| **REQ-n**`) and index lines (`| REQ-n | class | where |`) below `### Requirement index`. It checks that every test id resolves, that `merged` targets have a row and that `spec` capabilities have a spec file. `test_req_index_resolves_in_this_repo` passes `docs/security/threat-model.md` to it.
- **Ids.** `gitops.id_scan` greps `adr_dir`, `security_dir` and `decisions_file` on every local head. `security_dir = "docs/security"` covers new files in that directory with no change.
- **Approval.** The approval rule `security-dir` matches every path under `security_dir`, for example `docs/security/x.md` (`tests/unit/test_approval_decide.py`). Changes to the new files still need a human approval.
- **Docs site.** Sphinx with MyST builds with `-W` in the merge gate. `myst_heading_anchors = 4` makes a slug from each heading's text, and `test_req306_navigation` fails for a page that no toctree lists. No link in `docs/`, README or `src/` points at an anchor of `threat-model.md`. Links to the file itself are in README, `docs/architecture.md`, `docs/extending.md` (R-135, R-83), `docs/overview.md`, `docs/index.md`, `docs/agents/security-*.md` and 37 ADRs.
- **Prompts and fake.** `tester.md` points at `$SECURITY_DIR/security-requirements.md`. `system-security-architect.md` names `dfd.md`, `threat-model.md`, `risk-register.md` and `security-requirements.md`. `security-architect.md` names only `dfd.md`, "or a section in the threat model". The fake agent writes the four names below `security/`, and it recognises roles by first lines only.
- **REQ-91 and REQ-254.** The rows are marked `(functional; kept until a spec holds it)`.
  - REQ-91: `config._strategy_name` gives `codex` for `agent = "codex"`, or with no `agent` key for the program `codex` or `codex.exe`. `Config` load then raises `ConfigError` for an element of `cmd` that equals `resume` or `--last` (`_CODEX_RESUME`).
    - Tests: `tests/e2e/test_req_tool_keys.py` (`test_req91_*`), and `tests/unit/test_config.py::test_codex_resume_forms_refused` for each form.
    - Covered cases: substrings, `=` forms, prompt text and other letter case load. The same command under `generic` or `claude-code` loads. A reload logs `config reload failed` and keeps the old tools.
  - REQ-254: `tests/fakes/agent` stores sessions in `ORCH_TEST_FAKE_SESSIONS`, else in `<tempdir>/orch-fake-sessions`. The session fixture `_fake_session_store` in `tests/conftest.py` sets the variable to `tmp_path_factory.mktemp("fake-sessions")` and restores the earlier value afterwards. The test `tests/integration/test_fake_agent.py::test_req254_store_follows_the_suite_variable_not_the_temp_dir` checks the fake's side. No test checks the suite's side.

Goals:
- The requirements, the register and the diagrams can each be read without loading the rest.
- Every existing id, anchor text and test name stays.
- The guard keeps every REQ row in one place.
- The model holds no functional rows.

Non-goals:
- Making `threat-model.md` itself small enough to read whole.
- Changing any rule of ADR-0044: scope, scale, band, index classes.
- Orch reading `security_dir` files.

### Requirement numbers

No new REQ ids. ADR-0044 Decision 5 puts process and documentation rules into specs without `test_req<n>` names, and the split's requirements are such rules. Their tests are named after the behaviour. The two ADDED requirements of `agent-strategies` and `test-harness` keep their ids REQ-91 and REQ-254, and their existing `test_req91_*` and `test_req254_*` tests. The ADR number ADR-0069 is reserved (`orch-agent ids ADR-`).

| ID | Requirement | Capability |
|---|---|---|
| REQ-91 | A codex command cannot resume a session | agent-strategies |
| REQ-254 | The fake agent keeps its sessions in the suite's basetemp | test-harness |

## Decisions

### Decision 1: Four files with the names the prompts already use

`docs/security/` holds:

| File | Content |
|---|---|
| `threat-model.md` | Title and status, a short "Files of this model" list, "Scope and risk acceptance", "Trust boundaries", the change sections without their diagrams, "Main threats and current controls" |
| `security-requirements.md` | `# Security requirements`, then the Requirement index and the REQ table |
| `risk-register.md` | `# Risk register`, then the register's text and table |
| `dfd.md` | `# Data flow diagrams`, then the test-fake diagram and one `##` section per change section that has a diagram |

"Trust boundaries" stays in `threat-model.md`, because the scope section and the STRIDE rows name its zones. "Implementation status of the test-fake controls" also stays there, because it is a control status, not a diagram.

*Rejected:*
- **One file per change section** (`docs/security/changes/<name>.md`). That would make 44 files and invent a layout that no prompt names. The Workflow follow-up checks whether STRIDE needs a further split.
- **A directory `docs/security/threat-model/`.** It breaks every existing link to `threat-model.md` and the names in the prompts.
- **Keeping one file with a table of contents.** It does not reduce what an agent has to load.

### Decision 2: The text moves unchanged; headings keep their text

Each move cuts whole blocks and pastes them unchanged: sections, subsections, or a diagram with its element and flow tables.

- In `security-requirements.md` and `risk-register.md`, the former `##` heading becomes the file's `#` title, and `### Requirement index` becomes `## Requirement index`. The heading texts stay, so MyST gives the same slugs.
- In `dfd.md`, each group heading is the exact `##` heading of its change section in `threat-model.md`, and the moved `###` headings keep their level and text. So `dfd.md#<slug>` and `threat-model.md#<slug>` name the same change.
- In `threat-model.md`, a change section that lost its diagram gets one line in place of it: `Data flow: [dfd.md](dfd.md#<slug>)`.
- The title and status paragraph of `threat-model.md` keeps its wording. A new short list after it names the three files and what each holds.

*Rejected:*
- **Condensing or rewording while moving.** Then a review cannot check the move by lines (Decision 3), and the change would decide content that ADR-0044 left alone.
- **Explicit MyST targets `(name)=`** on every moved heading. No link uses an anchor of the file today, and keeping the heading texts is enough.

### Decision 3: Ids stay, and the move is checked by lines

No REQ, `R-`, DFD (`E…`, `P…`, `DS…`, `F…`, `DF…`, `TB…`) or STRIDE id is renumbered, reused or dropped. `orch ids` needs no change (Context, "Ids").

Each move task checks two things, with the numbers recorded in "Measurements":
- Every non-empty line of `docs/security/threat-model.md` at the task's base is still present in one of the four files. Present means the same count of identical lines, apart from the promoted headings of Decision 2.
- Every new line is a title, a "Files of this model" line or a `Data flow:` link line.

The check is a one-off script in the task, not a committed test. After the move nobody has the old file to compare against.

*Rejected:* **a committed test that compares with a git revision.** It would depend on the history of the repo and fail in a shallow clone.

### Decision 4: The guard reads `security-requirements.md` and keeps rows there

`test_req_index_resolves_in_this_repo` passes `docs/security/security-requirements.md` to `problems`. `problems` takes the requirements text, with the index under `## Requirement index` and REQ rows anywhere in the text.

A new check reads every other `*.md` file directly in `docs/security/`. It fails with `<file>: holds REQ rows or index lines` when a line there matches the REQ row or index line pattern. That stops a later security agent from writing a row back into `threat-model.md`, where the guard would not see it.

*Rejected:*
- **Concatenating all files for the guard.** Rows could then drift into any file.
- **A guard for `R-` rows.** No test names `R-` ids, and nothing checks the register today.

### Decision 5: `security-architect.md` names the four files

In "Your artefacts in `$SECURITY_DIR/`" the bullets name the files: `dfd.md`, `threat-model.md`, `security-requirements.md`, `risk-register.md`. One sentence says that a repo that keeps them in one file keeps that layout. The rule "Use the existing files and their ID schemes; create a missing one only if needed. Never recreate a file" stays word for word.

The first line, the run rules, the assessment and scope rules and the result JSON stay. `system-security-architect.md`, `tester.md` and `tests/fakes/agent` already use these names and do not change.

*Rejected:*
- **Requiring the split in every workspace.** A workspace's own model is its security architect's choice, and orch never reads it.
- **Leaving the prompt as it is.** Then the repo prompt keeps pointing new agents at "a section in the threat model", while `tester.md` names `security-requirements.md`.

### Decision 6: REQ-91 and REQ-254 become ADDED spec requirements with their ids

- `agent-strategies` gets "A codex command cannot resume a session" (REQ-91). It states the behaviour that exists today (Context).
- `test-harness` gets "The fake agent keeps its sessions in the suite's basetemp" (REQ-254). It has two sides: the fake reads the variable, and the suite sets it below its basetemp.

Both rows become index lines `| REQ-91 | spec | agent-strategies: A codex command cannot resume a session |` and `| REQ-254 | spec | test-harness: The fake agent keeps its sessions in the suite's basetemp |`. The guard resolves them through the open change's spec directories now, and through `openspec/specs` after the archive.

The suite side of REQ-254 has no test yet. One unit test checks that `ORCH_TEST_FAKE_SESSIONS` names an existing directory below `tmp_path_factory.getbasetemp()`. It reads only the environment and paths and starts no process.

The marker `(functional; kept until a spec holds it)` stays allowed by the threat-modelling requirement for later rows. After this change no row carries it.

*Rejected:*
- **MODIFYING "Invalid tool keys stop the configuration from loading"** to add the codex rule. A MODIFIED requirement repeats all its scenarios. It would also mix REQ-75's claude-code flags with REQ-91 under one heading, so the index line could not name a requirement of its own.
- **New REQ ids** for the two requirements. That would break the `--req-report` ids and the `test_req91_*` and `test_req254_*` names.
- **Marking the rows `obsolete`.** The behaviour is real and tested.

### Decision 7: Order of the work

1. The two rows become index lines in the single file (task 2.1).
2. Then the requirements move (3.1), then the register (3.2), then the diagrams (3.3). Each task depends on the one before.
3. The prompt and the links come last (4.1, 4.2).

Each move task adds its file to the Architecture toctree, so `sphinx -W` and `test_req306_navigation` pass after every merge.

*Rejected:*
- **Moves in parallel tickets.** All three cut from the same file and edit its top list, and three-way merges of a 1.4 MB file are slow to review.
- **One ticket for the whole split.** That review would hold 1.4 MB of moved text and the guard change at once.

## Invariants

The change touches no invariant:
- no push;
- branch moves only through `merge_into`;
- hooks never stop the loop;
- agent output stays untrusted data;
- the `TEST:` line remains the only executed ticket text.

orch's code does not change apart from one bundled prompt. That prompt only names files, and orch never parses them.

## Risks / Trade-offs

- **`threat-model.md` stays large, about 778 KB.** The STRIDE subsections are 402 KB of it. → Accepted for this change. The Workflow follow-up measures it and files a candidate if needed.
- **A security agent of this repo, working from memory, writes a REQ row into `threat-model.md`.** → The guard fails and names the file (Decision 4). The prompt and `docs/agents/security-architect.md` name the files.
- **An open branch that edits the old file's requirements or register merges after the split.** git cannot follow a move inside a file, so this gives a conflict. → The change merges as one; the conflict shows up in orch's merge, and the moved block is redone on the new file. Merging this change while no security ticket is open avoids the conflict.
- **Moved diagrams lose their context.** → Each `dfd.md` group keeps the change section's heading, and `threat-model.md` links to it.

## Migration Plan

- No migration for workspaces. The prompt change only names files, and a one-file layout stays allowed.
- Rollback: revert the change merge. The single file comes back from git, and the guard and the prompt go back to their earlier text.

## Measurements

Filled by tasks 3.1 to 3.3. For each, record:
- the bytes and lines of the four files before and after;
- the result of the line check of Decision 3;
- the ids that `pytest --collect-only -q --req-report` lists, which must equal the baseline.

Baseline from the proposal (`c9c8abc`, 2026-10-29): file 1,458,092 bytes, 5,554 lines; "Security requirements" 317,078; "Risk register" 182,060; data-flow parts 180,567 (172,202 + 3,645 + 4,720).

### Task 3.1 (requirements move)

Baseline at the task's base (measured on the file at `HEAD`): `threat-model.md` 1,457,005 bytes, 5,554 lines; "Security requirements" 315,991 bytes; "Risk register" 182,060 bytes; data-flow parts as in the proposal (not touched by this task). `--req-report` lists 325 id lines (REQ-4 … REQ-354) before and after.

After: `threat-model.md` 1,141,159 bytes, 5,034 lines; `security-requirements.md` 315,988 bytes, 523 lines. Line check: no lost line; the only new lines are the "Files of this model" title and its list line. The `--req-report` id lines equal the baseline (only the collected-test count grew from 7270 to 7272 by the two new guard cases).

### Task 3.2 (risk register move)

Baseline at the task's base (measured on the file at `HEAD`): `threat-model.md` 1,141,159 bytes, 5,034 lines; 175 `| **R-n**` rows (all in the "Risk register" section).

After: `threat-model.md` 959,168 bytes, 4,853 lines, 0 `R-` rows; `risk-register.md` 182,058 bytes, 181 lines, 175 `R-` rows (same as before). Line check: no lost line apart from the promoted heading `## Risk register` (now the title `# Risk register`); the only new lines are that title and the "Files of this model" list line for `risk-register.md`.

### Task 3.3 (data-flow move)

Baseline at the task's base (measured on the file at `HEAD`): `threat-model.md` 959,168 bytes, 4,853 lines, 29 Mermaid blocks (`risk-register.md` and `security-requirements.md` 0 each); data-flow parts as in the proposal (25 `### Data flow …` subsections 172,202 bytes, the test-fake section 3,645, the three loose Mermaid blocks 4,720).

After: `threat-model.md` 780,597 bytes, 2,950 lines, 0 Mermaid blocks; `dfd.md` 181,801 bytes, 2,019 lines, 29 Mermaid blocks; `security-requirements.md` 315,988 bytes, 523 lines, 0; `risk-register.md` 182,058 bytes, 181 lines, 0. Line check: no lost line; the only new lines are the title `# Data flow diagrams`, the "Files of this model" list line for `dfd.md`, the 29 `Data flow:` link lines (each slug matches a `##` heading of `dfd.md`) and the 28 `##` group headings of `dfd.md` (copies of the change section headings, `## Needs-human-triage surfaces (ADR-0048)` promoted from `###`).

## Open Questions

None.
