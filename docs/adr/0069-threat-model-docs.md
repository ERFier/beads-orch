# ADR-0069: The repo threat model is kept in four files, and REQ-91 and REQ-254 move into specs

Status: Accepted · Date: 2026-10-29 · Candidates `beads-orch-mynt`, `beads-orch-1nt1` · Spec `openspec/changes/threat-model-docs` · Amends ADR-0044 (the repo model in four files; REQ-91 and REQ-254 moved into specs) · Builds on ADR-0044 Decision 5 (functional rules go to OpenSpec specs), Decision 8 (requirement index; ids and test names stay) and Decision 11 (the unit guard), ADR-0051 (id allocation scans `security_dir`)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0177](0177-security-docs-split.md) (D1, D4, D5).

## Context

- **The threat model is one file that keeps growing.** After threat-model-scope (ADR-0044, archive `2026-10-26-threat-model-scope`), `docs/security/threat-model.md` was 1,218,242 bytes. Measured on `develop` at `c9c8abc` on 2026-10-29, it is 1,458,092 bytes and 5,554 lines: 240 KB more in three days. The parts are:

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
- **The prompts already name separate files, but this repo does not have them.** `tester.md` points the tester at `$SECURITY_DIR/security-requirements.md`, which does not exist here. `system-security-architect.md` names `dfd.md`, `threat-model.md`, `risk-register.md` and `security-requirements.md`, and the fake agent (`tests/fakes/agent`) writes the same four names below `security/`. Only `security-architect.md` names just `dfd.md`, "or a section in the threat model if that is where it lives".
- **Two rows are not security rows.** ADR-0044 Decision 8 kept rows whose behaviour no spec stated yet, marked `(functional; kept until a spec holds it)`. Two remain:
  - REQ-91: the codex resume forms are refused. `config._strategy_name` gives `codex` for `agent = "codex"`, or with no `agent` key for the program `codex` or `codex.exe`; `Config` load then raises `ConfigError` for an element of `cmd` that equals `resume` or `--last` (`_CODEX_RESUME`). Tested by `tests/e2e/test_req_tool_keys.py` (`test_req91_*`) and `tests/unit/test_config.py::test_codex_resume_forms_refused`.
  - REQ-254: `tests/fakes/agent` stores sessions in `ORCH_TEST_FAKE_SESSIONS`, else in `<tempdir>/orch-fake-sessions`; the session fixture `_fake_session_store` in `tests/conftest.py` sets the variable to `tmp_path_factory.mktemp("fake-sessions")` and restores it afterwards. `tests/integration/test_fake_agent.py::test_req254_store_follows_the_suite_variable_not_the_temp_dir` checks the fake's side; no test checks the suite's side.

This ADR takes the candidates `beads-orch-mynt` (split the threat model) and `beads-orch-1nt1` (move REQ-91 and REQ-254 into specs).

Facts the decisions rely on (`develop` at `c9c8abc`, 2026-10-29: `docs/security/threat-model.md`, `tests/unit/test_req_index.py`, `src/beads_orch/prompts/`, `tests/fakes/agent`, `src/beads_orch/gitops.py`, `src/beads_orch/approval.py`, `docs/conf.py`, `docs/index.md`):

