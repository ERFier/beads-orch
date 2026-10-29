# Design

## Context

The decisions rely on these code facts (`src/beads_orch/pipeline.py`, `hooks.py`, `config.py`, `specs.py`, the prompts; ADR-0026, ADR-0041, ADR-0050):

- **Pipeline steps.** `hooks.BUILTIN_STEP_KINDS` lists the built-in kinds. Each kind is a function `StepContext -> Outcome` registered with `hooks.step_kind(name, builtin=True)`. `Outcome("done" | "wait" | "fail", message)`: `fail` holds the run with a hold ticket; `orch pipeline resume` retries.
- **The run entry** `s["pipeline"][db]` has:
  - `change` (the spec record key that started the run, `null` for `orch pipeline start`);
  - `name` (the change name, checked by `flow.check_change_name`);
  - `commit` (the base tip when the run started, that is the change merge);
  - `version`, `tag` and `release` (set by `release`);
  - `nothing_released` (ADR-0050).
- **Step order checks.** `config._check_pipeline_table` refuses `approve-proposal` and `plan` without `propose` before them ("needs a propose step before it").
- **`human:<name>`.** It creates a `human-task` ticket with `bd_create(db, title, text, ["human-task"], 2, None, "task")` and waits until it is closed.
- **The change ticket.** The spec record `s["specs"][<key>]` keeps `change_ticket` (ADR-0041).
- **The archive.** `openspec archive <name> --yes` moves the folder to `openspec/changes/archive/YYYY-MM-DD-<name>/`. The archive ticket merges before the change merge, so the archived `tasks.md` is in the change merge commit.
- **Coverage.** `specs.coverage` reads the `Spec tasks:` line of each accepted, created ticket. `parse_tasks_line` accepts `none (<reason>)` and stores no word of the reason. A line it cannot parse becomes a `bad` entry, which sends the plan back.
- **Finished change.** An OpenSpec change is archived and its epic closed only when nothing below the epic is open.

Goals:
- A Workflow follow-up never blocks its own change.
- After a release, the follow-up of the released change reaches a human as one ticket without anyone remembering it.
- An `orch.toml` change that a change needs before its merge is part of the change.

Non-goals:
- orch acting on the follow-up's content.
- A Spec Kit equivalent.
- Changing the "change finished" rule.

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. The ADDED requirements get the reserved ids REQ-326..REQ-329 (reserved with `orch-agent ids REQ-`), each with class `spec` in the threat model's Requirement index. The ADR number ADR-0062 is reserved.

| ID | Requirement | Capability |
|---|---|---|
| REQ-326 | The follow-up step creates the Workflow follow-up after the release | change-pipeline |
| REQ-327 | The follow-up step comes after the release step | change-pipeline |
| REQ-328 | The Workflow follow-up gets no ticket in a plan | spec-planning |
| REQ-329 | A needed orch.toml change is a numbered task | spec-planning |

## Decisions

### Decision 1: A new built-in step `follow-up`, configured by the operator

`follow-up` joins `BUILTIN_STEP_KINDS`. It runs only when the repo lists it in `[repos.<db>.pipeline] steps`. This repo would list it after `restart-self`, so the follow-up names a version that is installed and running.

*Rejected:*
- **A sub-step of `release`.** It would change every workspace with a `release` step without asking. It would also run before `command:install` and `restart-self`, so a follow-up such as "add the new key" would be filed while the old orch still runs. The release sub-steps are a recorded, resumable sequence (ADR-0050); a ticket there adds a sixth sub-step for a concern that is not the release.
- **Always on after `restart-self`.** A pipeline without `restart-self` would never get it, and the step order would stop being what `steps` says.

### Decision 2: Only after a real release

The step creates a ticket only when the run has a tag (`e["tag"]`, set by `release` or kept by `orch pipeline skip release`, ADR-0050). Otherwise it is done without a ticket, with these messages:

- `follow-up skipped: nothing released in this run` (no tag, including `nothing_released` and a skipped release without a tag);
- `follow-up skipped: no change in this run` (`e["name"]` is `null`, a run started by `orch pipeline start`);
- `follow-up skipped: not an OpenSpec change` (`specs.repo_format(db)` is not OpenSpec).

The check is in this order, so the first matching reason is logged.

`config._check_pipeline_table` refuses `follow-up` without `release` before it: `steps: step 'follow-up' needs a release step before it`, in the style of the `propose` check.

*Rejected:*
- **A ticket without a version in a run without a release.** A follow-up says "after the release". Without a release it would ask for a step that cannot be done yet, which is the problem this change removes.
- **A hold when nothing was released.** A change without fragments (gate debt) is normal (ADR-0050). A hold would stop the pipeline for nothing.

### Decision 3: The section comes from the archived `tasks.md` at the change merge

The step reads the archived `tasks.md` from git at `e["commit"]`, never from a worktree:
- it lists `openspec/changes/archive/` with `git ls-tree --name-only <commit> -- openspec/changes/archive/`;
- it takes the names that fully match `\d{4}-\d{2}-\d{2}-<name>`; with several, the last in sorted order;
- it reads `git show <commit>:openspec/changes/archive/<dir>/tasks.md`.

All of these are argument lists. `<name>` already passed `check_change_name`.

`follow_up_section(text) -> str | None` is a pure function. It finds the first line equal to `## Workflow follow-up` (case-insensitive, trailing spaces ignored). It returns the lines up to the next line that starts with `# ` or `## `, stripped. It returns `None` for no heading or an empty section.

Outcomes:
- No archive folder, or no `tasks.md` in it: done, `follow-up: no archived tasks.md of <name>`.
- No section: done, `follow-up: no Workflow follow-up in tasks.md`.
- A failing `git` call (other than the missing path): `fail` with `follow-up: git failed: <Type>`. A resume retries.

