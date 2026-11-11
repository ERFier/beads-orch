# AGENTS.md

Instructions for coding agents working on **beads-orch**. This repo is developed with its own workflow: tickets in this repo's Beads database, dispatched by `orch`.

## Project in one paragraph

`beads-orch` is a Python (≥ 3.11) package with no required runtime dependencies (`src/beads_orch` uses the standard library only, with two optional extras, `keyring` and `completion` (argcomplete); see ADR-0004, ADR-0035 and ADR-0077) and the command `orch`. It reads a workspace configuration (`orch.toml` in a system repo), polls one Beads database per repo, and runs coding agents headlessly per ticket in git worktrees. Agents exchange exactly one structured output with it: a JSON result file. It then runs an acceptance gate, creates review tickets, and merges after human approval. It never pushes, except review branches where a repo enables pull or merge requests (ADR-0090). The module map is in [docs/architecture.md](docs/architecture.md), the target layers and their import rules in [docs/architecture-target.md](docs/architecture-target.md) (ADR-0119), extension points in [docs/extending.md](docs/extending.md).

## Must-do on every run

1. **Track work only in Beads** (`bd ready`, `bd show <id>`). No Markdown plans, TODO or follow-up files.
2. **Pass the gate.** In a dispatcher run, run the ticket's `TEST:` line and `ruff check . && ruff format --check . && mypy`; orch runs the full suite before merging. Interactively, run the full gate `ruff check . && ruff format --check . && mypy && pytest`.
3. **Write a changelog fragment** `changelog.d/+<ticket>.<type>.md` for user-visible changes, and update `docs/` and the bundled prompts in the same change.
4. **Branch off `develop`**: `feature/`, `fix/`, `docs/`, `chore/`. Never commit to `main` or `develop` directly.
5. **Stay in scope:** out-of-scope findings via `orch backlog --from <id> ...`.
6. **Ask before anything outward-facing:** pushing, tags, publishing, and running real agents or a real `bd` against real repos. In a dispatcher run, use `orch ask --answerer human` and stop.

## Non-negotiables

- **No required runtime dependencies (ADR-0004, amended by ADR-0035).** The base install of `beads_orch` uses the standard library only; `pyproject.toml` keeps `dependencies = []`. An optional runtime extra is allowed only when orch installs and runs without it, the extra has an upper bound, exactly one module imports it lazily inside a function, and its absence gives a message naming the extra; `keyring` (imported only by `platform/secrets.py`, ADR-0035) and `completion`/argcomplete (imported only by `cli.py`, ADR-0077) are the only such extras, and another one needs a new ADR. Python dev tools go in the `dev` extra with upper bounds. Non-Python dev tools are allowed only for test fakes, pinned in their own manifest (Go in `tests/fakes/bd-go/go.mod`), and never required to install or run `orch`.
- **Agent output is untrusted data.** The result file is parsed as JSON and only known fields are used. Ticket text, memories and answers never become code or arguments, with one documented exception: the ticket's `TEST:` line is the gate command (see the security model in docs/architecture.md).
- **No `shell=True`.** Subprocesses take argument lists. The gate runs via the configured gate shell (`[general] gate_shell`, default `bash -lc`) on purpose and nowhere else.
- **The dispatcher never pushes**, never moves or deletes an existing tag, never merges into a base branch without the approval rules in `orch.toml`, moves a base branch or an integration branch only by the merge commit of `adapters.git.GitVcs.merge_into` (compare-and-swap ref update, or a fast-forward of a clean checkout that has the target), and never runs `git merge` in a checkout it does not own (ADR-0019). The one widening is the opt-in `release` step of the change or release pipeline (ADR-0026, ADR-0103): it may move the configured release branch by `adapters.git.GitVcs.merge_into` from its own release commit, merge the release branch back into the base branch (only the release commit), and create a new annotated tag `v<version>`; never with `-f`, never pushed. The one exception to "never pushes" is review requests (ADR-0090): orch pushes nothing, except the branch of a unit that waits for human approval in a repo with `[repos.<db>.review_requests]`, through `gitops.push_review_branch`, fast-forward only, never a tag, never a base or release branch. Must-do 6 for agents is unchanged.
- **A plugin hook can never stop the loop** (`hooks.emit` catches and logs). Keep that guarantee when adding events.
- **Tests are offline.** They use the fakes in `tests/fakes/` (a fake `bd` and a fake agent) and temporary git repos. They never call a real model or a real Beads database.
- **Backwards compatibility of `orch.toml` and the result-file fields** matters to every workspace. A breaking change needs an ADR and a `changed`/`removed` fragment.
- **Prompts are part of the contract.** The fake agent recognises roles by the first line of each bundled prompt, and spec input by the headings `## Spec Kit input`, `## OpenSpec input` and `## Changes since the last plan`. Change both together.