- **Layout of the file**, in order: title and status; "Scope and risk acceptance"; "Trust boundaries"; "Data flow diagram — test-fake binaries" with "Implementation status of the test-fake controls"; 44 change sections (`## <name> surfaces (ADR-n)` or `## <name> assessment (ADR-n)`), 25 of them with a `### Data flow` subsection and three more with a diagram outside one (ADR-0048, ADR-0051 and ADR-0057 sections); "Security requirements" with `### Requirement index` and the REQ table; "Risk register"; "Main threats and current controls". All 29 diagrams are Mermaid `flowchart LR` blocks.
- **The guard.** `problems(model, test_sources, spec_dirs)` cuts `## Security requirements` out of the model text and finds REQ rows (`| **REQ-n**`) and index lines (`| REQ-n | class | where |`) below `### Requirement index`. `test_req_index_resolves_in_this_repo` passes `docs/security/threat-model.md`.
- **Ids.** `gitops.id_scan` greps `adr_dir`, `security_dir` and `decisions_file` on every local head; `security_dir = "docs/security"` covers new files in that directory with no change.
- **Approval.** The approval rule `security-dir` matches every path under `security_dir` (`tests/unit/test_approval_decide.py`), so changes to new files there still need a human approval.
- **Docs site.** Sphinx with MyST builds with `-W` in the merge gate; `myst_heading_anchors = 4` makes slugs from heading text; `test_req306_navigation` fails for a page no toctree lists. No link in `docs/`, README or `src/` points at an anchor of `threat-model.md`; links to the file itself are in README, `docs/architecture.md`, `docs/extending.md`, `docs/overview.md`, `docs/index.md`, `docs/agents/security-*.md` and 37 ADRs.

Goals: the requirements, the register and the diagrams can each be read without loading the rest; every existing id, anchor text and test name stays; the guard keeps every REQ row in one place; the model holds no functional rows.

Non-goals: making `threat-model.md` itself small enough to read whole; changing any rule of ADR-0044 (scope, scale, band, index classes); orch reading `security_dir` files.

Out of scope (proposal): splitting `threat-model.md` further, for example STRIDE per change (the Workflow follow-up measures whether that is needed); rewriting, condensing or re-rating any moved text; new REQ ids or new `security` rows.

### Requirement numbers

No new REQ ids. ADR-0044 Decision 5 puts process and documentation rules into specs without `test_req<n>` names, and the split's requirements are such rules; their tests are named after the behaviour. The two ADDED spec requirements keep their ids REQ-91 and REQ-254 and their existing `test_req91_*` and `test_req254_*` tests. ADR-0069 was reserved the same way. No new `R-` id.

| ID | Class | Requirement | Capability |
|---|---|---|---|
| REQ-91 | `spec` | A codex command cannot resume a session | `agent-strategies` |
| REQ-254 | `spec` | The fake agent keeps its sessions in the suite's basetemp | `test-harness` |

### Expected sizes

Computed from the sections of the file at `c9c8abc`:

| File | Bytes |
|---|---|
| `threat-model.md` | about 778,000 |
| `security-requirements.md` | about 317,000 |
| `risk-register.md` | about 182,000 |
| `dfd.md` | about 180,000 (172,202 + 3,645 + 4,720 = 180,567) |

The split makes the requirements, the register and the diagrams readable on their own. It does not make `threat-model.md` readable whole: its STRIDE subsections alone are 402 KB. The move tasks record the real numbers before and after in the change's `design.md` "Measurements".

## Decision

### 1. Four files with the names the prompts already use

`docs/security/` holds:

| File | Content |
|---|---|
| `threat-model.md` | Title and status, a short "Files of this model" list, "Scope and risk acceptance", "Trust boundaries", the change sections without their diagrams, "Main threats and current controls" |
| `security-requirements.md` | `# Security requirements`, then the Requirement index and the REQ table |
| `risk-register.md` | `# Risk register`, then the register's text and table |
| `dfd.md` | `# Data flow diagrams`, then the test-fake diagram and one `##` section per change section that has a diagram |

"Trust boundaries" stays in `threat-model.md`, because the scope section and the STRIDE rows name its zones. "Implementation status of the test-fake controls" also stays there: it is a control status, not a diagram.

Rejected:

- **One file per change section** (`docs/security/changes/<name>.md`). That makes 44 files and invents a layout no prompt names. The Workflow follow-up checks whether STRIDE needs a further split.
- **A directory `docs/security/threat-model/`.** It breaks every existing link to `threat-model.md` and the names in the prompts.
- **Keeping one file with a table of contents.** It does not reduce what an agent has to load.

### 2. The text moves unchanged; headings keep their text

Each move cuts whole blocks and pastes them unchanged: sections, subsections, or a diagram with its element and flow tables.

