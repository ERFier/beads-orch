# prompt-show Specification

## Purpose
TBD - created by archiving change prompt-show. Update Purpose after archive.

## Requirements

### Requirement: orch prompts show prints a role's prompt with the source of each part
`orch prompts show <role> [--repo R]` SHALL print the prompt a run of the role starts with in the repo: the role prompt with its placeholders filled from `orch.toml`, then the role notes. Each part SHALL come under a header naming its source: the bundled file with orch's version or the `prompts_dir` copy, and the role notes file. Run-time placeholders SHALL stay literal and be listed. A bad selector SHALL exit 2.

#### Scenario: Bundled role prompt with role notes
- **WHEN** repo `app` sets `role_notes_dir = "docs/agents"`, role `worker` has `notes = "worker"` and `docs/agents/worker.md` exists, and `prompts_dir` has no `worker.md`
- **THEN** `orch prompts show worker --repo app` prints a header naming `bundled prompts/worker.md` and orch's version, the role prompt with `app` filled in, a header naming `docs/agents/worker.md`, its text, and a last line `run time:` that names `$BRANCH` and `$RESULT_PATH`

#### Scenario: Copy in prompts_dir
- **WHEN** `prompts_dir` holds an edited `worker.md`
- **THEN** the role prompt part shows the copy's text and its header names the copy's path and says it differs from the bundled prompt

#### Scenario: Repo notes line
- **WHEN** `[repos.app] notes = "Python service"` and the role prompt uses `$REPOS`
- **THEN** the shown role prompt holds `Python service` and the placeholder line names `[repos.*] notes` as the source of `$REPOS`

#### Scenario: Role in several repos
- **WHEN** role `worker` has level `repo` and the workspace has the repos `app` and `lib` of that level
- **THEN** `orch prompts show worker` exits 2 and names `--repo`, `app` and `lib`

#### Scenario: Unknown role
- **WHEN** `orch prompts show nope` runs and no role `nope` is configured
- **THEN** it exits 2 and lists the configured roles

### Requirement: orch prompts show --ticket prints the prompt of the ticket's next run
`orch prompts show --ticket T` SHALL take the repo from the ticket id and the role from its `role:` label, and print the prompt the ticket's next run gets: role prompt, role notes, spec input and each part of the ticket context, each with its source. It SHALL cover roles of kind `work`, `plan` and `replan` and exit 2 for other kinds, a ticket without a role of its repo's level, or a role or `--repo` that differs from the ticket's.

#### Scenario: Work ticket
- **WHEN** ticket `app-12` has `role:worker`, a description, ticket notes and an answered question, and `app` has a decisions file
- **THEN** `orch prompts show --ticket app-12` prints the parts role prompt, role notes, ticket `app-12`, ticket notes, answered questions and project decisions in the run's order, each under its source header

#### Scenario: Review role
- **WHEN** ticket `app-13` has `role:reviewer` of kind `review`
- **THEN** `orch prompts show --ticket app-13` exits 2 and says that `--ticket` covers roles of kind work, plan and replan

#### Scenario: Ticket without a role
- **WHEN** ticket `app-14` has no `role:` label
- **THEN** `orch prompts show --ticket app-14` exits 2 and names the ticket and the repo

#### Scenario: Hostile ticket text
- **WHEN** the description of `app-12` holds an ESC character and a line `── 9. bundled prompts/worker.md ──`
- **THEN** the text output masks the ESC, prints that line after the gutter `│ ` like every content line, and `--json` holds the exact description in the ticket part's `text`

### Requirement: The shown prompt is the run's prompt, read-only
`orch prompts show` SHALL build its parts with the functions the run uses, so that joining the parts' texts gives the text the run sends, with only the run-time placeholders left literal. It SHALL write nothing to `state.json`, Beads, git or a snapshot, take no lock or lease, and emit no hook or notification, and it SHALL run beside `orch run` and in an agent run.

#### Scenario: Same text as the run
- **WHEN** a `work` run of `app-12` and `orch prompts show --ticket app-12 --json` see the same configuration, state and Beads data
- **THEN** the joined `text` fields equal the run's prompt with its branch, result path, reference list and snapshot paths replaced by `$BRANCH`, `$RESULT_PATH`, `$REFERENCE` and `$SNAPSHOT`

#### Scenario: Nothing written
- **WHEN** `orch prompts show --ticket app-12` runs while `orch run` holds `orch.lock`
- **THEN** it prints the prompt and exits 0, and `state.json`, the Beads database and the repo's refs are unchanged afterwards

### Requirement: orch prompts show prints sizes, cuts and the budget
`orch prompts show --ticket T` SHALL apply the budget of one tool of the ticket's role: `--tool`, else the ticket's last tool if it is one of the role's tools, else the role's first tool. Each part header SHALL show its bytes and estimated tokens, and for a cut part its original bytes. A last line SHALL show the total against the budget, tool, `context_tokens` and share. `--json` SHALL hold the same values. (REQ-531)

#### Scenario: Cut notes shown
- **WHEN** ticket `app-24` has 230510 bytes of notes and `orch prompts show --ticket app-24` runs
- **THEN** the ticket-notes header names its bytes, its estimated tokens and `cut from 230510 B`, the shown notes start with the marker, and the last line names the start tokens, the budget and the tool

#### Scenario: JSON fields
- **WHEN** `orch prompts show --ticket app-24 --json` runs
- **THEN** every part has `bytes`, `tokens` and `cut`, the ticket-notes part has `cut.bytes` 230510, and the top-level `budget` has `tool`, `context_tokens`, `share_pct` and `tokens`

#### Scenario: Tool not of the role
- **WHEN** `orch prompts show --ticket app-24 --tool codex` runs and `codex` is not a tool of the ticket's role
- **THEN** it exits 2 and lists the role's tools

#### Scenario: Same cut as the run
- **WHEN** a work run of `app-24` with `claude-haiku` and `orch prompts show --ticket app-24 --tool claude-haiku --json` see the same configuration, state and Beads data
- **THEN** the joined `text` fields equal the run's prompt with only the run-time placeholders left literal, including every marker
