# ADR-0158: The planner aims for the smallest-scope role, and the small role asks for names, not pasted code

Status: Accepted · Date: 2026-11-08 · Candidate `beads-orch-6t7zx` (coverage: full) · Ticket `beads-orch-dn7aa.3` · Spec `openspec/changes/more-impl-simple` · Capability `role-catalog` (MODIFIED "The planner prompts list the configured roles", MODIFIED "Bundled default descriptions") · Amends [ADR-0027](0027-role-catalog-and-cross-family-review.md) Decision 3 ("Prompt changes") · Builds on [ADR-0107](0107-prompt-budget.md) (prompt budget)

## Context

The planner picks the small role too rarely (user decision 2026-11-06, `beads-orch-6t7zx`). Measured from the run journal, 2026-10-28 to 2026-11-06 (599 implementation tickets, 3,588 agent runs):

- first role of an implementation ticket: `impl-simple` (claude-haiku, codex-luna) 29 %, `impl-complex` 64 %, `impl-codex` 7 %; the daily `impl-simple` share was 17–46 % with no trend;
- the small models did about 13 % of implementation agent time (4.7 h of about 36 h);
- escalation `impl-simple` → `impl-complex`: 28 of 174 tickets (16 %), mostly after too many failed attempts; 13 of them were replanned later;
- `impl-complex` → replan: 56 of 382 tickets (15 %), mostly after too many review rounds.

Small-model tickets fail no more often than larger-model tickets. The planner is too cautious; the small models are not overloaded.

Two causes:

- **The aim got lost.** The early `planner.md` said "Aim for as much `impl-simple` as is reasonable." [ADR-0027](0027-role-catalog-and-cross-family-review.md) Decision 3 replaced the literal role list by the role catalog `$ROLES` and dropped that sentence, because it names a role a workspace may not have. Since then `planner.md` and `replanner.md` only say "Prefer the role with the smallest scope whose description fits the ticket; one extra ticket is cheaper than a ticket its role cannot finish."
- **The bar is high.** The bundled `impl-simple` description (`config.DEFAULT_DESCRIPTIONS`) asks for "the relevant code pasted into the ticket", and the planner's ticket format makes `Context:` "relevant code, 30–80 lines verbatim; mandatory for small-model roles". Pasting code costs the planner work, makes tickets longer and is a reason to pick the larger role instead.

**No saving is claimed.** A higher `impl-simple` share is expected to move agent time to cheaper models; that is the hypothesis the Workflow follow-up measures (Decision 5). The bundled prompts do not grow (Decision 4).

Related, out of scope: about 60 % of `impl-simple`'s failed attempts were formatting or lint an autofix would fix (candidate `beads-orch-1agv2`, supervisor note 2026-11-08). The follow-up measures this change in the same window.

Goals: the planner and the replanner split work so that as much as is reasonable fits the smallest-scope role; the bundled `impl-simple` description asks for what a small model needs; the bundled prompts do not grow.

Non-goals: an `orch metrics` report, a new configuration key, a change of the size bar (1–3 files, about 150 changed lines), the escalation chain or `max_attempts`, a share enforced by orch, the autofix (`beads-orch-1agv2`), and workspace-set descriptions.