- In `security-requirements.md` and `risk-register.md`, the former `##` heading becomes the file's `#` title, and `### Requirement index` becomes `## Requirement index`. The heading texts stay, so MyST gives the same slugs.
- In `dfd.md`, each group heading is the exact `##` heading of its change section in `threat-model.md`, and the moved `###` headings keep their level and text. So `dfd.md#<slug>` and `threat-model.md#<slug>` name the same change.
- In `threat-model.md`, a change section that lost its diagram gets one line in its place: `Data flow: [dfd.md](dfd.md#<slug>)`.
- The title and status paragraph of `threat-model.md` keeps its wording. A new short list after it, "Files of this model", names the three other files and what each holds.

Rejected:

- **Condensing or rewording while moving.** A review could then not check the move by lines (Decision 3), and the change would decide content that ADR-0044 left alone.
- **Explicit MyST targets `(name)=`** on every moved heading. No link uses an anchor of the file today, and keeping the heading texts is enough.

### 3. Ids stay, and the move is checked by lines

No REQ, `R-`, DFD (`E…`, `P…`, `DS…`, `F…`, `DF…`, `TB…`) or STRIDE id is renumbered, reused or dropped. `orch ids` needs no change (Context, "Ids").

Each move task checks two things and records the numbers in the change's "Measurements":

- every non-empty line of `docs/security/threat-model.md` at the task's base is still present in one of the four files, with the same count of identical lines, apart from the promoted headings of Decision 2;
- every new line is a title, a "Files of this model" line or a `Data flow:` link line.

The check is a one-off script in the task, not a committed test: after the move nobody has the old file to compare against.

Rejected: **a committed test that compares with a git revision.** It would depend on the repo's history and fail in a shallow clone.

### 4. The guard reads `security-requirements.md` and keeps rows there

This amends ADR-0044 Decision 11. `test_req_index_resolves_in_this_repo` passes `docs/security/security-requirements.md` to `problems`. `problems` takes the requirements text, with the index under `## Requirement index` and REQ rows anywhere in the text.

A new check reads every other `*.md` file directly in `docs/security/`. It fails with `<file>: holds REQ rows or index lines` when a line there matches the REQ row or index line pattern. That stops a later security agent from writing a row back into `threat-model.md`, where the guard would not see it.

Rejected:

- **Concatenating all files for the guard.** Rows could then drift into any file.
- **A guard for `R-` rows.** No test names `R-` ids, and nothing checks the register today.

### 5. `security-architect.md` names the four files

In "Your artefacts in `$SECURITY_DIR/`" the bullets name the files: `dfd.md`, `threat-model.md`, `security-requirements.md`, `risk-register.md`. One sentence says that a repo that keeps them in one file keeps that layout. The rule "Use the existing files and their ID schemes; create a missing one only if needed. Never recreate a file" stays word for word.

The first line, the run rules, the assessment and scope rules and the result JSON stay (ADR-0044 Decision 7, ADR-0032, ADR-0036). `system-security-architect.md`, `tester.md` and `tests/fakes/agent` already use these names and do not change.

Rejected:

- **Requiring the split in every workspace.** A workspace's own model is its security architect's choice, and orch never reads it.
- **Leaving the prompt as it is.** The repo prompt would keep pointing new agents at "a section in the threat model", while `tester.md` names `security-requirements.md`.

### 6. REQ-91 and REQ-254 become ADDED spec requirements with their ids

- `agent-strategies` gets "A codex command cannot resume a session" (REQ-91). It states the behaviour that exists today (Context).
- `test-harness` gets "The fake agent keeps its sessions in the suite's basetemp" (REQ-254). It has two sides: the fake reads the variable, and the suite sets it below its basetemp.

Both rows become index lines:

```text
| REQ-91 | spec | agent-strategies: A codex command cannot resume a session |
| REQ-254 | spec | test-harness: The fake agent keeps its sessions in the suite's basetemp |
```

