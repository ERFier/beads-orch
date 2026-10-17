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
orch run                                        # loop: polls every poll_s seconds when nothing is ready
orch run --once                                 # one pass: stops instead of polling (tests, manual runs)
orch questions / orch answer <id> A [--note ...] [--general]
orch pending / orch approve <id> [<id> ...]
orch status                                     # includes a "Tools:" block (tool, agent, provider, family, model) and a "Paused providers:" block while a provider is paused
orch unpause [<provider>]                       # end a provider pause early (all providers without a name)
orch expedite <ticket>|--change <name> [--repo <name>]   # run a ticket tree or an OpenSpec change first
orch unexpedite <ticket>|--change <name> [--repo <name>]   # remove an expedite mark
orch logs <ticket> [--repo <name>] [--last | --run <n>]   # find a ticket's runs and print a log with the transcript path
orch metrics [--since <date>] [--csv <dir>]    # time, tokens and cost per change, ticket, role, tool and day
orch prompts [--copy <name>|all]                # list or customise the bundled role prompts
```

`orch status` also lists the in-review, ready-to-merge and waiting sections, the `Pipeline:` and WIP lines, an `Expedited:` line and a `Running:` line.  New work waits while more than `[general] wip_limit` (default 2) tickets are in review or merge; `wip_limit = 0` switches the hold off.

Each agent run and gate is appended to `<data_dir>/runs.jsonl`, the run journal (`[general] journal = false` turns it off).  `orch logs` finds a ticket's runs and prints a log with the transcript path.  `orch metrics` sums time, tokens and cost per change, ticket, role, tool and day, and says how many runs have usage.

`orch run` is single-instance per workspace: a second start while the first is running exits immediately.  Ctrl+C is two-step: the **first** Ctrl+C lets the current ticket finish and then exits 0; the **second** Ctrl+C (sent while a ticket is in progress) aborts the agent, reopens the ticket, and exits 130.  If `orch` crashes, the next run recovers the interrupted ticket automatically.

`orch run` keeps polling every `poll_s` seconds (`[general]`) when no ticket is ready; `orch run --once` stops at that point instead, which the test suite and a single manual pass use.  The loop, not a model, runs the gates, commits and merges; see [A ticket's life](docs/architecture.md#a-tickets-life).

When a coding agent hits a usage limit or a network failure, `orch` pauses that agent's provider without counting an attempt; its tickets stay `open` and wait, while other providers and merges continue.  `orch status` lists active pauses under `Paused providers:` (provider, class, local end time, detail) and `orch unpause [<provider>]` ends them early.  See [Provider pauses](docs/architecture.md#provider-pauses).

Agents call back with `orch ask` (a question that blocks their ticket) and `orch backlog` (an out-of-scope finding, linked with `discovered-from`).

## Security assumptions

Read this before you run `orch` on a workspace. The full threat model is in [docs/security/threat-model.md](docs/security/threat-model.md).

- **A ticket's `TEST:` line runs as a shell command.** The acceptance gate runs it with the configured gate shell (`[general] gate_shell`, default `bash -lc`) in the ticket's worktree, with your user's rights and the dispatcher's environment. Planner agents write these lines, so an agent-written ticket can run any command. This is an **accepted risk**: the gate is a shell command by design. Use the strongest model for planning and read the `TEST:` lines of new tickets.
- **Run the dispatcher in a container or VM with only the workspace mounted.** Agents run headless with their Bash tool and can do anything your user can. `orch` keeps them out of the dispatcher (scrubbed environment, `orch-agent` wrapper), but it is not a sandbox. The container or VM is what limits the damage from a bad `TEST:` line, a manipulated agent or a tampered test fake. Do not mount your home directory, SSH keys or push credentials into it.
- **Keep `[workspace] root` relative** (the default `".."`). An agent in a worktree of the system repo sees a copy of `orch.toml`. With a relative `root`, that copy resolves inside `.orch-worktrees/` and cannot reach your real repos. An absolute `root` would let it reach them (R-14 in the threat model).
- **Keep the workspace on a local filesystem.** The single-instance lock in `.orchestra/` uses OS file locks, and these are not reliable on network shares such as NFS or SMB (R-4).

## Documentation

- [docs/architecture.md](docs/architecture.md): how it works (flow, modules, state, security model)
- [docs/specs.md](docs/specs.md): OpenSpec or Spec Kit for specification and design, orch for everything after (including delta plans and archiving)
- [docs/extending.md](docs/extending.md): new roles, custom prompts, plugin kinds and hooks, and developing `orch` with `orch`
- [docs/development.md](docs/development.md): an optional dev container for working on beads-orch (the maintainer's setup)
- [AGENTS.md](AGENTS.md) and [CONTRIBUTING.md](CONTRIBUTING.md): rules for changing this repo
