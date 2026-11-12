# ADR-0027: The role catalog and cross-family reviews

Status: Accepted · Date: 2026-10-20 · Builds on ADR-0004 (stdlib-only runtime package), ADR-0015 (agent strategies, `provider`, `family`, `model`), ADR-0016 (tool lists, `choose_tool`, paused providers), ADR-0019 (`merge_into`, compare-and-swap), ADR-0023 (doctor check registry), ADR-0026 (`propose_role`; format)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0088](0088-model-tiers.md) (D5): roles with tier pick tools by tier; D5 holds only for roles without tier; [ADR-0158](0158-more-impl-simple.md) (D1, D3): planner aims for smallest-scope role again; impl-simple default names files; [ADR-0165](0165-change-security-review.md) (D5): no per-ticket security swap in a change with one change security review. Edited in place: undated (beads-orch-o7qw): change merge also carries the epic's Reviewed-by trailer (D6); contradicts own rejected alternative.

## Context

The bundled planner prompts name the workspace's roles from a fixed text, which tool runs a role is visible only in `orch.toml`, and reviews stay within one model family (`openspec/changes/role-routing/proposal.md`, "Why"):

- **The planner does not know the workspace's roles** (`beads-orch-0ys`). `planner.md` describes `impl-simple` as "a small local model", which does not exist in this repo (`impl-simple` and `impl-complex` both run `claude-sonnet`), offers `impl-codex` whether codex is installed or not, and a workspace that adds or removes a role must also override the prompt.
- **Escalation can be a plain retry.** `impl-simple` → `impl-complex` with the same tool, prompt and notes only reruns the ticket; nothing warns about it.
- **Reviews stay within one vendor** (`beads-orch-afi`). Since ADR-0015/0016 tools carry `provider`, `family` and `model` and a role can list several tools, but no rule uses the family.

Code facts this ADR fits (develop at 2cf2f14):