The guard resolves them through the open change's spec directories now, and through `openspec/specs` after the archive.

The suite side of REQ-254 has no test yet. One unit test checks that `ORCH_TEST_FAKE_SESSIONS` names an existing directory below `tmp_path_factory.getbasetemp()`. It reads only the environment and paths and starts no process.

The marker `(functional; kept until a spec holds it)` of ADR-0044 Decision 8 stays allowed for later rows. After this change no row carries it.

Rejected:

- **MODIFYING "Invalid tool keys stop the configuration from loading"** to add the codex rule. A MODIFIED requirement repeats all its scenarios, and it would mix REQ-75's claude-code flags with REQ-91 under one heading, so the index line could not name a requirement of its own.
- **New REQ ids** for the two requirements. That breaks the `--req-report` ids and the `test_req91_*` and `test_req254_*` names (ADR-0044 Decision 8).
- **Marking the rows `obsolete`.** The behaviour is real and tested.

### 7. Order of the work

1. The two rows become index lines in the single file (task 2.1).
2. Then the requirements move (3.1), then the register (3.2), then the diagrams (3.3). Each task depends on the one before.
3. The prompt and the links come last (4.1, 4.2).

Each move task adds its file to the Architecture toctree of `docs/index.md`, so `sphinx -W` and `test_req306_navigation` pass after every merge.

Rejected:

- **Moves in parallel tickets.** All three cut from the same file and edit its top list, and three-way merges of a 1.4 MB file are slow to review.
- **One ticket for the whole split.** That review would hold 1.4 MB of moved text and the guard change at once.

### Compatibility

- **Contract surface.** Nothing new: no `orch.toml` key, `state.json` field, result-file field, journal field, hook event, kind, label, CLI command or option, module of `beads_orch` or dependency. `tests/fakes/` is unchanged.
- **Prompts.** `src/beads_orch/prompts/security-architect.md` names the four files (Decision 5); its first line is unchanged, so the fake agent still recognises the role. One `changed` fragment, `changelog.d/+threat-model-docs.changed.md`, ships with the prompt task.
- **ADRs.** ADRs stay as written. Their links to `threat-model.md` still resolve, and the file names where the other parts are.
- **Not BREAKING.** This ADR amends ADR-0044: the repo model is kept in four files, and REQ-91 and REQ-254 moved into specs. Every other rule of ADR-0044 (scope, scale, band, index classes, assessment outcomes) stays.

## Invariants

The change touches no invariant:

- no push;
- branch moves only through `merge_into`;
- hooks never stop the loop;
- agent output stays untrusted data;
- the `TEST:` line remains the only executed ticket text.

orch's code does not change apart from one bundled prompt. That prompt only names files, and orch never parses them.

## Consequences and risks

| Risk | Treatment |
|---|---|
| **`threat-model.md` stays large, about 778 KB**; its STRIDE subsections are 402 KB of it. | Accepted for this change. The Workflow follow-up measures it and files a candidate if needed. |
| **A security agent of this repo, working from memory, writes a REQ row into `threat-model.md`.** | The guard fails and names the file (Decision 4). The prompt and `docs/agents/security-architect.md` name the files. |
| **An open branch that edits the old file's requirements or register merges after the split.** git cannot follow a move inside a file, so this gives a conflict. | The change merges as one; the conflict shows up in orch's merge, and the moved block is redone on the new file. Merging this change while no security ticket is open avoids the conflict. |
| **Moved diagrams lose their context.** | Each `dfd.md` group keeps the change section's heading, and `threat-model.md` links to it (Decision 2). |

Positive consequences: an agent that needs a REQ row, an `R-` row or a diagram loads a file of 180–320 KB instead of 1.4 MB; `tester.md`'s pointer to `security-requirements.md` resolves in this repo; the model holds only security rows.

Security (the threat-model assessment is owned by the security architect): no new flow, store, trust-boundary crossing or class of untrusted input, no new `security` REQ and no new `R-` id. The approval rule `security-dir` matches the directory, so the new files need a human approval as before. `gitops.id_scan` already scans the whole `security_dir`, so id allocation covers the new files. This ADR names REQ-91 and REQ-254; it does not implement them.