### Requirement changes

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/more-impl-simple`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/more-impl-simple). Capability `role-catalog`, both MODIFIED, no new id:

- **"The planner prompts list the configured roles"** — the bundled planner and replanner prompts tell the planner to split work so that as much as is reasonable fits the smallest-scope role (new scenario "Aim for the smallest-scope role").
- **"Bundled default descriptions"** — the `impl-simple` default and the planner's ticket `Context` line ask for the files and functions to change by name, never for pasted code (new scenarios "Small role asks for names" and "Templates match the default").

## Decision

### Decision 1: The aim sentence names no role

`src/beads_orch/prompts/planner.md` and `src/beads_orch/prompts/replanner.md` replace "Prefer the role with the smallest scope whose description fits the ticket; one extra ticket is cheaper than a ticket its role cannot finish." (140 bytes) by:

> Prefer the smallest-scope role that fits; split work so as much as is reasonable fits it: two self-contained tickets beat one big one.

(131 bytes). "That fits" refers to the descriptions in the catalog (`$ROLES`) directly above it. The preceding sentence "Give every ticket exactly one `role:` label from this list." stays.

Rejected:

- **Restoring "Aim for as much `impl-simple` as is reasonable."** It names a role a workspace may not define, which ADR-0027 removed on purpose, and the test that no `role:impl-` text appears outside the catalog section would have to be loosened.
- **A new `[roles.<r>] prefer` key or a planner weight per role.** It adds configuration for what one sentence says; the user decision asks for the prompt.

### Decision 2: The `impl-simple` default asks for names, not pasted code

`config.DEFAULT_DESCRIPTIONS["impl-simple"]` and the `description` of `[roles.impl-simple]` in both `orch init` templates (`src/beads_orch/templates/orch.toml`, `src/beads_orch/templates/orch-workspace.toml`) become:

> Small, fully specified changes: 1–3 files, about 150 changed lines at most, exact signatures, the files and functions to change named, no decisions needed.

The size bar, exact signatures and "no decisions needed" stay. A workspace that sets its own `description` keeps it (role-catalog, "Configured text wins").

Rejected:

- **Dropping the size bar as well.** The candidate keeps it; the measured escalation rate (16 %, no higher than the 15 % `impl-complex` replan rate) gives no reason to change it.

### Decision 3: The ticket format's `Context` line follows the description

The planner's mandatory ticket format has `Context:` followed by `<relevant code, 30–80 lines verbatim; mandatory for small-model roles>`. That placeholder line becomes:

```text
<files and functions to change, by name; code only if a name is unclear>
```

(72 bytes, as before). The replanner refers to the planner's format by its field names and needs no change there. No role needs pasted code any more.

Rejected:

- **Keeping the line.** It would make the planner paste code for exactly the role this change wants it to pick more often, which contradicts Decision 2 and makes small-model tickets and their prompts longer.

### Decision 4: Prompt size does not grow

Each of `planner.md` and `replanner.md` is not larger in bytes after the change than before it (`planner.md` 6614, `replanner.md` 4510 on develop when the change was written; the implementing task uses the sizes on develop when it starts). The task checks this once; no permanent test pins a byte count.

Rejected:

- **A permanent unit test with fixed sizes.** It would fail every later prompt change that is right to add a line, and the prompt budget ([ADR-0107](0107-prompt-budget.md)) already bounds the rendered start prompt.

### Decision 5: The share is measured, not enforced

The Workflow follow-up counts, over 14 days after the release, the first-role shares and the escalation rates from `runs.jsonl`, the same way as the Context above, and checks the 40–50 % target share. orch enforces no share.

Rejected:

- **An `orch metrics` table per first role now.** It is a new report with its own tests and is only needed if the count is repeated; it is a candidate of its own then.

### What this amends

- [ADR-0027](0027-role-catalog-and-cross-family-review.md) Decision 3 ("Prompt changes"): the role sentence aims for the smallest-scope role again without naming a role (Decision 1), and the `impl-simple` default asks for files and functions by name (Decisions 2 and 3). ADR-0027 carries an amendment note in that section; its historical text is unchanged.

## Invariants

- **No push, tag, branch move or merge is added**; `merge_into` and the hooks are untouched.
- **Prompts are part of the contract.** The first lines of `planner.md` and `replanner.md` stay unchanged, so the fake agent recognises both roles as before. No spec-input heading changes.
- **Untrusted data.** Ticket text still never becomes code or arguments; the change only alters prompt wording and a default description string.
- **No new contract surface.** No `orch.toml` key, state field, CLI command or option, result-file field, journal field, hook or notification event, prompt placeholder or dependency ([ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md)). No new module, so the layers of [ADR-0119](0119-target-architecture.md) are unaffected.

## Consequences and risks

- **More escalations.** Small models may fail more tickets when the planner sends them more. The follow-up compares the escalation rate with today's 16 % and reports if it rises clearly; the escalation chain keeps a failed ticket moving.
- **Workers read more code themselves.** Without pasted code, a small-model worker opens the named files. It runs in its worktree with the repo at hand, and its start prompt gets shorter.
- **Workspace descriptions are untouched.** A workspace whose `orch.toml` sets its own `impl-simple` description keeps the old bar until it edits it; the new `Context` line still applies to its planner unless it overrides the prompt.
- **Security:** none. No trust boundary, subprocess, git operation or parser changes.

## Migration plan

None. Workspaces without a `description` for `impl-simple` get the new default on upgrade; this workspace's `orch.toml` sets none. Workspaces that set one keep theirs. A workspace that overrode `planner.md` or `replanner.md` keeps its own text.

## Implementation guidance

Order (from `openspec/changes/more-impl-simple/tasks.md`; 2.1 after 1.1, 3.1 and 4.1 after 2.1, 5.1 last):

1. **1.1 This ADR** and the ADR-0027 amendment note (documents only). Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_specs.py`.
2. **2.1 Prompts, default and templates** (Decisions 1–4). Note `wc -c` of `src/beads_orch/prompts/planner.md` and `src/beads_orch/prompts/replanner.md` before editing.
   - `planner.md` and `replanner.md`: replace the role sentence by the text of Decision 1; first lines unchanged.
   - `planner.md`: replace the `Context:` placeholder line by the text of Decision 3.
   - `src/beads_orch/config.py`: `DEFAULT_DESCRIPTIONS["impl-simple"]` gets the text of Decision 2 verbatim; `src/beads_orch/templates/orch.toml` and `src/beads_orch/templates/orch-workspace.toml`: `[roles.impl-simple].description` gets the same text.
   - Tests: `tests/unit/test_prompts.py`: the existing catalog-section test asserts `Prefer the smallest-scope role that fits` and `two self-contained tickets beat one big one` for both prompts instead of the old sentence (the requirement changes; the PR says so), no `role:impl-` outside the role list; the rendered planner prompt contains `files and functions to change, by name` and neither `pasted` nor `mandatory for small-model roles`. `tests/unit/test_role_catalog.py`: the line of `impl-simple` without a `description` contains `exact signatures`, `the files and functions to change named` and `no decisions needed`; both templates' `[roles.impl-simple].description` (read with `tomllib`) equals `DEFAULT_DESCRIPTIONS["impl-simple"]`.
   - After the edit, `wc -c` shows neither prompt grew; the PR states both sizes before and after.
   - Gate: `python -m pytest -q tests/unit/test_prompts.py tests/unit/test_role_catalog.py tests/unit/test_init.py tests/unit/test_prompt_show.py tests/unit/test_prompt_budget.py`.
3. **3.1 Guide** — `docs/guide/how/roles-and-tools.md`: one sentence under "When it acts" on how the planner chooses a role, one under "What you can decide" that `roles.*.description` sets what the planner sends to a role, ADR-0158 under "Details"; the page stays under the 4096-byte guard. Gate: `python -m pytest -q tests/unit/test_mechanism_guide.py tests/unit/test_docs_site.py`.
4. **4.1 Changelog** — a `changed` fragment `changelog.d/+<ticket>.changed.md`. Gate: `towncrier build --draft --version 0.0.0`.
5. **5.1 Integration** — the full gate and `openspec validate more-impl-simple --strict`.

Error paths: none new; no code path gains a branch, and no exception type is added. No ticket is `security-sensitive`: they change prompt wording, a default string, templates and docs only.