- **Rendering.** `agents.render(rc, db, refs=(), **kw)` (`agents.py:73`) returns `Template(C.prompt_text(rc["prompt"])).safe_substitute(v) + role_notes(db, rc)`. `agents.py` imports `approval`, `hooks`, `journal`, `strategies`, `beads`, `config`, `failures`, `gitops.RESULT_NAME`, `state` and `util`; it never imports `doctor`. `doctor` never imports `agents`, `kinds`, `loop` or `cli` (`docs/architecture.md`, dependency direction).
- **Prompts.** `planner.md` lines 24–31 list `arch`, `security-arch`, `impl-simple`, `impl-complex`, `impl-codex`, `test` and `plan` literally, followed by "Aim for as much `impl-simple` as is reasonable."; `replanner.md` lines 14 and 18 use `role:impl-simple` and `role:impl-complex` in example commands. Ticket routing depends on the names `role:arch`, `role:security-arch` and `role:plan`.
- **Roles.** `[roles.<r>]` has `level` (read as `rc.get("level", "repo")`), `kind` (dispatched by `hooks.KINDS.get(rc.get("kind", ""))`, so a role without `kind` never runs), `tool` or `tools` (`config.role_tools(rc)`), `prompt`, `notes`, `review_role`, `escalate_to`. Unknown role keys are not rejected. `config._check_role_tools(roles, tools)` (`config.py:480`) is the pattern for role-key validation (`ConfigError` naming `[roles.<name>]`). `level_of(db)` is the repo's level. `Config.pipelines` holds the validated pipeline table per repo, defaults filled in, so each has a `propose_role`.
- **Tools.** `config._check_tool_keys(tools)` checks `agent`, `provider`, `family`, `model` as non-empty strings; `coauthor` is not validated. A tool's program is `tools[t]["cmd"][0]`; the doctor check `programs` checks only tools with a non-empty `cmd`. `strategies.provider_of(tool) -> str` (`strategies.py:462`) always returns a value (the tool name at worst); `strategies.family_of(tool) -> str | None` (`strategies.py:471`) returns `family`, else the strategy's `default_family` (`claude`, `gpt`), else None. Both read the global `C`.
- **Program resolution.** `util.resolve(cmd: list[str]) -> list[str]` (`util.py:23`) returns a command with a path separator unchanged and raises `FileNotFoundError` for a bare name not on `PATH`. `doctor.resolve_program(prog) -> str | None` (`doctor.py:197`) adds the executable-file test for a path; tests monkeypatch `doctor.resolve_program`.
- **Tool choice.** `kinds.choose_tool(tools, paused, last=None)` (`kinds.py:124`), `_session_tool(s, db, tid)` (`kinds.py:136`, only a `str`), `pick_tool(s, db, tid, rc)` (`kinds.py:145`), `_select_tool(s, db, tid, role, rc)` (`kinds.py:151`, logs `<tid>: switching <old> → <new>` and `<tid>: no available tool for role <role>`). `note_run` sets the ticket entry's `session = {"tool": meta["tool"], "id": …}` after every run; it is never cleared when a ticket finishes.
- **Reviews.** The work kind (`kinds.py:376–392`) takes `rc.get("review_role", "")`, replaced by `C.general.get("security_review_role", "security-review")` for `security-sensitive` tickets, creates one review ticket and stores `s["reviews"][key(db, rid)] = tid`. `process_review` (`kinds.py:442`) reads `tid` from that map, calls `_select_tool(s, db, rid, role, rc)` before the run, and after a valid result (`approved` or `changes_requested`) pops the map entry; on approval `bd_close(db, rid, "Approved")` and `_merge_with_marker(db, impl, s)` → `merge_or_hold` → `do_merge`; on `changes_requested` it stores the findings and reopens the ticket. `gitops.send_back` (`gitops.py:1169`) counts a send-back after a failed merge.
- **Merges.** `gitops.merge_into(db, branch, target) -> tuple[bool, str, str]` (`gitops.py:715`) writes `-m f"Merge branch '{branch}' into {target}"` with `git commit-tree` and moves `target` by compare-and-swap (`_move_branch`). Callers: `do_merge` (the ticket merge, `gitops.py:842`; into the base branch or, with `integration_branches = true` as in this repo, into the change's integration branch), `_merge_change` (the change merge, `gitops.py:920`) and the release step (`pipeline.py:1549`, `pipeline.py:1577`). The work commit's trailer comes from `C.tools.get(tool, {}).get("coauthor")` (`gitops.commit_body`, `gitops.py:218`).
- **Beads notes.** `beads.notes_append(db, tid, text)` runs `bd update <tid> --append-notes <text>` (`beads.py:75`).
- **Doctor.** `doctor.register(Check)` with scopes `host`, `repo`, `tool` (`doctor.py:99`); a host check returns `list[Result]` with `status`, `message`, `hint`.

This ADR records Decisions 1–6 of `openspec/changes/role-routing/design.md`, their rejected alternatives and its invariants (delta specs `specs/role-catalog/spec.md`, `specs/cross-family-review/spec.md`, `specs/agent-strategies/spec.md`, `specs/tool-selection/spec.md`). It also settles what the design leaves open: where the code lives, the exact `$ROLES` format, the validation messages, what the doctor checks compare, the review tool choice step by step, and how the reviewer is recorded.

**Contract changes:**

- `orch.toml`: the optional role keys `[roles.<r>] description` (string), `plannable` (bool, default true) and `cross_family` (bool, default false, kind `review` only). `[tools.<t>] coauthor` is now validated (Decision 7).
- The prompt placeholder `$ROLES`, used by the bundled `planner.md` and `replanner.md` (first lines unchanged).
- The ticket-entry state field `review_tool`.
- The doctor checks `role-catalog` and `role-escalation`.
- The merge commit of a ticket's branch may end with a `Reviewed-by:` trailer.
- New log lines and a review-ticket note.

No new kind, no new event, no new label, no new result-file field, no new CLI command and no new module.

## Decision

### 1. `description` per role and bundled defaults (design Decision 1)

`[roles.<r>] description` is an optional string of 1–500 characters without control characters or line breaks. orch ships default descriptions for the seven role names the prompts name today, with today's texts, except that `impl-simple` describes the size of the work instead of "a small local model". A configured `description` replaces the default; a workspace changes a text through `orch.toml` only.

**Placement.** The constant and the pure selection live in `config.py`, the rendering in `agents.py`:

- the design places the defaults "next to `render` in `agents.py`"; its point is "no new module or prompt file". The doctor check `role-catalog` (Decision 4) needs the defaults too, and `doctor` must not import `agents` (dependency direction). `config` is below both, so the constant lives there; `agents.render` remains the only place that renders it;
- no new module.

```python
# config.py
DEFAULT_DESCRIPTIONS: dict[str, str] = {
    "arch": "ADRs, schemas with examples, architecture docs.",
    "security-arch": "This repo's threat model, security requirements (REQ-*), risk register.",
    "impl-simple": "Small, fully specified changes: 1–3 files, about 150 changed lines at most, "
    "exact signatures, the relevant code pasted into the ticket, no decisions needed.",
    "impl-complex": "Several files, refactoring, tricky logic, integration.",
    "impl-codex": "Isolated modules or scripts with a clear interface.",
    "test": "The security test cases of the REQs a change implements, plus edge cases and "
    "regressions. Create one after every security-sensitive implementation ticket and "
    "let it depend on it.",
    "plan": "Follow-up planning after arch/security-arch tickets.",
}
```

No default contains `local model`. Each default passes the validation of Decision 7.

### 2. `$ROLES`: which roles the catalog lists and how (design Decision 2)

**Selection.** A role is listed when all hold:

1. its `kind` is `work` or `plan` (a role without `kind` is not listed);
2. `rc.get("level", "repo") == level_of(db)`, where `db` is the repo `render` is called for (the ticket's repo);
3. `plannable` is not `false`;
4. its name is not the `propose_role` of any entry in `Config.pipelines`, in any repo and at any level, with the default `propose` filled in, whether or not that pipeline has a `propose` step (the proposer runs only inside the pipeline);
5. it has a `description` or a `DEFAULT_DESCRIPTIONS` entry;
6. at least one of its tools is available (below).

Kinds `review`, `answer`, `replan`, `rank`, `summary`, `delegate` and agentless kinds are never listed: the planner cannot usefully create such tickets.

`plannable = false` keeps a role for escalation or for hand-made tickets without offering it to the planner.

**Tool availability.** A tool is available when:

- it is a key of `C.tools`;
- and either its `cmd` is missing or empty (the same rule as the doctor check `programs`: nothing to check), or `util.program_path(cmd[0])` is not None.

`util.program_path(prog: str) -> str | None` is the body of today's `doctor.resolve_program`, moved to `util` so that `agents` resolves programs without importing `doctor`. `doctor.resolve_program(prog)` stays as a one-line wrapper that returns `program_path(prog)`, so preflight, doctor and their monkeypatching tests keep working.

Nothing is cached. The catalog is computed on every render whose template uses `$ROLES`, so a reload that adds a role or a tool, or an installed program, shows up at the next planner or replanner run. A paused provider does not remove a role (rejected alternative).

**Line format.** One line per listed role, in the order of the `[roles]` table in `orch.toml`, joined by `\n`, with no trailing newline:

```
- `role:<name>` – <description> (tools: <tool>[ (<parts>)][, <tool>[ (<parts>)]]…)
```

- the separator after the label is a space, an en dash (U+2013) and a space, as in today's `planner.md`;
- `<description>` is the configured `description`, else the default, verbatim;
- the tools are the role's available tools in `role_tools(rc)` order, separated by `, `;
- `<parts>` are `strategies.family_of(tool)` and `config.tool_model(tool)`, each only when it is a non-empty string, joined by `, `; with neither, the parentheses are left out. The provider fallback of Decision 5 is not used here: an unknown family is omitted, not guessed.

Example: `` - `role:impl-simple` – Small local changes (tools: claude-sonnet (claude, sonnet), qwen) ``.

**Empty catalog.** Without any listed role, `$ROLES` is exactly `- (no plannable roles configured)`.

**Substitution.** `render` adds `ROLES` to its value map only when the prompt's template uses it (`"ROLES" in Template(text).get_identifiers()`, Python ≥ 3.11), so other roles' runs do not resolve programs. `safe_substitute` substitutes in one pass and never re-scans a value, so a `$` in a description stays literal. A caller's `ROLES=` keyword wins, as for every placeholder; none passes one.

```python
# agents.py
def role_catalog(db: str) -> str:
    """The `$ROLES` text for repo db (ADR-0027 Decision 2)."""
```

```python
# config.py
def role_description(name: str, rc: dict) -> str | None:
    """rc["description"] when set, else DEFAULT_DESCRIPTIONS.get(name)."""


def propose_roles(cfg: Config) -> frozenset[str]:
    """The propose_role of every configured pipeline."""


def catalog_roles(cfg: Config, level: str, *, described: bool = True) -> list[str]:
    """Role names meeting rules 1-5 for `level` (1-4 with described=False), in
    configuration order; never the program test."""
```

`role_catalog(db)` = `catalog_roles(C, level_of(db))` filtered by rule 6, then formatted.

### 3. Prompt changes (design Decision 3)

- `planner.md`'s `## Roles` section becomes:
  - the heading `## Roles`;
  - `$ROLES` on its own line;
  - "Give every ticket exactly one `role:` label from this list."
  - "Prefer the role with the smallest scope whose description fits the ticket; one extra ticket is cheaper than a ticket its role cannot finish."

  The "Aim for as much `impl-simple`" paragraph goes. The decision-first rules keep naming `role:arch`, `role:security-arch` and `role:plan`, because ticket routing depends on those names.
- `replanner.md` gets the same `## Roles` section before its numbered steps; its example commands use `role:<role>` instead of `role:impl-simple` (step 3) and `role:impl-complex` (step 5).
- Both first lines stay unchanged, so the fake agent's role recognition is untouched.
- A workspace that overrode either prompt keeps its own text; `$ROLES` is only filled where a prompt uses it.

Amended by [ADR-0158](0158-more-impl-simple.md) (2026-11-08): the role sentence aims for the smallest-scope role again without naming a role ("Prefer the smallest-scope role that fits; split work so as much as is reasonable fits it: two self-contained tickets beat one big one."), and the `impl-simple` default description and the planner's ticket `Context` line ask for the files and functions to change by name instead of pasted code.

### 4. Doctor checks `role-escalation` and `role-catalog` (design Decision 4)

Both are registered in `doctor.py` as `Check(name, "host", fn, doc=…)` with the default `needs_config`, report `ok` or `warn` and never `fail`, and write nothing. They read the `Config` in `ctx.cfg`, never the global `C`.

**`role-escalation`** (`_role_escalation(ctx) -> list[Result]`). For each role `a`, in configuration order, whose `escalate_to` is a non-empty string naming a role `b` in `cfg.roles`, it compares:

- `role_tools(a) == role_tools(b)` (lists, order significant);
- `a.get("prompt") == b.get("prompt")` (unset compares as None);
- `(a.get("notes") or None) == (b.get("notes") or None)` (unset and `""` both mean no notes).

When all three are equal: `Result("warn", "escalation from <a> to <b> is only a retry: same tools, prompt and notes", "give [roles.<b>] another tool, prompt or notes, or change escalate_to in [roles.<a>]")`, one line per pair. Without any: one `Result("ok", "no escalation is only a retry", "")`. An undefined target is not this check's concern.

**`role-catalog`** (`_role_catalog(ctx) -> list[Result]`):

- for each name in `catalog_roles(cfg, level, described=False)` over the distinct levels of `cfg.repos` (rules 1–4 of Decision 2: no description test, no program test) for which `role_description` returns None: `Result("warn", "role <r> is plannable but has no description; the planner prompts leave it out", "set description in [roles.<r>], or plannable = false")`;
- for each role of kind `review` with `cross_family = true` whose tools (`role_tools`) all have the same family by Decision 5: `Result("warn", "review role <r> has cross_family = true, but all its tools are of family <f>", "add a tool of another family to [roles.<r>] tools")`;
- without a warning: one `Result("ok", "every plannable role has a description", "")`.

### 5. `cross_family` on review roles (design Decision 5)

`[roles.<r>] cross_family` (bool, default false) is allowed only on kind `review` (Decision 7).

**Family.** `strategies.effective_family(tool: str, cfg: config.Config | None = None) -> str`:

- `config.tool_family(tool, cfg)`, else the strategy's `default_family`, else `config.tool_provider(tool, cfg)`, else the strategy's `default_provider`, else the tool's name;
- a name not in the configuration's `tools` returns the name.

This is `family_of(t) or provider_of(t)` with an optional `cfg` for the doctor; a `generic` tool without `family` still has one (its provider).

**Choice.** `choose_tool` and `pick_tool` gain a keyword:

```python
def choose_tool(
    tools: list[str],
    paused: frozenset[str],
    last: str | None = None,
    *,
    avoid_family: str | None = None,
) -> str | None: ...
def pick_tool(
    s: dict, db: str, tid: str, rc: dict, *, avoid_family: str | None = None
) -> str | None: ...
def _select_tool(s, db, tid, role, rc, *, avoid_family: str | None = None) -> str | None: ...
def review_avoid_family(s: dict, db: str, rc: dict, impl_tid: str) -> str | None: ...
```

`process_review` computes `f = review_avoid_family(s, db, rc, tid)` and calls `_select_tool(s, db, rid, role, rc, avoid_family=f)`. Step by step:

1. **No cross-family.** `review_avoid_family` returns None unless `rc.get("cross_family") is True`; then the choice is exactly today's.
2. **Implementer family.** It reads `_session_tool(s, db, impl_tid)`, the implementation ticket's last run tool. When that is None or not a key of `C.tools` (state lost, review created by hand, tool removed from the configuration) it returns None: step 4 is skipped.
3. **Own last tool.** `choose_tool` returns the review ticket's own last session tool when it is in the role's list and its provider is not paused, whatever its family: a continuation resumes as before (ADR-0016).
4. **Other family.** Else, with `avoid_family` set, the first tool of the role that is in `C.tools`, whose provider is not paused and whose `effective_family` differs from `avoid_family`.
5. **Fallback.** Else the normal first-available choice. When `avoid_family` was set and the chosen tool's family equals it, `_select_tool` logs `<rid>: no <role> tool outside family <f> available, using <tool>`. When nothing is available, today's `<rid>: no available tool for role <role>` applies and the ticket is set open. A review is never held for lack of another family.

**Switch mid-review.** When the review ticket's last tool's provider is paused (quota in the middle of a review), step 3 fails and steps 4–5 choose again, keeping the cross-family preference. A switch to another tool than the last one is logged as today (`<rid>: switching <old> → <new>`), starts a fresh session and counts no attempt (tool-selection spec). Conversely, a review that fell back to the implementer's family keeps that tool for its continuations while its provider is free (step 3).

**Security review.** The role that runs the review ticket decides: a `security-sensitive` ticket's review runs under `security_review_role`, so cross-family applies when that role sets `cross_family = true`. It is not inherited from the work role's `review_role`.

Amended by [ADR-0165](0165-change-security-review.md) (2026-11-09): the swap no longer applies to the tickets of a Change or BugBatch with an integration branch and a `security-sensitive` ticket; that change gets one change security review under `security_review_role` instead.

**Inputs.** The choice reads only `orch.toml` (roles, tools, families, providers), the paused set and the `session.tool` values orch itself wrote from the tool it chose. Ticket text, review text, notes and agent output never select a tool.

### 6. Recording the reviewer (design Decision 6)

**Note.** After every review run with a valid result (`approved` or `changes_requested`), before the review ticket is closed, `process_review` calls `beads.notes_append(db, rid, review_note(tool))`:

```python
# kinds.py
def review_note(tool: str) -> str:
    """'Reviewed with <tool> (family <f>, model <m>)'; unknown parts and empty parentheses left out."""
```

- the parts are `family <f>` from `strategies.family_of(tool)` and `model <m>` from `config.tool_model(tool)`, each only when known, joined by `, `;
- `tool` is the tool `_select_tool` chose for this run;
- a run without a result, an unavailable provider or an env/tool failure writes no note;
- a failing `bd` call logs `<rid>: could not note the review tool: <error>` and the review continues.

**State field `review_tool`** in the implementation ticket's entry (`tstate(s, db, tid)`):

- type `str`, the name of the tool that ran the approving review;
- set on approval, before `_merge_with_marker`;
- removed (`pop`) when the work kind creates a new review ticket for the ticket, when a review requests changes, and in `gitops.send_back`; a later approval sets it again;
- read only through `review_trailers`; a value that is not a `str` or not a key of `C.tools` is ignored (no trailer).

**Trailers.** `merge_into` gains a keyword-only parameter:

```python
def merge_into(db: str, branch: str, target: str, *, trailers: tuple[str, ...] = ()) -> tuple[bool, str, str]:
```

- without trailers the message is unchanged: `Merge branch '<branch>' into <target>`;
- with trailers, `git commit-tree` gets a second `-m` with the trailers joined by `\n`, so the message is the subject line, one blank line, then one trailer per line;
- a trailer containing a control character or a line break is dropped with the log line `<branch>: dropped a malformed merge trailer`; the merge goes on;
- the move stays the compare-and-swap of `_move_branch`.

```python
# gitops.py
def review_trailers(st: dict) -> tuple[str, ...]:
    """(f"Reviewed-by: {coauthor}",) when st["review_tool"] is a configured tool with a
    non-empty coauthor; () otherwise."""
```

The ticket merge and the change merge pass trailers: `do_merge` calls `merge_into(db, branch, target, trailers=review_trailers(st))`, whether the target is the base branch or an integration branch, and `_merge_change` does the same with the state of the change's epic ticket (amended by beads-orch-o7qw: both merge paths finish through one epilogue, `_after_merge`, and a change merge used to be the only exception). The release merges pass none. The trailer text is the reviewing tool's `coauthor` from `orch.toml` only; a `Reviewed-by:` line in ticket text, review text or agent output never reaches the merge commit. State from before this change, without `review_tool`, merges without the trailer.

### 7. Validation

`config._check_role_keys(roles: dict) -> None` runs in `Config.load` right after `_check_role_tools`; non-dict role entries are skipped as there. `coauthor` joins `_check_tool_keys`. "Control character or line break" means a character of Unicode category `Cc` (this includes newline, carriage return and tab), `Zl` or `Zp`, tested by `config._bad_chars(text) -> bool` (`unicodedata`). Length is `len(text)`.

| Condition | `ConfigError` message |
|---|---|
| `description` not a `str`, or not 1–500 characters | `orch.toml: [roles.<r>] description must be a string of 1 to 500 characters, got <v!r>` (for a `str`: `got <n> characters`) |
| `description` with a control character or line break | `orch.toml: [roles.<r>] description must not contain control characters or line breaks` |
| `plannable` not a `bool` | `orch.toml: [roles.<r>] plannable must be true or false, got <v!r>` |
| `cross_family` not a `bool` (`1` is not) | `orch.toml: [roles.<r>] cross_family must be true or false, got <v!r>` |
| `cross_family` (any value, even `false`) on a role whose `kind` is not `"review"`, including a role without `kind` | `orch.toml: [roles.<r>] cross_family is only allowed on kind "review", got kind <k!r>` (`<k>` is None without `kind`) |
| `[tools.<t>] coauthor` not a `str`, or with a control character or line break | `orch.toml: [tools.<t>] coauthor must be a string without control characters or line breaks, got <v!r>` |

The type check of `cross_family` comes before the kind check. An empty `coauthor` stays allowed and means no trailer, as today. Errors exit 2 at start (`orch run`, `orch doctor`'s `config` check reports them); a reload with an error logs `config reload failed: <message>` and keeps the previous configuration (`reload_if_changed`).

### Invariants (design "Invariants")

- **Branches move only through `merge_into`:** unchanged; only the message of its merge commit can carry trailers, and the move is still the compare-and-swap.
- **No push, no tag:** untouched.
- **Hooks never stop the loop:** no new event; `ticket_done` and the merge events are unchanged.
- **Untrusted text:** ticket text, candidate text and agent output never select a role, a tool or a trailer; descriptions are operator configuration and are only rendered as prompt text.

### Non-goals

- Roles of the system planner (`system-planner.md`, `delegate`).
- Choosing tools by cost, quota history or run statistics.
- A different reviewer prompt per family, or more than one review per ticket.
- Changing which role a ticket gets on escalation; the doctor only warns.

## Rejected alternatives

- **A bundled `roles.md` prompt fragment** with one section per role (design Decision 1). A second prompt file whose sections must match role names, overridable only as a whole.
- **Leaving out roles whose provider is paused** (Decision 2). A pause is transient; the plan would depend on the hour it ran.
- **A separate catalog prompt appended after the role prompt**, like role notes (Decision 3). The role list belongs in the middle of the planner's rules.
- **Rejecting a retry-only escalation or a single-family `cross_family` role at load** (Decision 4). Both work, they are only wasteful; this repo has the first today.
- **A list of review roles per implementation role** (`review_roles = [...]`, the label chosen at review creation; Decision 5). It multiplies roles that differ only in their tool, and freezes the choice before the review is dispatched, when availability may have changed.
- **The reviewer in the implementation commit** (Decision 6). That commit exists before the review.
- **The default descriptions in `agents.py`** (the design's wording). `doctor` needs them and must not import `agents`; `config` is below both (Decision 1).
- **Importing `doctor.resolve_program` into `agents`**: it would reverse the dependency direction. Moving its body to `util` keeps one implementation (Decision 2).
- **A new `pick_review_tool`** beside `pick_tool`. It would duplicate the last-tool and paused rules; a keyword on the existing functions keeps one rule with one exception (Decision 5).
- **`Reviewed-by:` on the change merge or the release merges.** They merge many tickets reviewed by different tools; the ticket merges already carry them (Decision 6).

## Consequences and risks

- **A longer planner prompt.** Descriptions are capped at 500 characters and only plannable roles of the repo's level are listed.
- **Cross-family reviews can be weaker** when the other family's best model is weaker. The key is opt-in per review role, and the tool order still states the preference within a family.
- **A fallback review stays on the implementer's family** for its continuations (step 3 of Decision 5), so a session is not discarded when the other provider comes back.
- **Workspaces with prompt overrides** keep their own lists until they add `$ROLES`.
- **New doctor warnings for existing workspaces:** a retry-only escalation (this repo has one), and system-level work and plan roles (`system-arch`, `system-security-arch`, `system-plan`) without a description, which have no bundled default. Both are `warn` only; `orch doctor` still exits 0.
- **`coauthor` validation** rejects a non-string or a value with a line break. Such a value already produced a malformed `Co-Authored-By:` trailer in every work commit; rejecting it fixes an invalid configuration and does not break a working one.
- **No new runtime dependency** (ADR-0004): `string`, `unicodedata`, `shutil` through `util`.
- **Security surfaces** (the threat model is owned by the dependent `role:security-arch` ticket):
  - **Prompt text from configuration:** descriptions are operator configuration like prompts, validated (length, no control characters or line breaks), substituted once and never run. Tool names, families and models in the catalog also come from `orch.toml`.
  - **Tool choice:** only configuration, the paused set and orch-written session tools decide; no ticket, review or agent text does.
  - **Git:** the merge commit message gains at most one configured trailer per ticket merge; trailers are checked for line breaks twice (load, `merge_into`); branches still move only by compare-and-swap; no push, no tag.
  - **Beads writes:** one fixed-format note per review run, built from configuration values only.
  - **State:** `review_tool` is used only after a membership test against `C.tools`; a forged or stale value yields no trailer.

## Implementation guidance

Work packages map to `openspec/changes/role-routing/tasks.md` (2.1–6.1).

These tickets are `security-sensitive`:

- 3.1: program resolution moved to `util` (the preflight path);
- 5.1: tool choice for agent runs;
- 5.2: git operations (`merge_into` message), Beads writes, state read at merge;
- 5.3: the end-to-end merge with trailers.

2.1 (validation of operator configuration), 3.2, 3.3, 4.1 and 6.1 are not.

| File | Change (task) |
|---|---|
| `src/beads_orch/config.py` | `_bad_chars(text) -> bool`; `_check_role_keys(roles)` with the messages of Decision 7, called after `_check_role_tools`; `coauthor` in `_check_tool_keys` (2.1); `DEFAULT_DESCRIPTIONS`, `role_description(name, rc)`, `propose_roles(cfg)`, `catalog_roles(cfg, level, *, described=True)` (3.1) |
| `src/beads_orch/util.py` | `program_path(prog) -> str \| None` with the body of `doctor.resolve_program` (3.1) |
| `src/beads_orch/doctor.py` | `resolve_program` returns `program_path(prog)` (3.1); `_role_escalation`, `_role_catalog` registered as `role-escalation`, `role-catalog` (4.1) |
| `src/beads_orch/agents.py` | `role_catalog(db) -> str`; `render` adds `ROLES` when the template uses it (3.1) |
| `src/beads_orch/prompts/planner.md`, `replanner.md` | Decision 3 (3.2) |
| `src/beads_orch/templates/orch.toml`, `orch-workspace.toml` | `description` on every role of kind `work` or `plan` (the seven with the bundled texts; `propose`, `system-plan`, `system-arch`, `system-security-arch` with own texts); a commented `# plannable = true` on one implementation role and `# cross_family = false` on `review` (3.3) |
| `src/beads_orch/strategies.py` | `effective_family(tool, cfg=None) -> str` (5.1) |
| `src/beads_orch/kinds.py` | `avoid_family` on `choose_tool`, `pick_tool`, `_select_tool` with the fallback log line; `review_avoid_family`; `process_review` passes it (5.1); `review_note(tool)`, the note after a valid result, `review_tool` set on approval and popped on `changes_requested` and at review creation in the work kind (5.2) |
| `src/beads_orch/gitops.py` | `merge_into(..., *, trailers=())`; `review_trailers(st)`; `do_merge` passes it; `send_back` pops `review_tool` (5.2) |
| `tests/fakes/agent` | no change: the first lines stay and the fake planner's literal `role:impl-simple`/`role:plan` labels remain valid roles of the fixtures |
| `docs/extending.md` | the role keys `description`, `plannable`, `cross_family` (table and validation), the placeholder `$ROLES` and its rules, `coauthor` as the source of `Co-Authored-By:` and `Reviewed-by:`, the two doctor checks (3.1, 6.1) |
| `docs/architecture.md` | catalog rendering, review tool choice, the merge trailer, the state field `review_tool`, `util.program_path` in the `util` row; no new Modules row (6.1) |
| `README.md`, `changelog.d/+role-catalog.added.md`, `changelog.d/+cross-family-review.added.md` | (6.1) |

**Proving tests (per tier, ADR-0020):**

| Tier | File | Proves |
|---|---|---|
| unit | `tests/unit/test_config_roles.py` | defaults load; `description` of 501 characters, with `\n`, with `\t`, `""`, `3` each raise naming the role and `description`; `plannable = "no"`; `cross_family = 1`; `cross_family = true` on a work role and on a role without `kind`; `coauthor = "a\nb"` (2.1) |
| integration | `tests/integration/test_config_roles_reload.py` (new) | a reload to `plannable = "no"` logs `config reload failed` and keeps the old roles (2.1) |
| unit | `tests/unit/test_role_catalog.py` | `program_path` monkeypatched: the line format with family and model, with only one, with neither; configuration order; each exclusion rule (kind, level, `plannable`, `propose_role`, no description, no available tool); a tool without `cmd` counts as available; configured text replaces the default; a `$HOME` in a description stays literal; the empty text; no default contains `local model`; `render` of a prompt without `$ROLES` resolves no program (3.1) |
| unit | `tests/unit/test_prompts.py` | rendered planner and replanner contain the catalog lines and no literal `role:impl-simple` outside them; first lines unchanged; the bundled-content guard (3.2) |
| integration | `tests/integration/test_init.py` | `orch init` and `orch init --workspace` write loadable files where every work and plan role has `description` (3.3) |
| unit | `tests/unit/test_doctor_roles.py` | same tools, prompt and notes warns naming both roles; different tools is `ok`; `notes` unset vs `""` counts as equal; a plannable role without description warns; a single-family `cross_family` role warns; only these warnings → exit 0 (4.1) |
| unit | `tests/unit/test_review_tool.py` | `choose_tool`/`pick_tool` level: Claude → codex, codex → Claude, a generic tool's family is its provider, a paused other provider falls back and logs the family, an unknown implementer takes the first available tool, own last tool kept, a paused own last tool switches to the other family, roles without `cross_family` unchanged (5.1) |
| integration | `tests/integration/test_review_record.py` | temporary git repos and the fake `bd` call log: note text with and without model; the merge commit message ends with `Reviewed-by: <coauthor>` after one blank line; no trailer without `review_tool`, with an unknown tool, or a tool without `coauthor`; a `Reviewed-by:` line in ticket text does not reach the merge commit; the change merge carries the epic's trailer, the release merges none; the target still moves only by compare-and-swap (spy on `_move_branch`) (5.2) |
| e2e | `tests/e2e/test_cross_family_flow.py` | two fake-agent tools with families `claude` and `gpt`, an implementation role on the first and a `cross_family` review role listing both: implemented with the first, reviewed with the second, merged with the second tool's `Reviewed-by:` trailer (5.3) |

**Error paths:**

- Config: `ConfigError`, exit 2 at start; a reload keeps the old configuration.
- Rendering: a failing program lookup counts as not available; it never raises out of `render`.
- Review choice: never holds; no tool at all sets the ticket open as today.
- Note: a `bd` failure is logged and ignored.
- Merge: a malformed trailer is dropped and logged; `merge_into`'s return values are unchanged.

## Migration

1. **Every workspace:** nothing to migrate. Without the new keys the seven bundled roles render with the bundled texts (minus the local-model claim), reviews pick tools as before, and merges without `review_tool` carry no trailer.
2. **Workspaces with other work or plan roles:** add `description` to have them listed; `orch doctor`'s `role-catalog` names them.
3. **Opting in to cross-family reviews:** list tools of more than one family in a review role and set `cross_family = true`; give each tool a `coauthor` to get the `Reviewed-by:` trailer.
4. **Prompt overrides:** a workspace that overrode `planner.md` or `replanner.md` keeps its list; add `$ROLES` to use the catalog.
5. **Plugins:** no change; `merge_into`'s new parameter is keyword-only with a default.
6. **Rollback:** remove the keys. Older versions ignore `description`, `plannable` and `cross_family` (unknown role keys are not rejected) and the state field `review_tool`.
7. **This repo** (workflow follow-up of `tasks.md`): give `impl-complex` another tool or prompt than `impl-simple` or accept the `role-escalation` warning; add `codex` to `review` and `review-opus` with `cross_family = true`.
8. Not BREAKING for `orch.toml` or result files: three new optional role keys, one new placeholder, one new state field, no new result-file field. The `coauthor` check rejects only values that already produced malformed commits.
