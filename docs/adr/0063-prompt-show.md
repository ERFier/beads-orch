# ADR-0063: `orch prompts show` prints the assembled prompt, and doctor warns about stale `prompts_dir` copies

Status: Accepted · Date: 2026-10-29 · Candidate `beads-orch-xhzd` · Spec `openspec/changes/prompt-show` · Builds on ADR-0023 (doctor check registry), ADR-0032 (prompt rules), ADR-0057 (read-only `orch queue`)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0107](0107-prompt-budget.md) (D5): show adds sizes, cuts, the budget and --tool (only 'builds on').

## Context

- **Nothing shows the prompt an agent really gets.** On 2026-10-27 the user asked for a way to review it (candidate `beads-orch-xhzd`). Today a run's prompt is put together in four places at run time:
  - the role prompt (`agents.render`): the bundled file in `src/beads_orch/prompts/`, or its copy in `[workspace] prompts_dir` (`Config.prompt_text`), with placeholders filled from `orch.toml` (`$REPOS` carries each repo's `notes` line, `$ROLES` the role catalog);
  - the project role notes (`agents.role_notes`): `<repo>/<role_notes_dir>/<notes>.md`;
  - for a plan role, the spec input (`specs.prompt_section`);
  - the ticket context (`agents.ticket_context`): ticket text, ticket notes, answered questions, findings, earlier attempts, open tickets of the change (replan), project decisions and project memory.
- **`orch prompts` only lists and copies.** It prints the bundled file names, and `--copy` writes them into `prompts_dir`. Reviewing a prompt means reading orch's source to learn which parts exist, and reading orch's package, the workspace and Beads to fill them in.
- **A copy in `prompts_dir` silently falls behind.** `Config.prompt_text` takes a copy whenever one exists. A copy made before an orch release keeps the old text and never gets the bundled improvements of later releases, for example the prompt rules of ADR-0032 and ADR-0062. Nothing reports it.
- **No saving is claimed.** The change adds a read-only view and a doctor warning; it claims no time or process saving.

This ADR takes the candidate `beads-orch-xhzd`.

Code facts the decisions rely on (`src/beads_orch/agents.py`, `kinds.py`, `config.py`, `cli.py`, `doctor.py`, `loop.py`, `beads.py`; 2026-10-29):

- **Role prompt.** `agents.render(rc, db, refs, snap, **kw)` reads `Config.prompt_text(rc["prompt"])`: the file in `prompts_dir` when it exists, else the bundled `beads_orch/prompts/<name>`. It fills the placeholders with `string.Template.safe_substitute`: `$REPOS` from `repos_overview(snap)` (each repo's level, base, snapshot path, gate setup, gate and `notes` line), `$ROLES` from `role_catalog(db)`, `$REFERENCE` from the leased reference copies, `$SNAPSHOT`/`$SYSTEM_DIR` from the snapshot lease, the `$ADR_DIR`-style keys from `[repos.<db>]`, and the run's own values passed as `kw` (`TICKET`, `BRANCH`, `BASE`, `RESULT_PATH`). It appends `role_notes(db, rc)`: `"\n\n## Project-specific rules for this role (<db>)\n\n"` and the role notes file.
- **Ticket context.** `agents.ticket_context(db, i, st, change_tickets=...)` joins with `"\n\n"`: `# Ticket <id>: <title>` and the description, `## Ticket notes`, `## Answered questions`, `## Findings you must address`, `## Earlier failed attempts`, `## Open tickets of this change` (replan only), `## Project decisions`, `## Project memory`.
- **Assembly per kind** in `kinds.py`:
  - `work` (`_process_work`): `render(...) + "\n\n" + ticket_context(db, i, st) + _earlier_attempt(db, tid)`;
  - `plan`/`replan` (`_process_meta`): `render(...)`, then `"\n" + specs.prompt_section(ref, s, db, snap)` when the ticket has a `Spec:` line, then `"\n\n" + ticket_context(...)`, then, in a replan whose branch was kept, `## Earlier attempt of this ticket`;
  - `review`, `answer`, `rank`, `summary` build theirs from a run's diff, gate result, question or ranking input.
- **Role of a ticket.** The loop takes it from the `role:` label (`beads.role_of`) and runs it only when that role's `level` is the repo's level. `beads.find_db(tid, state)` maps an id to its repo. `loop.AGENTLESS_KINDS` are the kinds without an agent.
- **Read-only precedent.** `orch queue` (ADR-0057) is a separate read-only process: no `save_state`, no `orch.lock`, no Beads write, no hook; it is not refused in agent runs.
- **Doctor.** `doctor.register(Check(name, scope, fn, ...))` (ADR-0023); scope `host` runs once; `Result("ok" | "warn" | "fail", message, hint)`; a `warn` does not change the exit code. `doctor._read_regular(p, limit)` reads a regular file without blocking.
- **Terminal safety.** `approval.clean` keeps newlines, turns tabs into spaces, drops CR and masks every other non-printable character with `?`.

Goals: show the prompt an agent gets, part by part, with the source of each part; show exactly the run's text, never a second reconstruction that can drift; tell the operator when a `prompts_dir` copy no longer matches the bundled prompt.

Non-goals: the prompt of a past run (the prompt is not stored; the journal keeps no prompt text); path scopes, prompt purposes (`beads-orch-yvya`) and `orch config show` (layered-config, `beads-orch-h2y9`); `--ticket` for roles of kind `review`, `answer`, `rank`, `summary`, `delegate` and the agentless kinds; shell completion of role names.

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The ADDED requirements have the reserved ids REQ-330 to REQ-333, class `spec` in the Requirement index of `docs/security/threat-model.md`. ADR-0063 was reserved the same way. No new `R-` id.

| ID | Class | Requirement | Capability |
|---|---|---|---|
| REQ-330 | `spec` | orch prompts show prints a role's prompt with the source of each part | `prompt-show` |
| REQ-331 | `spec` | orch prompts show --ticket prints the prompt of the ticket's next run | `prompt-show` |
| REQ-332 | `spec` | The shown prompt is the run's prompt, read-only | `prompt-show` |
| REQ-333 | `spec` | Doctor warns about a prompts_dir copy that differs from the bundled prompt | `workspace-doctor` |

## Decision

### 1. An action `show` of the existing `orch prompts` command (REQ-330, REQ-331)

`orch prompts show <role> [--repo R] [--ticket T] [--json]`. `orch prompts` gets an optional sub-action (an argparse sub-parser with `required=False`); without it, `orch prompts` and `orch prompts --copy` behave as before. Every new option and argument has a help text (`cli-help`).

Rejected:

- **A new top-level command** (`orch prompt`). Two commands for one subject; `orch prompts` already owns the prompt files.
- **An option `orch prompts --show ROLE`.** It mixes a read with the write of `--copy` in one parser and gives `--ticket` and `--repo` no clear owner.

### 2. Parts with a source, from the same functions the run uses (REQ-330, REQ-332)

The prompt is a list of parts `Part(source: str, kind: str, text: str)`; the prompt is `"".join(p.text for p in parts)`. The separators the kinds use today (`"\n\n"`, `"\n"`) belong to the text of the following part, so joining is plain concatenation.

- `agents.render_parts(rc, db, refs=(), snap=None, run_time=frozenset(), **kw) -> list[Part]`: the role prompt part and, when present, the role notes part. `render` returns `"".join(...)` of it, so its text does not change.
- `agents.ticket_context_parts(db, i, st, *, change_tickets=False) -> list[Part]`: one part per section of today's `ticket_context`, in the same order. `ticket_context` joins them (the first part without a leading `"\n\n"`).
- `kinds.work_prompt_parts(...)` and `kinds.meta_prompt_parts(...)`: the assembly of the `work` and `plan`/`replan` kinds from the code facts. `_process_work` and `_process_meta` join their parts and send that text; `show` prints the same parts.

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

Rejected:

- **A second reconstruction inside `cli.py`.** It would drift from the kinds' assembly the first time a kind adds a section, and the view would show a prompt no agent gets.
- **Parsing the joined prompt at its `##` headings.** Ticket text can hold the same headings, so the split would follow untrusted text.

### 3. Run-time values stay placeholders (REQ-330, REQ-331)

`show` passes `run_time = {"BRANCH", "RESULT_PATH", "REFERENCE", "SNAPSHOT", "SYSTEM_DIR"}`. `render_parts` leaves those placeholders literal (`$BRANCH`), and `repos_overview` writes the snapshot path of each repo as `$SNAPSHOT/<db>`. The spec input part is the text `(filled at run time from <spec ref>)`, and a replan's "Earlier attempt of this ticket" part, which exists only after `keep_replanned` ran, is not shown. The output ends with the line `run time: $BRANCH, $RESULT_PATH, ...` (only the names the shown text uses); `--json` has them in `run_time`.

`$BASE` and `$TICKET` are known: `show` fills `BASE` with `gitops.ticket_base(db, i, s)` for a ticket (the integration branch for a change ticket) and `config.base_of(db)` for a role, and `TICKET` with the ticket id (left as `$TICKET` for a role without a ticket).

Rejected:

- **Taking a snapshot lease and a reference lease.** They copy repos and can refresh a snapshot `orch run` is using; a view must not change what a run sees.
- **Inventing a branch name.** The branch is chosen when the run starts (an existing branch, a replan, a change ticket's base); a guessed name would be wrong in exactly the cases worth reviewing.

### 4. Selecting the role, the repo and the ticket (REQ-330, REQ-331)

- **Role only.** `<role>` is a key of `[roles]`. Without `--repo`, the repo is the only repo of the role's `level`; with several, `show` exits 2 with `prompts show: role <r> runs in several repos; pass --repo (one of <dbs>)`. With `--repo`, the repo must be one of that level (`prompts show: role <r> does not run in repo <db> (level <l>)`). A role of an agentless kind exits 2 (`prompts show: role <r> runs no agent`). An unknown role or repo exits 2 and lists the known names, through `flow.one_line`.
- **Ticket.** `--ticket T` checks the id like the other commands (`cli._check_ticket_id`), takes the repo from `beads.find_db` and reads the ticket with `bd show`. The role is the ticket's `role:` label when that role has the repo's level (as the loop decides); otherwise `show` exits 2 with `prompts show: ticket <id> has no role of repo <db>'s level`. A role of a kind other than `work`, `plan` or `replan` exits 2 with `prompts show: --ticket covers roles of kind work, plan and replan; run prompts show <role>`. A `<role>` or `--repo` given with `--ticket` must equal what the ticket resolves to, else exit 2 naming both. A failing `bd` read exits 1 with `prompts show: cannot read ticket <id>: <Type>`.
- **No `--path`.** No part depends on a path today. The option arrives with path scopes in layered-config (`beads-orch-h2y9`) and prompt-purposes (`beads-orch-yvya`).

These are the selector and output conventions (`--repo`, `--ticket`, `--json`, one header per source, exit 2 for a bad selector) that layered-config's `orch config show` can reuse.

Rejected:

- **A role override with `--ticket`** (show the ticket with another role). The loop never runs a ticket with a role other than its label; the view would show a prompt no run gets.
- **Accepting `--path` as a no-op.** It would suggest a scope that does not exist.

### 5. Untrusted text, a gutter and an exact JSON form (REQ-331, REQ-332)

Text form (the default): for each part, a header line `── <n>. <source> ──` (the `source` through `approval.clean`), then every line of the part's text, cleaned by `approval.clean` and prefixed with `│ `. No content line can look like a header, and no control character reaches the terminal. The placeholder line follows the role prompt's header; the `run time:` line comes last.

`--json`: one object through `json.dumps`, which escapes control characters:

```json
{"v": 1, "role": "worker", "repo": "app", "ticket": "app-12", "kind": "work",
 "parts": [{"source": "...", "kind": "role-prompt", "text": "..."}],
 "placeholders": {"REPOS": "orch.toml [repos.*] ..."}, "run_time": ["$BRANCH", "$RESULT_PATH"]}
```

`ticket` is `null` without `--ticket`. The `text` fields are exact, so `"".join(p["text"] for p in parts)` is the run's prompt with the run-time placeholders literal. Part kinds: `role-prompt`, `role-notes`, `spec`, `ticket`, `ticket-notes`, `answers`, `findings`, `history`, `change-tickets`, `decisions`, `memory`, `earlier-attempt`.

Rejected:

- **Printing the raw text in the text form.** Ticket text could forge a source header or move the terminal (the concern of STRIDE row RV7).
- **Quoting only untrusted parts.** Role notes and `prompts_dir` copies are repo files an agent may have changed; one rule for every part is simpler to check.

### 6. Read-only, beside `orch run` and in agent shells (REQ-332)

`show` loads the configuration and `state.json` and never saves either; it takes no `orch.lock`, no snapshot or reference lease, writes nothing to Beads or git, and emits no hook or notification. Its reads are `bd show`, the `bd` list of the change members (replan), `bd memories`, the decisions file, the role notes file and `git for-each-ref` for kept replan refs, all as argument lists. `tstate` may add an empty entry to the loaded state dict; it is never saved. Like `orch queue` (ADR-0057), it is not refused in agent runs: an agent learns only what it can already read.

Rejected: **refusing agent runs.** It protects nothing the agent cannot read with `bd show` and the files, and a planner may want to see a role's prompt.

### 7. A doctor warning for a stale copy (REQ-333)

A new check `prompts-dir` in the registry of ADR-0023 (scope `host`, needs the configuration). For each `*.md` file directly in `prompts_dir` whose name is a bundled prompt, it reads the copy with `_read_regular` (at most 1 MiB; a non-regular or larger file is `warn` with `prompts_dir file <name> is not a readable regular file`) and compares it with the bundled text. A difference is `warn`:

- message: `prompts_dir copy <name> differs from the bundled prompt of orch <version>; it gets no bundled changes`;
- hint: `compare it with <bundled path>, take what applies, or delete the copy to use the bundled prompt`.

All equal or no `prompts_dir`: `ok` (`no prompts_dir` or `<n> copies match the bundled prompts`). Names without a bundled prompt are not compared.

Rejected:

- **Recording the copied version in the copy** (a header comment). It changes the prompt text the agent gets and the first-line contract of the fake agent.
- **`fail` for a difference.** A copy is meant to be edited; a deliberate customisation must not make `orch doctor` exit 1.
- **Comparing only the first line.** Most bundled improvements are below it.

### Compatibility

- **Contract surface.** One CLI action, `orch prompts show`, with the options `--repo`, `--ticket` and `--json`, and one doctor check, `prompts-dir`. No new `orch.toml` key, `state.json` field, result-file field, journal field, hook event, label, module of `beads_orch` or dependency. `tests/fakes/` is unchanged. One `added` fragment (written by the docs task).
- **Prompts.** No bundled prompt changes; the first lines and the spec input headings the fake agent recognises stay as they are.
- **Not BREAKING.** `orch prompts` and `orch prompts --copy` behave as before, and the run's prompt text does not change. A workspace with customised copies in `prompts_dir` sees one `warn` line per differing copy in `orch doctor`, with exit code 0.

## Invariants

- **No push, tag, merge or branch move.** `show` and the check only read.
- **Branches move only through `merge_into`.** Untouched.
- **Hooks never stop the loop.** Untouched; `show` emits no hook.
- **Agent and ticket text is untrusted.** In `show` it is only printed: cleaned and behind a gutter, or JSON-escaped. Nothing from it becomes a command, an argument or a path; the ticket id comes from the operator and is checked before `bd` gets it.
- **The run's prompt text is unchanged.** `render`, `ticket_context` and the kinds' assembly produce the same text as before.

## Consequences and risks

| Risk | Treatment |
|---|---|
| **The refactoring changes the run's prompt.** | Unit tests compare `render`/`ticket_context` and the kinds' joined parts with today's output for the same inputs, including empty sections and the replan section. |
| **The view drifts from a kind that later adds a section.** | Both join the same part list; a new section added to the part function shows up in both. Kinds other than `work`, `plan`, `replan` are refused with `--ticket`. |
| **Ticket text forges a header or rewrites the terminal.** | Gutter and `approval.clean`; `--json` escaped. STRIDE row PS1. |
| **A deliberate customisation warns forever.** | It is a `warn`, exit 0, one line per file; the hint names the way out. Accepted, since a copy that misses bundled rules is the case worth seeing. |
| **`bd memories` or the change list is slow.** | Same reads as a run's prompt; the cost falls on the caller. |

Positive consequences: an operator or a planner can review a role's prompt and a ticket's next prompt without reading orch's source; customised prompt copies stop falling behind unnoticed. The `(source, text)` part list is where prompt purposes (`beads-orch-yvya`) will later show their scope.

Security (the threat-model assessment is a separate ticket of the security architect, role `security-arch`): a section "Prompt-show assessment (ADR-0063)" with STRIDE rows PS1 (**T, I**: control characters or a forged source header reach the terminal; `approval.clean`, the gutter, `json.dumps`), PS2 (**T, E**: `show` changes state or the loop, or ticket text becomes a `bd` option; read-only process, id checked by `_check_ticket_id` and passed only as an argument), PS3 (**T**: the shown prompt differs from the run's; one part list, equality tests), PS4 (**S, I**: an agent runs `show`; it learns only what it can already read, like `orch queue`, RV9) and PS5 (**D**: a FIFO or huge file in `prompts_dir` blocks `orch doctor`; `_read_regular` with 1 MiB). No new `R-` id. This ADR names REQ-330..REQ-333; it does not implement them.

## Implementation guidance

The tickets are the tasks of `openspec/changes/prompt-show/tasks.md`; each names its files and its `TEST:` command.

| Task | Decisions | Files | Proving tests |
|---|---|---|---|
| 1.1 | all | this ADR, `docs/decisions.md`, `docs/security/threat-model.md` | `tests/unit/test_req_index.py` and the doc checks |
| 2.1 | 2, 3 | `src/beads_orch/agents.py`, `tests/unit/test_agents.py`, `tests/unit/test_ticket_context.py` | `test_req332_render_parts_join`, `test_req332_ticket_context_parts_join`, `test_req330_run_time_placeholders` |
| 2.2 | 2 | `src/beads_orch/kinds.py`, `tests/unit/test_prompt_parts.py` (new) | `test_req332_kind_prompt_unchanged` |
| 3.1 | 1, 3, 4, 5, 6 | `src/beads_orch/cli.py`, `tests/unit/test_prompt_show.py` (new), `tests/integration/test_prompt_show_cli.py` (new), `tests/unit/test_cli_help.py` | `test_req330_role`, `test_req331_output_form`, `test_req331_ticket`, `test_req332_same_as_run`, `test_req332_read_only` |
| 4.1 | 7 | `src/beads_orch/doctor.py`, `tests/unit/test_doctor_prompts_dir.py` (new), `tests/unit/test_doctor_registry.py` | `test_req333_prompts_dir`, the registry test |
| 5.1 | all | `docs/extending.md`, `changelog.d/+prompt-show.added.md` | existing doc tests, `tests/integration/test_extending.py` |
| 6.1 | all | fixes only | full gate, `openspec validate prompt-show --strict` |

```python
# agents.py
@dataclass(frozen=True)
class Part:
    source: str   # header text, e.g. "bundled prompts/worker.md (orch 1.2.0)"
    kind: str     # "role-prompt" | "role-notes" | "spec" | "ticket" | ... (Decision 5)
    text: str     # exact text, leading separator included

def render_parts(rc, db, refs=(), snap=None,
                 run_time: frozenset[str] = frozenset(), **kw) -> list[Part]: ...
def render(rc, db, refs=(), snap=None, **kw) -> str: ...  # "".join of render_parts
def ticket_context_parts(db, i, st, *, change_tickets: bool = False) -> list[Part]: ...
def ticket_context(db, i, st, *, change_tickets: bool = False) -> str: ...  # joins

# kinds.py
def work_prompt_parts(...) -> list[Part]: ...   # role prompt, notes, ticket context, earlier attempt
def meta_prompt_parts(...) -> list[Part]: ...   # role prompt, notes, spec input, ticket context, kept ref

# cli.py
def cmd_prompts(a) -> int: ...  # gains the optional sub-action "show"

# doctor.py
register(Check("prompts-dir", "host", _prompts_dir,
               doc="prompts_dir copies match the bundled prompts."))
def _prompts_dir(ctx: Context) -> list[Result]: ...  # one warn per differing or unreadable copy, else one ok
```

- The placeholder list of the role prompt part (Decision 2) is carried with the part (for example a field or a parallel mapping returned by `render_parts`); `Part` is the record named above, and the implementer of task 2.1 picks the carrier without changing the joined text.
- Error paths: a bad selector exits 2 with the messages of Decision 4 (through `flow.one_line`); an invalid ticket id exits 2 like the other commands; a failing `bd` read exits 1 with `prompts show: cannot read ticket <id>: <Type>`; a missing role notes file or decisions file yields no part, as `render`/`ticket_context` yield no text today. In the doctor check, an unreadable copy is `warn`, never `fail`.
- Mark tasks 2.1 and 2.2 (change the text sent to agents), 3.1 (prints untrusted ticket text, runs `bd` and `git` subprocesses) and 4.1 (reads files from a configured directory) `security-sensitive`.
- No new e2e test; `tests/fakes/` does not change; no existing test changes its expectations.

## Migration

None. `orch prompts` and `--copy` behave as before; the run's prompt text is unchanged.

For this repo (`tasks.md` "Workflow follow-up"): after the release that ships `orch prompts show`, run `orch doctor` and decide for each `prompts-dir` warning whether the copy is still wanted (recorded in a ticket); at the next `role:worker` dispatch, check with the human's approval that `orch prompts show --ticket <id> --json`, taken just before the run, joins to the prompt the run sent.
