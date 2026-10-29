# Design

## Context

The decisions rely on these code facts (`src/beads_orch/agents.py`, `kinds.py`, `config.py`, `cli.py`, `doctor.py`, `loop.py`, `beads.py`; ADR-0023, ADR-0032, ADR-0057):

- **Role prompt.** `agents.render(rc, db, refs, snap, **kw)` reads `Config.prompt_text(rc["prompt"])`: the file in `[workspace] prompts_dir` when it exists, else the bundled `beads_orch/prompts/<name>`. It fills the placeholders with `string.Template.safe_substitute`: `$REPOS` from `repos_overview(snap)` (each repo's level, base, snapshot path, gate setup, gate and its `notes` line), `$ROLES` from `role_catalog(db)`, `$REFERENCE` from the leased reference copies, `$SNAPSHOT`/`$SYSTEM_DIR` from the snapshot lease, the `$ADR_DIR`-style keys from `[repos.<db>]`, and the run's own values passed as `kw` (`TICKET`, `BRANCH`, `BASE`, `RESULT_PATH`). It appends `role_notes(db, rc)`: `"\n\n## Project-specific rules for this role (<db>)\n\n"` and the file `<repo>/<role_notes_dir>/<notes>.md`.
- **Ticket context.** `agents.ticket_context(db, i, st, change_tickets=...)` joins with `"\n\n"`: the ticket (`# Ticket <id>: <title>` and description), `## Ticket notes`, `## Answered questions`, `## Findings you must address`, `## Earlier failed attempts`, `## Open tickets of this change` (replan only), `## Project decisions`, `## Project memory`.
- **Assembly per kind.** `kinds.py` assembles the prompt in each kind:
  - `work` (`_process_work`): `render(...) + "\n\n" + ticket_context(db, i, st) + _earlier_attempt(db, tid)`;
  - `plan`/`replan` (`_process_meta`): `render(...)`, then `"\n" + specs.prompt_section(ref, s, db, snap)` when the ticket has a `Spec:` line, then `"\n\n" + ticket_context(...)`, then, in a replan whose branch was kept, `## Earlier attempt of this ticket`;
  - `review`, `answer`, `rank`, `summary` build theirs from a run's diff, gate result, question or ranking input.
- **Role of a ticket.** The loop takes it from the `role:` label (`beads.role_of`) and runs it only when that role's `level` is the repo's level. `beads.find_db(tid, state)` maps an id to its repo. `loop.AGENTLESS_KINDS` are kinds without an agent.
- **Read-only precedent.** `orch queue` (ADR-0057) is a separate read-only process: no `save_state`, no `orch.lock`, no Beads write, no hook; it is not refused in agent runs.
- **Doctor.** `doctor.register(Check(name, scope, fn, ...))`; scope `host` runs once; `Result("ok" | "warn" | "fail", message, hint)`; a `warn` does not change the exit code. `doctor._read_regular(p, limit)` reads a regular file without blocking.
- **Terminal safety.** `approval.clean` keeps newlines, turns tabs into spaces, drops CR and masks every other non-printable character with `?`.

Goals:
- Show the prompt an agent gets, part by part, with the source of each part.
- Show exactly the run's text, never a second reconstruction that can drift.
- Tell the operator when a `prompts_dir` copy no longer matches the bundled prompt.

Non-goals:
- Showing the prompt of a past run (the prompt is not stored; the journal keeps no prompt text).
- Path scopes, prompt purposes, `orch config show`.
- `--ticket` for `review`, `answer`, `rank`, `summary` and agentless kinds.

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. The ADDED requirements get the reserved ids REQ-330..REQ-333 (reserved with `orch-agent ids REQ-`), each with class `spec` in the threat model's Requirement index. The ADR number ADR-0063 is reserved.

| ID | Requirement | Capability |
|---|---|---|
| REQ-330 | orch prompts show prints a role's prompt with the source of each part | prompt-show |
| REQ-331 | orch prompts show --ticket prints the prompt of the ticket's next run | prompt-show |
| REQ-332 | The shown prompt is the run's prompt, read-only | prompt-show |
| REQ-333 | Doctor warns about a prompts_dir copy that differs from the bundled prompt | workspace-doctor |

## Decisions

### Decision 1: An action `show` of the existing `orch prompts` command

`orch prompts show <role> [--repo R] [--ticket T] [--json]`. `orch prompts` gets an optional sub-action (an argparse sub-parser with `required=False`); without it, `orch prompts` and `orch prompts --copy` behave as before. Every new option and argument has a help text (`cli-help`).

*Rejected:*
- **A new top-level command** (`orch prompt`). Two commands for one subject; `orch prompts` already owns the prompt files.
- **An option `orch prompts --show ROLE`.** It mixes a read with the write of `--copy` in one parser and gives `--ticket` and `--repo` no clear owner.

### Decision 2: Parts with a source, from the same functions the run uses

The prompt is a list of parts `Part(source: str, text: str)`; the prompt is `"".join(p.text for p in parts)`. The separators the kinds use today (`"\n\n"`, `"\n"`) belong to the text of the following part, so joining is plain concatenation.

- `agents.render_parts(rc, db, refs=(), snap=None, run_time=frozenset(), **kw) -> list[Part]`: the role prompt part and, when present, the role notes part. `render` returns `"".join(...)` of it, so its text does not change.
- `agents.ticket_context_parts(db, i, st, *, change_tickets=False) -> list[Part]`: one part per section of today's `ticket_context`, in the same order. `ticket_context` joins them (the first part without a leading `"\n\n"`).
- `kinds.work_prompt_parts(...)` and `kinds.meta_prompt_parts(...)`: the assembly of the `work` and `plan`/`replan` kinds from Context. `_process_work` and `_process_meta` join their parts and send that text; `show` prints the same parts.

Sources (text form; `--json` gives them as `source` plus a `kind`):

| Part | Source |
|---|---|
| role prompt | `bundled prompts/<name> (orch <version>)`, or `prompts_dir <path> (copy; same as bundled)` / `(copy; differs from the bundled prompt of orch <version>)`, or `prompts_dir <path> (no bundled prompt of this name)` |
| role notes | `role notes <repo path>/<role_notes_dir>/<notes>.md` |
| spec input | `spec input <spec ref> (filled at run time from the snapshot)` |
| ticket | `ticket <id> (Beads, untrusted)`; likewise `ticket notes`, `answered questions (state.json)`, `findings (state.json)`, `earlier failed attempts (state.json)`, `open tickets of change:<v> (Beads, untrusted)` |
| decisions | `project decisions <decisions_file>` |
| memory | `project memory (bd memories, untrusted)` |
| earlier attempt | `earlier attempt refs (git)` |

The role prompt part also lists the placeholders its text uses and where each value comes from: `orch.toml [repos.<db>] <key>` (for `$REPOS`: `[repos.*] notes` and the other repo keys), `orch.toml [roles]` (`$ROLES`), `ticket` (`$TICKET`, `$EPIC`, `$CHANGELOG`), `orch` (`$ORCH`, `$RESULT_FILE`) or `run time`.

*Rejected:*
- **A second reconstruction inside `cli.py`.** It would drift from the kinds' assembly the first time a kind adds a section, and the view would show a prompt no agent gets.
- **Parsing the joined prompt at its `##` headings.** Ticket text can hold the same headings, so the split would follow untrusted text.

### Decision 3: Run-time values stay placeholders

`show` passes `run_time = {"BRANCH", "RESULT_PATH", "REFERENCE", "SNAPSHOT", "SYSTEM_DIR"}`. `render_parts` leaves those placeholders literal (`$BRANCH`) and `repos_overview` writes the snapshot path of each repo as `$SNAPSHOT/<db>`. The spec input part is the text `(filled at run time from <spec ref>)`, and a replan's "Earlier attempt of this ticket" part, which exists only after `keep_replanned` ran, is not shown. The output ends with the line `run time: $BRANCH, $RESULT_PATH, ...` (only the names the shown text uses); `--json` has them in `run_time`.

`$BASE` and `$TICKET` are known: `show` fills `BASE` with `ticket_base(db, i, s)` for a ticket (the integration branch for a change ticket) and `base_of(db)` for a role, and `TICKET` with the ticket id (left as `$TICKET` for a role without a ticket).

*Rejected:*
- **Taking a snapshot lease and a reference lease.** They copy repos and can refresh a snapshot `orch run` is using; a view must not change what a run sees.
- **Inventing a branch name.** The branch is chosen when the run starts (an existing branch, a replan, a change ticket's base); a guessed name would be wrong in exactly the cases worth reviewing.

### Decision 4: Selecting the role, the repo and the ticket

- **Role only.** `<role>` is a key of `[roles]`. Without `--repo`, the repo is the only repo of the role's `level`; with several, `show` exits 2 with `prompts show: role <r> runs in several repos; pass --repo (one of <dbs>)`. With `--repo`, the repo must be one of that level (`prompts show: role <r> does not run in repo <db> (level <l>)`). A role of an agentless kind exits 2 (`prompts show: role <r> runs no agent`). An unknown role or repo exits 2 and lists the known names, through `flow.one_line`.
- **Ticket.** `--ticket T` checks the id like the other commands (`_check_ticket_id`), takes the repo from `find_db` and reads the ticket with `bd show`. The role is the ticket's `role:` label when that role has the repo's level (as the loop decides); otherwise `show` exits 2 with `prompts show: ticket <id> has no role of repo <db>'s level`. A role of kind other than `work`, `plan` or `replan` exits 2 with `prompts show: --ticket covers roles of kind work, plan and replan; run prompts show <role>`. A `<role>` or `--repo` given with `--ticket` must equal what the ticket resolves to, else exit 2 naming both. A failing `bd` read exits 1 with `prompts show: cannot read ticket <id>: <Type>`.
- **No `--path`.** No part depends on a path today (see the proposal's out of scope).

These are the selector and output conventions (`--repo`, `--ticket`, `--json`, one header per source, exit 2 for a bad selector) that layered-config's `orch config show` can reuse.

*Rejected:*
- **A role override with `--ticket`** (show the ticket with another role). The loop never runs a ticket with a role other than its label; the view would show a prompt no run gets.
- **Accepting `--path` as a no-op.** It would suggest a scope that does not exist.

### Decision 5: Untrusted text, a gutter and an exact JSON form

Text form (the default): for each part, a header line `── <n>. <source> ──` (the `source` through `approval.clean`), then every line of the part's text, cleaned by `approval.clean` and prefixed with `│ `. No content line can look like a header, and no control character reaches the terminal. The placeholder line follows the role prompt's header; the `run time:` line comes last.

`--json`: one object `{"v": 1, "role": ..., "repo": ..., "ticket": <id or null>, "kind": ..., "parts": [{"source": ..., "kind": ..., "text": ...}], "placeholders": {...}, "run_time": [...]}` through `json.dumps`, which escapes control characters. The `text` fields are exact, so `"".join(p["text"] for p in parts)` is the run's prompt with the run-time placeholders literal. Part kinds: `role-prompt`, `role-notes`, `spec`, `ticket`, `ticket-notes`, `answers`, `findings`, `history`, `change-tickets`, `decisions`, `memory`, `earlier-attempt`.

*Rejected:*
- **Printing the raw text in the text form.** Ticket text could forge a source header or move the terminal (RV7's concern).
- **Quoting only untrusted parts.** Role notes and `prompts_dir` copies are repo files an agent may have changed; one rule for every part is simpler to check.

### Decision 6: Read-only, beside `orch run` and in agent shells

`show` loads the configuration and `state.json` and never saves either; it takes no `orch.lock`, no snapshot or reference lease, writes nothing to Beads or git, and emits no hook or notification. Its reads are `bd show`, the `bd` list of the change members (replan), `bd memories`, the decisions file, the role notes file and `git for-each-ref` for kept replan refs, all as argument lists. `tstate` may add an empty entry to the loaded state dict; it is never saved. Like `orch queue`, it is not refused in agent runs: an agent learns only what it can already read.

*Rejected:* refusing agent runs. It protects nothing the agent cannot read with `bd show` and the files, and a planner may want to see a role's prompt.

### Decision 7: A doctor warning for a stale copy

A new check `prompts-dir` (scope `host`, needs the configuration). For each `*.md` file directly in `prompts_dir` whose name is a bundled prompt, it reads the copy with `_read_regular` (at most 1 MiB; a non-regular or larger file is `warn` with `prompts_dir file <name> is not a readable regular file`) and compares it with the bundled text. A difference is `warn`:

- message: `prompts_dir copy <name> differs from the bundled prompt of orch <version>; it gets no bundled changes`;
- hint: `compare it with <bundled path>, take what applies, or delete the copy to use the bundled prompt`.

All equal or no `prompts_dir`: `ok` (`no prompts_dir` or `<n> copies match the bundled prompts`). Names without a bundled prompt are not compared.

*Rejected:*
- **Recording the copied version in the copy** (a header comment). It changes the prompt text the agent gets and the first-line contract of the fake agent.
- **`fail` for a difference.** A copy is meant to be edited; a deliberate customisation must not make `orch doctor` exit 1.
- **Comparing only the first line.** Most bundled improvements are below it.

### Invariants

- **No push, tag, merge or branch move.** `show` and the check read only.
- **Branches move only through `merge_into`.** Untouched.
- **Hooks never stop the loop.** Untouched; `show` emits no hook.
- **Agent and ticket text is untrusted.** In `show` it is only printed: cleaned and behind a gutter, or JSON-escaped. Nothing from it becomes a command, an argument or a path; the ticket id comes from the operator and is checked before `bd` gets it.
- **The run's prompt text is unchanged.** `render`, `ticket_context` and the kinds' assembly produce the same text as before.

## Risks / Trade-offs

| Risk | Mitigation |
|---|---|
| **The refactoring changes the run's prompt.** | Unit tests compare `render`/`ticket_context` and the kinds' joined parts with today's output for the same inputs, including empty sections and the replan section. |
| **The view drifts from a kind that later adds a section.** | Both join the same part list; a new section added to the part function shows up in both. Kinds other than `work`, `plan`, `replan` are refused with `--ticket`. |
| **Ticket text forges a header or rewrites the terminal.** | Gutter and `approval.clean`; `--json` escaped. Threat row PS1. |
| **A deliberate customisation warns forever.** | It is a `warn`, exit 0, one line per file; the hint names the way out. Accepted, since a copy that misses bundled rules is the case worth seeing. |
| **`bd memories` or the change list is slow.** | Same reads as a run's prompt; the cost falls on the caller. |

## Migration

None. `orch prompts` and `--copy` behave as before; the run's prompt text is unchanged. A workspace with customised copies in `prompts_dir` sees one `warn` line per differing copy in `orch doctor`.
