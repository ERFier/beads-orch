# Proposal

## Why

- **Nothing shows the prompt an agent really gets.** On 2026-10-27 the user asked for a way to review it (candidate `beads-orch-xhzd`). Today a run's prompt is put together in four places at run time:
  - the role prompt (`agents.render`): the bundled file in `src/beads_orch/prompts/`, or its copy in `[workspace] prompts_dir` (`Config.prompt_text`), with placeholders filled from `orch.toml` (`$REPOS` carries each repo's `notes` line, `$ROLES` the role catalog);
  - the project role notes (`agents.role_notes`): `<repo>/<role_notes_dir>/<notes>.md`;
  - for a plan role, the spec input (`specs.prompt_section`);
  - the ticket context (`agents.ticket_context`): ticket text, ticket notes, answered questions, findings, earlier attempts, open tickets of the change (replan), project decisions and project memory.
- **`orch prompts` only lists and copies.** It prints the bundled file names, and `--copy` writes them into `prompts_dir`. Reviewing a prompt means reading orch's source to learn which parts exist, and reading orch's package, the workspace and Beads to fill them in.
- **A copy in `prompts_dir` silently falls behind.** `Config.prompt_text` takes a copy whenever one exists. A copy made before an orch release keeps the old text and never gets the bundled improvements of later releases, for example the prompt rules of ADR-0032 and ADR-0062. Nothing reports it.
- **No saving is claimed.** The change adds a read-only view and a doctor warning; it claims no time or process saving.

This change takes the candidate `beads-orch-xhzd`.

Candidates: beads-orch-xhzd

## What Changes

- **`orch prompts show`.** A new action of the existing `orch prompts` command:
  - `orch prompts show <role> [--repo R] [--json]` prints the prompt of a role in a repo as a run of that role starts it, before any ticket context: the role prompt with its placeholders filled from `orch.toml`, then the project role notes.
  - `orch prompts show --ticket T [--json]` takes the repo from the ticket id and the role from its `role:` label. It prints the prompt the ticket's next run of that role gets: role prompt, role notes, spec input and each part of the ticket context. It covers roles of kind `work`, `plan` and `replan`; other kinds build their prompt from a run's diff or gate result and are refused with `--ticket`.
  - Each part is printed under a header line that names its source: the bundled file (with orch's version), the `prompts_dir` copy (and whether it differs from the bundled text), the role notes file, the spec reference, the ticket, the decisions file, the project memory. Placeholders that only a run knows (branch, result path, snapshot and reference copies) stay as `$NAME`; the output lists them.
  - Ticket text and every other part are shown as untrusted text: control characters masked, every content line behind a gutter `│ `, so no content line can look like a header. `--json` prints the exact text of each part through `json.dumps`.
  - Read-only: no write to `state.json`, Beads, git or the snapshot, no lock, no lease, no hook. It may run beside `orch run` and in an agent's shell, like `orch queue`.
  - One assembly: the run and `show` build the prompt from the same part functions, so the joined parts are the text the run sends.
- **`orch doctor` warns about stale prompt copies.** A new host check `prompts-dir` warns for each file in `prompts_dir` whose name is a bundled prompt and whose text differs from the bundled prompt of the installed orch. It names the file and the version and says the copy gets no bundled changes.
- **Docs:** ADR-0063 and its line in `docs/decisions.md`; "Custom prompts" in `docs/extending.md`; the doctor check list; a threat-model assessment; one `added` fragment.

New: the CLI action `orch prompts show` with the options `--repo`, `--ticket` and `--json`, and the doctor check `prompts-dir`. No new `orch.toml` key, `state.json` field, result-file field, journal field, hook event, label, module of `beads_orch` or dependency. Not BREAKING: `orch prompts` and `orch prompts --copy` behave as before, and the run's prompt text does not change.

Out of scope:
- `--path P` from the candidate. No part of a prompt depends on a path today, so the option would change nothing. It arrives with path scopes in layered-config (`beads-orch-h2y9`) and prompt-purposes (`beads-orch-yvya`).
- `orch config show` (layered-config). This change sets the selector and output conventions (`--repo`, `--ticket`, `--json`, one header per source) that `config show` can reuse.
- Prompt purposes and their scopes (prompt-purposes). The part list is the place where they will show.
- `--ticket` for roles of kind `review`, `answer`, `rank`, `summary` and `delegate`.
- Shell completion of role names for `prompts show`.

## Capabilities

### New Capabilities

- `prompt-show`: `orch prompts show` prints the assembled prompt of a role (REQ-330) or of a ticket's next run (REQ-331), each part with its source, read-only and from the same assembly as the run (REQ-332).

### Modified Capabilities

- `workspace-doctor`: the `prompts-dir` check warns about a `prompts_dir` copy that differs from the bundled prompt (REQ-333).

## Impact

- **Code:**
  - `agents.py`: `render_parts` and `ticket_context_parts` return the parts as `(source, text)` records; `render` and `ticket_context` join them, so their text stays the same. `render_parts` keeps the run-time placeholders literal when asked.
  - `kinds.py`: `work_prompt_parts` and `meta_prompt_parts` assemble the prompt of the `work` and `plan`/`replan` kinds; `_process_work` and `_process_meta` join their parts.
  - `cli.py`: `cmd_prompts` gets the `show` action, its argument parser and help texts.
  - `doctor.py`: the host check `prompts-dir`.
- **Tests:** offline. `tests/unit` for the parts, the equality with the run's text, the output form and the doctor check; `tests/integration` for `orch prompts show --ticket` against the fake `bd`. No new e2e test. `tests/fakes/` unchanged. No existing test changes its expectations.
- **Docs:** ADR-0063, `docs/decisions.md`, `docs/extending.md`, `docs/security/threat-model.md`, `changelog.d/+prompt-show.added.md`.
- **Invariants:** no push, tag, merge or branch move; hooks untouched; agent and ticket text never becomes a command, an argument or a path. The run's prompt is unchanged.