## Implementation guidance

The tickets are the tasks of `openspec/changes/threat-model-docs/tasks.md`; each names its files and its `TEST:` command.

| Task | Decisions | Files | Proving tests |
|---|---|---|---|
| 1.1 | all | this ADR, `docs/adr/0044-threat-model-scope.md` (status line), `docs/decisions.md` | `tests/unit/test_docs_site.py`, `tests/unit/test_req_index.py` |
| 2.1 | 6 | `docs/security/threat-model.md`, `tests/unit/test_fake_session_store.py` (new) | `test_req_index_resolves_in_this_repo`, `test_req254_suite_sets_the_store_below_basetemp`; REQ-91 scenarios by the existing `test_req91_*` and `test_codex_resume_forms_refused` |
| 3.1 | 1–4, 7 | `docs/security/threat-model.md`, `docs/security/security-requirements.md` (new), `docs/index.md`, `tests/unit/test_req_index.py`, the change's `design.md` | `tests/unit/test_req_index.py` (repo test, the scenario "Row outside the requirements file"), `test_req306_navigation`, `--req-report` ids equal to the baseline |
| 3.2 | 1–3, 7 | `docs/security/threat-model.md`, `docs/security/risk-register.md` (new), `docs/index.md`, the change's `design.md` | `tests/unit/test_docs_site.py`, `tests/unit/test_req_index.py`, line check |
| 3.3 | 1–3, 7 | `docs/security/threat-model.md`, `docs/security/dfd.md` (new), `docs/index.md`, the change's `design.md` | `tests/unit/test_docs_site.py`, `tests/unit/test_req_index.py`, line check |
| 4.1 | 5 | `src/beads_orch/prompts/security-architect.md`, `tests/unit/test_prompts.py`, `changelog.d/+threat-model-docs.changed.md` | one prompt-wording test in `tests/unit/test_prompts.py`; `tests/unit/test_req_prompt_rules.py` unchanged |
| 4.2 | 1, 2 | README, `docs/architecture.md`, `docs/extending.md`, `docs/agents/security-architect.md`, `docs/agents/security-reviewer.md` | `tests/unit/test_docs_site.py` |

- **Guard (task 3.1).** `problems(requirements: str, test_sources: dict[str, str], spec_dirs: set[str]) -> list[str]` keeps its parameter types and return shape (one message per problem, naming the id or file). A new helper reads `sorted(Path("docs/security").glob("*.md"))` minus `security-requirements.md` and returns `f"{name}: holds REQ rows or index lines"` for each file with a line matching the existing row or index-line pattern. The check reads text in process and starts no subprocess.
- **REQ-254 test (task 2.1).** `test_req254_suite_sets_the_store_below_basetemp(tmp_path_factory)` asserts that `Path(os.environ["ORCH_TEST_FAKE_SESSIONS"])` is a directory and that it is relative to `tmp_path_factory.getbasetemp()`.
- **Error paths.** No Python error path changes in `beads_orch`. The guard's failure messages are the only new texts.
- **Security-sensitive.** None of the tasks runs subprocesses, changes git operations, parses agent output, touches the gate or changes plugin loading; task 4.1 changes a bundled prompt and gets the normal prompt review.
- `tests/fakes/` does not change; no `test_req<n>` test is renamed, removed or weakened; no moved text is edited apart from the heading levels and link lines of Decision 2.

## Migration

1. No migration for workspaces. The prompt change only names files, and a one-file layout stays allowed.
2. Rollback: revert the change merge. The single file comes back from git, and the guard and the prompt go back to their earlier text.

For this repo: close the candidates `beads-orch-mynt` and `beads-orch-1nt1` with the change. Merge it while no security ticket that edits the requirements or the register is open (Consequences). The Workflow follow-up measures `threat-model.md` after the split and files a candidate if a further split is needed.
