# beads-orch

`orch` is a dispatcher for multi-repo development with coding agents. It reads tickets from [Beads](https://github.com/steveyegge/beads) databases — one per repo — and routes each ticket by its `role:` label to an agent: Claude Opus or Sonnet, a local model through opencode, or Codex.

It works on two levels:
- **System level.** A system planner, system architect and system security architect plan across repos and hand each repo a work package.
- **Repo level.** A repo architect refines the work package. Implementers, a tester, reviewers and a security reviewer do the work. Every ticket gets its own git worktree and branch.

Finished work is merged only after `orch approve`, and `orch` never pushes.

Python ≥ 3.11; the `beads_orch` package has no runtime dependencies (standard library only; see ADR-0004).

## Install

The package is not on PyPI, and the names `orch` and `orchestra` there belong to unrelated projects. Install from the git tag:

```bash
pipx install "beads-orch @ git+ssh://git@github.com/<owner>/beads-orch.git@v0.1.0"
orch --version
```

Install the dispatcher you *run* from a tag, not editable from a checkout you let `orch` work on. Otherwise every merge changes the running dispatcher.

## Set up a workspace

**Single repo** — run inside your repo's checkout:

```bash
orch init                       # writes orch.toml for this repo, adds .orchestra/ to .gitignore
$EDITOR orch.toml               # gate, tool, coauthor trailers
bd init
```

**Multi-repo workspace** — run inside the system repo:

```bash
cd workspace/my-system
orch init --workspace           # writes a multi-repo skeleton (my-app, my-lib placeholders)
$EDITOR orch.toml               # fill in repo paths, base branches, gates, tools, coauthor trailers
for r in . ../my-app ../my-lib; do (cd $r && bd init); done
```

`orch` finds its configuration via `--config`, then `$ORCH_CONFIG`, then `orch.toml` in the working directory or a parent. Runtime data (state, questions, logs) goes to `.orchestra/` next to `orch.toml`.

You need a Dolt-based Beads release (`bd dolt …` exists), so ticket data never lands in your code branches.

## Use

```bash
orch plan "Users can delete their account"     # system-level plan
orch plan --repo my-app "Fix ..."               # repo-only plan
orch plan --repo my-app --change add-json-export # plan an OpenSpec change
orch plan --repo my-app --spec specs/003-export  # plan a Spec Kit feature folder
orch run                                        # loop; --once stops when nothing is ready
orch questions / orch answer <id> A [--note ...] [--general]
orch pending / orch approve <id> [<id> ...]
orch status
orch prompts [--copy <name>|all]                # list or customise the bundled role prompts
```

`orch run` is single-instance per workspace: a second start while the first is running exits immediately.  Ctrl+C is two-step: the **first** Ctrl+C lets the current ticket finish and then exits 0; the **second** Ctrl+C (sent while a ticket is in progress) aborts the agent, reopens the ticket, and exits 130.  If `orch` crashes, the next run recovers the interrupted ticket automatically.

Agents call back with `orch ask` (a question that blocks their ticket) and `orch backlog` (an out-of-scope finding, linked with `discovered-from`).

## Documentation

- [docs/architecture.md](docs/architecture.md): how it works (flow, modules, state, security model)
- [docs/specs.md](docs/specs.md): OpenSpec or Spec Kit for specification and design, orch for everything after (including delta plans and archiving)
- [docs/extending.md](docs/extending.md): new roles, custom prompts, plugin kinds and hooks, and developing `orch` with `orch`
- [docs/development.md](docs/development.md): an optional dev container for working on beads-orch (the maintainer's setup)
- [AGENTS.md](AGENTS.md) and [CONTRIBUTING.md](CONTRIBUTING.md): rules for changing this repo
