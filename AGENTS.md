# AGENTS.md

Instructions for coding agents working on **beads-orch**. This repo is developed with its own workflow: tickets in this repo's Beads database, dispatched by `orch`.

## Project in one paragraph

`beads-orch` is a stdlib-only Python (≥ 3.11) package with one import package `src/beads_orch` and the command `orch`. It reads a workspace configuration (`orch.toml` in a system repo), polls one Beads database per repo, and runs coding agents headlessly per ticket in git worktrees. Agents exchange exactly one structured output with it: a JSON result file. It then runs an acceptance gate, creates review tickets, and merges after human approval. It never pushes. The module map is in [docs/architecture.md](docs/architecture.md), extension points in [docs/extending.md](docs/extending.md).

## Must-do on every run

1. **Track work only in Beads** (`bd ready`, `bd show <id>`). No Markdown plans, TODO or follow-up files.
2. **Pass the gate:** `ruff check . && ruff format --check . && pytest`.
3. **Write a changelog fragment** `changelog.d/+<ticket>.<type>.md` for user-visible changes, and update `docs/` and the bundled prompts in the same change.
4. **Branch off `develop`**: `feature/`, `fix/`, `docs/`, `chore/`. Never commit to `main` or `develop` directly.
5. **Stay in scope:** out-of-scope findings via `orch backlog --from <id> ...`.
6. **Ask before anything outward-facing:** pushing, tags, publishing, and running real agents or a real `bd` against real repos. In a dispatcher run, use `orch ask --answerer human` and stop.

## Non-negotiables

- **No runtime dependencies.** Standard library only; dev tools go in the `dev` extra with upper bounds.
- **Agent output is untrusted data.** The result file is parsed as JSON and only known fields are used. Ticket text, memories and answers never become code or arguments, with one documented exception: the ticket's `TEST:` line is the gate command (see the security model in docs/architecture.md).
- **No `shell=True`.** Subprocesses take argument lists. The gate runs via `bash -lc <command>` on purpose and nowhere else.
- **The dispatcher never pushes**, never moves tags, never merges without the approval rules in `orch.toml`, and never commits to a base branch except the `--no-ff` merge in `gitops.do_merge`.
- **A plugin hook can never stop the loop** (`hooks.emit` catches and logs). Keep that guarantee when adding events.
- **Tests are offline.** They use the fakes in `tests/fakes/` (a fake `bd` and a fake agent) and temporary git repos. They never call a real model or a real Beads database.
- **Backwards compatibility of `orch.toml` and the result-file fields** matters to every workspace. A breaking change needs an ADR and a `changed`/`removed` fragment.
- **Prompts are part of the contract.** The fake agent recognises roles by the first line of each bundled prompt, and spec input by the headings `## Spec Kit input`, `## OpenSpec input` and `## Changes since the last plan`. Change both together.

## Quick reference

```bash
pip install -e ".[dev]"
pytest                          # includes the end-to-end flow with fakes
ruff check . && ruff format --check .
towncrier build --draft --version X.Y.Z
```

Role-specific rules: [docs/agents/](docs/agents/). Claude Code specifics: [CLAUDE.md](CLAUDE.md).
