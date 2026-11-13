# ADR-0062: The pipeline step `follow-up` files the Workflow follow-up after the release

Status: Accepted · Date: 2026-10-29 · Candidate `beads-orch-5szx` · Spec `openspec/changes/workflow-followups` · Builds on ADR-0026 (change pipeline, step kinds), ADR-0012 (spec coverage), ADR-0041 (change ticket), ADR-0044 Decision 5 (functional rules in specs), ADR-0050 (release sub-steps, `nothing_released`, skip keeps tag) · Amended by ADR-0073 (filing at the change merge)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0073](0073-followup-at-release.md) (D2): follow-up filed at change merge as (unreleased); release check only when both listed; [ADR-0103](0103-release-pipeline.md) (D1): example steps put release in the change pipeline, now deprecated; [ADR-0129](0129-event-reactions.md) (D1, D3): follow-up filed by each pass from a request keyed to the change merge commit.

## Context

- **The planner made follow-up tickets inside the change's epic, twice.** `openspec/config.yaml` makes every `tasks.md` end with a "Workflow follow-up" section of plain bullets: candidates to close, `orch.toml` changes for this repo, checks after the release. On 2026-10-28 (docs-site) and 2026-10-29 (path-gates) the planner turned bullets of it into `human-task` tickets inside the change's epic, marked `Spec tasks: none (workflow follow-up of tasks.md)`:
  - `beads-orch-16b7.21`: append the strict docs build to `test_command`;
  - `beads-orch-n32x.17`: add gate rules "after the release that ships path-gates", then measure the next change's merges and amend ADR-0061.
- **Such a ticket deadlocks the pipeline.** A change finishes only when nothing below its epic is open (`spec-planning`, "A change is finished only when nothing below its epic is open"). A ticket that says "after the release" blocks the change merge and the release it waits for. Both times the pipeline stood still until the supervisor did the work by hand: it put the `orch.toml` edit onto the integration branch so that it landed with the change merge, and it split the post-release part into the standalone human task `beads-orch-1ojq`.
- **The human was asked to activate something not yet released.** `beads-orch-n32x.17` asked for a `gate_rules` key that the installed orch did not know.
- **Nothing in orch acts on the Workflow follow-up after a release.** Only the supervisor's handover rule does, by hand ("after each release+restart apply the Workflow follow-ups from `openspec/changes/archive/<change>/tasks.md`"). Post-release checks, measurements, ADR amendments and `orch.toml` changes depend on a person remembering them.
- **No saving is claimed.** The change removes a deadlock; it claims no time saving.

This ADR takes the candidate `beads-orch-5szx`.

Code facts the decisions rely on (`src/beads_orch/pipeline.py`, `hooks.py`, `config.py`, `specs.py`, the prompts; ADR-0026, ADR-0041, ADR-0050; 2026-10-29):

- **Pipeline steps.** `hooks.BUILTIN_STEP_KINDS` lists the built-in kinds. Each kind is a function `StepContext -> Outcome` registered with `hooks.step_kind(name, builtin=True)`. `Outcome("done" | "wait" | "fail", message)`: `fail` holds the run with a hold ticket; `orch pipeline resume` retries.
- **The run entry** `s["pipeline"][db]` has `change` (the spec record key that started the run, `null` for `orch pipeline start`), `name` (the change name, checked by `flow.check_change_name`), `commit` (the base tip when the run started, that is the change merge), `version`, `tag` and `release` (set by `release`) and `nothing_released` (ADR-0050).
- **Step order checks.** `config._check_pipeline_table` refuses `approve-proposal` and `plan` without `propose` before them ("needs a propose step before it").
- **`human:<name>`.** It creates a `human-task` ticket with `bd_create(db, title, text, ["human-task"], 2, None, "task")` and waits until it is closed.
- **The change ticket.** The spec record `s["specs"][<key>]` keeps `change_ticket` (ADR-0041).
- **The archive.** `openspec archive <name> --yes` moves the folder to `openspec/changes/archive/YYYY-MM-DD-<name>/`. The archive ticket merges before the change merge, so the archived `tasks.md` is in the change merge commit.
- **Coverage.** `specs.coverage` reads the `Spec tasks:` line of each accepted, created ticket. `parse_tasks_line` accepts `none (<reason>)` and stores no word of the reason. A line it cannot parse becomes a `bad` entry, which sends the plan back (ADR-0012).
- **Finished change.** An OpenSpec change is archived and its epic closed only when nothing below the epic is open.