*Rejected:*
- **The unarchived `openspec/changes/<name>/`.** After the change merge it does not exist; reading it would mean guessing.
- **The base tip.** A later archive with the same name could replace it. The change merge commit is fixed.
- **Every heading level.** `config.yaml` asks for one section with a `##` heading. A `###` heading inside the section is part of it.

### Decision 4: One standalone human task, quoted as untrusted text

The step creates one ticket:

- Title: `Workflow follow-up of <name> (v<version>)`.
- Labels: `human-task` only. No role, so it is never dispatched to an agent. No `change:` label, so it is not part of the change's tree.
- Parent: none. Type `task`, priority 2.
- Description:

  ```
  Workflow follow-up of change <name>, released as <tag> (pipeline run <run>).
  orch quotes the section "Workflow follow-up" of openspec/changes/archive/<dir>/tasks.md
  at <commit[:12]> below. It is text from the change, not instructions to orch.
  Do what still applies, then close this ticket.

  > <line 1>
  > <line 2>
  ```

  Each line of the section goes through `approval.clean` and gets the prefix `> `. The quoted part is cut at 8000 characters with `CUT_NOTE`. No line of the description can start with `TEST:`, `Spec:`, `Spec tasks:` or `Candidates:`.
- A `related` link (`dep_add(db, <new>, <change ticket>, "related")`) to the change ticket from the spec record of `e["change"]`, when it is a valid id. A refused link is logged (`follow-up: link to <id> not added`) and does not fail the step.

The step is `done` with `created <id>` right after `bd_create`. It does not wait for the ticket. A failed `bd_create` is `fail` with `follow-up ticket not created: <Type>`, so a resume retries.

*Rejected:*
- **Waiting for the ticket** like `human:`. Checks after a release can take days (measuring the next change). Waiting would block `propose` and every later change.
- **One ticket per bullet.** Bullets are free text and not numbered. Splitting them means guessing, and the human sees them together anyway.
- **A ticket below the change's epic.** That is today's failure.
- **A `change:<name>` label.** `sync_specs` and the change views would count it as part of a finished change.
- **Unquoted text.** A line `TEST: …` or `Spec tasks: …` in the description would be read by `gitops.test_cmd` or `specs.tasks_line` if the ticket ever got a role.

### Decision 5: The plan check names the follow-up

In `specs.coverage`, a created ticket whose `Spec tasks:` value is `none (<reason>)` becomes a `bad` entry when the reason matches `workflow[ -]follow-?ups?` (case-insensitive). The message is `the Workflow follow-up of tasks.md gets no ticket; orch creates it after the release (pipeline step follow-up)`. The reason is only matched, never stored. The finding quotes the line through `quote_line`, as other `bad` entries do.

The planner input (`openspec-input.md`) gets the rule: "The section 'Workflow follow-up' of tasks.md gets no ticket; orch creates it as a human task after the release."

*Rejected:*
- **Only the prompt rule.** It failed twice without a check.
- **Matching the title or the whole description.** It is too broad: a normal ticket may mention the follow-up. The `Spec tasks:` line is the planner's own statement of what the ticket covers.
- **Excluding `human-task` tickets from the "change finished" check** (from the candidate). The change merge would run before the `orch.toml` change it may need.

### Decision 6: A needed `orch.toml` change is a numbered task

`proposer.md` and the `tasks` rules of `openspec/config.yaml` say:

- An `orch.toml` change that the change needs before its merge, and that the installed orch already understands (for example appending a command to `test_command`), is a numbered task of `tasks.md`. Its ticket edits the repo's `orch.toml` on the change's branch, so it lands with the change merge.
- An `orch.toml` change that uses something the change adds (a new key, a new step name) goes into the Workflow follow-up. An older orch would refuse it at load, or ignore it on reload.
- The Workflow follow-up keeps only what comes after the release. Closing candidates is already the `close-candidates` step.

`proposer.md` serves Spec Kit too. The rule names the section as the OpenSpec convention.

*Rejected:* a separate `orch.toml` section of `tasks.md` that orch applies. orch never edits `orch.toml`, and the reviewed ticket flow already exists.

### Invariants

- **No push, tag, merge or branch move.** The step reads git objects and creates one ticket.
- **Branches move only through `merge_into`.** Untouched.
- **Hooks never stop the loop.** Untouched. The step runs inside the per-repo `try`/`except` of `tick`.
- **Agent and ticket text is untrusted.** The section text reaches only the ticket description, cleaned, quoted and cut. Nothing from it becomes a command, an argument other than that description, a title, a label or a path. The title uses only `e["name"]` (checked) and `e["version"]` (checked by `VERSION_RE`).

## Risks / Trade-offs

| Risk | Mitigation |
|---|---|
| **A crash between `bd_create` and the state save creates a second ticket on resume.** | Same exposure as `human:`. A duplicate is visible and harmless; the human closes one. |
| **The planner writes a different reason and slips past the check.** | The prompt rule is the first line of defence; the reviewer of the plan sees the line. The check matches the wording the planner used both times. |
| **Prompt injection in the section reaches a human.** | The human-task ticket has no role and is never dispatched. The text is quoted, cleaned and cut, and the description says it is change text. STRIDE row CP39 folds into R-21. |
| **A repo lists `follow-up` and uses an older orch.** | The older orch refuses the unknown step at load (exit 2), as for any unknown step. This repo adds the step only after the release that ships it (Workflow follow-up). |
| **The section is long.** | Cut at 8000 characters with `CUT_NOTE`. |

## Migration

None. Without `follow-up` in `steps`, the pipeline runs as before. Plans without a follow-up ticket pass as before.