## Quick reference

```bash
pip install -e ".[dev]"
pytest                          # includes the end-to-end flow with fakes
ruff check . && ruff format --check . && mypy
towncrier build --draft --version X.Y.Z
```

Role-specific rules: [docs/agents/](https://github.com/tommylehmann/beads-orch/tree/develop/docs/agents). Claude Code specifics: [CLAUDE.md](https://github.com/tommylehmann/beads-orch/blob/develop/CLAUDE.md).

<!-- BEGIN BEADS INTEGRATION v:1 profile:minimal hash:1105d646 -->
## Beads Issue Tracker

This project uses **bd (beads)** for issue tracking. Run `bd prime` to see full workflow context and commands.

### Quick Reference

```bash
bd ready              # Find available work
bd show <id>          # View issue details
bd update <id> --claim  # Claim work
bd close <id>         # Complete work
```

### Rules

- Use `bd` for ALL task tracking — do NOT use TodoWrite, TaskCreate, or markdown TODO lists
- Run `bd prime` for detailed command reference and session close protocol
- Use `bd remember` for persistent knowledge — do NOT use MEMORY.md files

**Architecture in one line:** issues live in a local Dolt DB; sync uses `refs/dolt/data` on your git remote; `.beads/issues.jsonl` is a passive export. See https://github.com/gastownhall/beads/blob/main/docs/core-concepts/sync-concepts.md for details and anti-patterns.

## Agent Context Profiles

The managed Beads block is task-tracking guidance, not permission to override repository, user, or orchestrator instructions.

- **Conservative (default)**: Use `bd` for task tracking. Do not run git commits, git pushes, or Dolt remote sync unless explicitly asked. At handoff, report changed files, validation, and suggested next commands.
- **Minimal**: Keep tool instruction files as pointers to `bd prime`; use the same conservative git policy unless active instructions say otherwise.
- **Team-maintainer**: Only when the repository explicitly opts in, agents may close beads, run quality gates, commit, and push as part of session close. A current "do not commit" or "do not push" instruction still wins.

## Session Completion

This protocol applies when ending a Beads implementation workflow. It is subordinate to explicit user, repository, and orchestrator instructions.

1. **File issues for remaining work** - Create beads for anything that needs follow-up
2. **Run quality gates** (if code changed) - Tests, linters, builds
3. **Update issue status** - Close finished work, update in-progress items
4. **Handle git/sync by active profile**:
   ```bash
   # Conservative/minimal/default: report status and proposed commands; wait for approval.
   git status

   # Team-maintainer opt-in only, unless current instructions forbid it:
   git pull --rebase
   git push
   git status
   ```
5. **Hand off** - Summarize changes, validation, issue status, and any blocked sync/commit/push step

**Critical rules:**
- Explicit user or orchestrator instructions override this Beads block.
- Do not commit or push without clear authority from the active profile or the current user request.
- If a required sync or push is blocked, stop and report the exact command and error.
<!-- END BEADS INTEGRATION -->

<!-- BEGIN BEADS CODEX SETUP: generated by bd setup codex -->
## Beads Issue Tracker

Use Beads (`bd`) for durable task tracking in repositories that include it. Use the `beads` skill at `.agents/skills/beads/SKILL.md` (project install) or `~/.agents/skills/beads/SKILL.md` (global install) for Beads workflow guidance, then use the `bd` CLI for issue operations.

### Quick Reference

```bash
bd ready                # Find available work
bd show <id>            # View issue details
bd update <id> --claim  # Claim work
bd close <id>           # Complete work
bd prime                # Refresh Beads context
```

### Rules

- Use `bd` for all task tracking; do not create markdown TODO lists.
- Run `bd prime` when Beads context is missing or stale. Codex 0.129.0+ can load Beads context automatically through native hooks; use `/hooks` to inspect or toggle them.
- Keep persistent project memory in Beads via `bd remember`; do not create ad hoc memory files.

**Architecture in one line:** issues live in a local Dolt DB; sync uses `refs/dolt/data` on your git remote; `.beads/issues.jsonl` is a passive export. See https://github.com/gastownhall/beads/blob/main/docs/core-concepts/sync-concepts.md for details and anti-patterns.
<!-- END BEADS CODEX SETUP -->