Goals: a Workflow follow-up never blocks its own change; after a release the follow-up of the released change reaches a human as one ticket without anyone remembering it; an `orch.toml` change that a change needs before its merge is part of the change.

Non-goals: orch acting on the follow-up's content (closing candidates stays the `close-candidates` step; orch never edits `orch.toml`); a Spec Kit counterpart of the section; changing the "change finished" rule (excluding `human-task` tickets from it was rejected in the candidate); `orch doctor` reporting the `orch.toml` options the installed version supports (`beads-orch-pgi3`); the open post-release task `beads-orch-1ojq` of path-gates, which stays a human task.

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The ADDED requirements have the reserved ids REQ-326 to REQ-329, class `spec` in the Requirement index of `docs/security/threat-model.md`. ADR-0062 was reserved the same way. No new `R-` id: the risk folds into R-21 (STRIDE row CP39).

| ID | Class | Requirement | Capability |
|---|---|---|---|
| REQ-326 | `spec` | The follow-up step creates the Workflow follow-up after the release | `change-pipeline` |
| REQ-327 | `spec` | The follow-up step comes after the release step | `change-pipeline` |
| REQ-328 | `spec` | The Workflow follow-up gets no ticket in a plan | `spec-planning` |
| REQ-329 | `spec` | A needed orch.toml change is a numbered task | `spec-planning` |

## Decision

**Amendment (2026-11-06, `beads-orch-s7a3`):** [ADR-0129](0129-event-reactions.md) files the Workflow follow-up from a request recorded at the change merge, keyed to the merge commit and filed by each pass, not by the step; the `follow-up` step stays the opt-in and is done at once.

### 1. A new built-in step `follow-up`, configured by the operator (REQ-326)

`follow-up` joins `hooks.BUILTIN_STEP_KINDS`. It is a value of the existing key `[repos.<db>.pipeline] steps` and runs only when the repo lists it there. This repo lists it after `restart-self`, so the follow-up names a version that is installed and running:

```toml
[repos.app.pipeline]
steps = ["close-candidates", "release", "command:install", "restart-self", "follow-up", "propose", "plan"]
```

Rejected:

- **A sub-step of `release`.** It would change every workspace with a `release` step without asking. It would also run before `command:install` and `restart-self`, so a follow-up such as "add the new key" would be filed while the old orch still runs. The release sub-steps are a recorded, resumable sequence (ADR-0050); a ticket there adds a sixth sub-step for a concern that is not the release.
- **Always on after `restart-self`.** A pipeline without `restart-self` would never get it, and the step order would stop being what `steps` says.

### 2. Only after a real release (REQ-326, REQ-327)

The step creates a ticket only when the run has a tag (`e["tag"]`, set by `release` or kept by `orch pipeline skip release`, ADR-0050). Otherwise it is `done` without a ticket. The checks run in this order, and the first matching one is the message (and the log line `pipeline <db>: <message>`):

1. `follow-up skipped: nothing released in this run`: no tag, including `nothing_released` and a skipped release without a tag;
2. `follow-up skipped: no change in this run`: `e["name"]` is `null` (a run started by `orch pipeline start`);
3. `follow-up skipped: not an OpenSpec change`: `specs.repo_format(db)` is not OpenSpec.

`config._check_pipeline_table` refuses `follow-up` without a `release` step before it, in the style of the `propose` check: `steps: step 'follow-up' needs a release step before it` (a `ConfigError`, exit 2 at load; a reload keeps the old configuration).

Rejected:

- **A ticket without a version in a run without a release.** A follow-up says "after the release". Without a release it would ask for a step that cannot be done yet, which is the problem this ADR removes.
- **A hold when nothing was released.** A change without fragments (gate debt) is normal (ADR-0050). A hold would stop the pipeline for nothing.

### 3. The section comes from the archived `tasks.md` at the change merge (REQ-326)

The step reads the archived `tasks.md` from git at `e["commit"]`, never from a worktree. Every call is an argument list run in the repo's checkout:

1. `git ls-tree --name-only <commit> -- openspec/changes/archive/` lists the archive folders;
2. it keeps the names that fully match `\d{4}-\d{2}-\d{2}-<name>` (`re.fullmatch`, `<name>` passed through `re.escape`); with several, the last in sorted order;
3. `git show <commit>:openspec/changes/archive/<dir>/tasks.md` reads the file.

`<name>` already passed `check_change_name`; `<commit>` is orch's own state.

`follow_up_section(text: str) -> str | None` is a pure function. It finds the first line equal to `## Workflow follow-up` (case-insensitive, trailing spaces ignored) and returns the lines up to the next line that starts with `# ` or `## `, stripped. A `###` heading inside the section is part of it. It returns `None` without the heading or for an empty section; with two sections, the first wins.

Outcomes:

- No matching archive folder, or no `tasks.md` in it: `done`, `follow-up: no archived tasks.md of <name>`.
- No section: `done`, `follow-up: no Workflow follow-up in tasks.md`.
- A failing `git` call other than the missing path: `fail`, `follow-up: git failed: <Type>` (the exception's type name only). `orch pipeline resume` retries.

Rejected:

- **The unarchived `openspec/changes/<name>/`.** After the change merge it does not exist; reading it would mean guessing.
- **The base tip.** A later archive with the same name could replace it. The change merge commit is fixed.
- **Every heading level.** `config.yaml` asks for one section with a `##` heading; a `###` heading inside the section is part of it.

### 4. One standalone human task, quoted as untrusted text (REQ-326)

The step creates one ticket:

- Title: `Workflow follow-up of <name> (v<version>)`, built only from `e["name"]` (checked by `check_change_name`) and `e["tag"]` (`v` + a version checked by `VERSION_RE`).
- Labels: `["human-task"]` only. No role, so it is never dispatched to an agent. No `change:` label, so it is not part of the change's tree.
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

  Each line of the section goes through `approval.clean` and gets the prefix `> `. The quoted part is cut at 8000 characters and then ends with `CUT_NOTE`. No line of the description can start with `TEST:`, `Spec:`, `Spec tasks:` or `Candidates:`.
- A `related` link, `dep_add(db, <new id>, <change ticket>, "related")`, to the `change_ticket` of the spec record `s["specs"][e["change"]]` when it is a valid id (`_id_or_none`). Without one, no link. A refused link is only logged (`follow-up: link to <id> not added`) and does not fail the step.

The step is `done` with `created <id>` right after `bd_create`; it does not wait for the ticket. A failed `bd_create` is `fail` with `follow-up ticket not created: <Type>`, so `orch pipeline resume` retries.

Rejected:

- **Waiting for the ticket** like `human:`. Checks after a release can take days (measuring the next change). Waiting would block `propose` and every later change.
- **One ticket per bullet.** Bullets are free text and not numbered. Splitting them means guessing, and the human sees them together anyway.
- **A ticket below the change's epic.** That is today's failure.
- **A `change:<name>` label.** `sync_specs` and the change views would count it as part of a finished change.
- **Unquoted text.** A line `TEST: …` or `Spec tasks: …` in the description would be read by `gitops.test_cmd` or `specs.tasks_line` if the ticket ever got a role.

### 5. The plan check names the follow-up (REQ-328)

This amends the coverage check of ADR-0012 and `docs/specs.md`. In `specs.coverage`, a created ticket whose `Spec tasks:` value is `none (<reason>)` becomes a `bad` entry when the reason matches `workflow[ -]follow-?ups?` (`re.IGNORECASE`, searched). The message is `the Workflow follow-up of tasks.md gets no ticket; orch creates it after the release (pipeline step follow-up)`. The reason is only matched, never stored. The finding names the ticket and quotes its line through `quote_line`, as other `bad` entries do, so the plan is sent back.

The planner input (`openspec-input.md`) gets the rule: "The section 'Workflow follow-up' of tasks.md gets no ticket; orch creates it as a human task after the release (pipeline step `follow-up`)." Its first line and its headings stay unchanged.

Rejected:

- **Only the prompt rule.** It failed twice without a check.
- **Matching the title or the whole description.** Too broad: a normal ticket may mention the follow-up. The `Spec tasks:` line is the planner's own statement of what the ticket covers.
- **Excluding `human-task` tickets from the "change finished" check** (from the candidate). The change merge would run before an `orch.toml` change it may need.

### 6. A needed `orch.toml` change is a numbered task (REQ-329)

`proposer.md` (under "What you do") and the `tasks` rules of `openspec/config.yaml` say:

- An `orch.toml` change that the change needs before its merge, and that the installed orch already understands (for example appending a command to `test_command`), is a numbered task of `tasks.md`. Its ticket edits the repo's `orch.toml` on the change's branch, so it lands with the change merge.
- An `orch.toml` change that uses something the change adds (a new key, a new step name) goes into the Workflow follow-up: an older orch would refuse it at load, or ignore it on reload.
- The Workflow follow-up keeps only what comes after the release (checks, measurements, such `orch.toml` changes). Closing candidates is already the `close-candidates` step.

`proposer.md` serves Spec Kit too; the rule names the section as the OpenSpec convention. The first line of `proposer.md` stays unchanged.

Rejected: a separate `orch.toml` section of `tasks.md` that orch applies. orch never edits `orch.toml`, and the reviewed ticket flow already exists.

### Compatibility

- **Contract surface.** One new step name, `follow-up`, a value of the existing key `[repos.<db>.pipeline] steps`. No new `orch.toml` key, `machine.toml` key, `state.json` field, result-file field, journal field, hook event, kind, label, CLI command or option, environment variable, module of `beads_orch` or dependency. `tests/fakes/` is unchanged. One `added` fragment.
- **Amends** ADR-0026 (a new built-in step kind `follow-up`) and the coverage check of ADR-0012 / `docs/specs.md` (a `bad` line for a follow-up ticket).
- **Not BREAKING.** A pipeline without `follow-up` in `steps` runs as before, and a plan without such tickets passes as before. An older orch refuses the unknown step name at load (exit 2), as for any unknown step.

## Invariants

- **No push, tag, merge or branch move.** The step reads git objects and creates one ticket; it runs no command other than the `git ls-tree` and `git show` reads and `bd`.
- **Branches move only through `merge_into`.** Untouched.
- **Hooks never stop the loop.** Untouched. The step runs inside the per-repo `try`/`except` of `tick`.
- **Agent and ticket text is untrusted.** The section text reaches only the ticket description, cleaned, quoted and cut. Nothing from it becomes a command, an argument other than that description, a title, a label, a path or a `TEST:`/`Spec tasks:` line. The title uses only `e["name"]` (checked) and `e["version"]`/`e["tag"]` (checked by `VERSION_RE`).
- **The `Spec tasks:` reason is never stored.** Decision 5 only matches it.

## Consequences and risks

| Risk | Treatment |
|---|---|
| **A crash between `bd_create` and the state save creates a second ticket on resume.** | Same exposure as `human:`. A duplicate is visible and harmless; the human closes one. |
| **The planner writes a different reason and slips past the check.** | The prompt rule is the first line of defence; the reviewer of the plan sees the line. The check matches the wording the planner used both times. |
| **Prompt injection in the section reaches a human.** | The human-task ticket has no role and is never dispatched. The text is quoted, cleaned and cut, and the description says it is change text. STRIDE row CP39 folds into **R-21**; no new `R-` id. |
| **A repo lists `follow-up` and uses an older orch.** | The older orch refuses the unknown step at load (exit 2), as for any unknown step. This repo adds the step only after the release that ships it (Workflow follow-up). |
| **The section is long.** | Cut at 8000 characters with `CUT_NOTE`. |

Security (the threat-model assessment is a separate ticket of the security architect, role `security-arch`): STRIDE row CP39 in the change-pipeline table — the follow-up section (change text, written by agents) flows into a human-task ticket (**T**, **I**); mitigations: quoted with `> `, cleaned by `approval.clean`, cut at 8000 characters; the ticket has no role and is never dispatched; the title uses only the checked change name and version. It folds into R-21. This ADR's ticket adds only the four Requirement index lines REQ-326..REQ-329.

## Implementation guidance

The tickets are the tasks of `openspec/changes/workflow-followups/tasks.md`; each names its files and its `TEST:` command.

| Task | Decisions | Files | Proving tests |
|---|---|---|---|
| 1.1 | all | this ADR, `docs/adr/0026-change-pipeline.md` (status line), `docs/decisions.md`, `docs/security/threat-model.md` | `tests/unit/test_req_index.py` and the doc checks |
| 2.1 | 1, 2 | `src/beads_orch/hooks.py`, `src/beads_orch/config.py`, `tests/unit/test_config_pipeline.py`, `tests/unit/test_step_kinds.py` | `test_req327_follow_up_needs_release`, the built-in-name case of `test_step_kinds.py`, `tests/unit/test_pipeline_ast.py` |
| 3.1 | 3, 4 | `src/beads_orch/pipeline.py`, `tests/unit/test_pipeline_follow_up.py` (new) | `test_req326_section`, `test_req326_text` |
| 3.2 | 2, 3, 4 | `src/beads_orch/pipeline.py`, `tests/integration/test_pipeline_follow_up.py` (new) | `test_req326_follow_up_after_release`, `test_req326_skips`, `test_req326_archive_at_change_merge`, `test_req326_create_fails`, `test_req326_no_change_ticket` |
| 4.1 | 5 | `src/beads_orch/specs.py`, `src/beads_orch/prompts/openspec-input.md`, `tests/unit/test_specs.py`, `tests/unit/test_prompts.py` | `test_req328_follow_up_ticket_is_bad`, the "Other reason" case, `test_req328_planner_rule` |
| 4.2 | 6 | `src/beads_orch/prompts/proposer.md`, `openspec/config.yaml`, `tests/unit/test_proposer_prompt.py` | `test_req329_proposer_rule` |
| 5.1 | all | `docs/extending.md`, `docs/specs.md`, both `orch.toml` templates, `changelog.d/+workflow-followups.added.md` | existing template and doc tests, `tests/integration/test_extending.py` |
| 6.1 | all | fixes only | full gate, `openspec validate workflow-followups --strict` |

```python
# hooks.py
BUILTIN_STEP_KINDS: frozenset[str]  # gains "follow-up"

# config.py
def _check_pipeline_table(...) -> None: ...  # raises ConfigError
    # "steps: step 'follow-up' needs a release step before it"

# pipeline.py
def follow_up_section(text: str) -> str | None: ...
def follow_up_text(name: str, tag: str, run: str, path: str,
                   commit: str, section: str) -> str: ...
@hooks.step_kind("follow-up", builtin=True)
def _follow_up(ctx: StepContext) -> Outcome: ...

# specs.py (inside coverage)
_FOLLOW_UP_RE = re.compile(r"workflow[ -]follow-?ups?", re.IGNORECASE)
```

- `_follow_up` order: the three skip checks of Decision 2; the archive lookup and read of Decision 3; `bd_create(db, f"Workflow follow-up of {name} ({tag})", text, ["human-task"], 2, None, "task")`; the `related` link of Decision 4; `Outcome("done", f"created {id}")`.
- Error paths: an order error is a `ConfigError` at load (exit 2) or a logged reload failure keeping the old configuration; a missing archive folder or `tasks.md`, or no section, is `done` with its message; another `git` failure is `fail` with `follow-up: git failed: <Type>`; a `bd_create` failure is `fail` with `follow-up ticket not created: <Type>`; a refused `dep_add` is only logged. A `fail` holds the run with a hold ticket; `orch pipeline resume` retries.
- `tests/unit/test_pipeline_ast.py` keeps passing: the new `bd_create` call uses only the label set `["human-task"]`.
- Mark tasks 3.2 (runs `git` subprocesses, writes untrusted text into a ticket) and 4.1 (reads agent-created ticket text in the plan check) `security-sensitive`.
- No new e2e test; `tests/fakes/` does not change; no existing test changes its expectations.

## Migration

None. Without `follow-up` in `steps`, the pipeline runs as before. Plans without a follow-up ticket pass as before.

For this repo (`tasks.md` "Workflow follow-up"):

- The `close-candidates` step closes the candidate `beads-orch-5szx`.
- After the release that ships `follow-up`, and after `orch run` restarted on it, the human adds `"follow-up"` after `"restart-self"` to `[repos.beads-orch.pipeline] steps` in this repo's `orch.toml` (a reviewed ticket). An older orch refuses the unknown step name, so this cannot be a numbered task of this change.
- The supervisor's handover rule "after each release+restart apply the Workflow follow-ups" is removed once the next release created its follow-up ticket.
- At the next release with a Workflow follow-up, check that exactly one ticket `Workflow follow-up of <change> (v<version>)` exists, outside the change's epic, related to the change ticket, and that the pipeline went on to `propose` without waiting.
