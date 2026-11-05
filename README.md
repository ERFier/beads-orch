# beads-orch

`orch` is a dispatcher for multi-repo development with coding agents. It reads tickets from [Beads](https://github.com/steveyegge/beads) databases — one per repo — and routes each ticket by its `role:` label to an agent: Claude Opus or Sonnet, a local model through opencode, or Codex.

It works on two levels:
- **System level.** A system planner, system architect and system security architect plan across repos and hand each repo a work package.
- **Repo level.** A repo architect refines the work package. Implementers, a tester, reviewers and a security reviewer do the work. Every ticket gets its own git worktree and branch.

Finished work is merged only after approval (the default), and `orch` never pushes, except the review branch of a repo with `[repos.<db>.review_requests]` that waits for approval ([ADR-0090](docs/adr/0090-review-requests.md)). `orch approve` records approval for the current branch tip and exits; `orch run` merges approved tickets and change epics at its next pass. A commit after approval voids it.

Per repo, `require_approval` takes three values: `true` (every merge waits for `orch approve`), `false` (merge after review) and `"policy"` (rules and a risk score decide per merge; risky ones wait, with the score in `orch status`, `orch pending` and the notification, and an optional `summary` role writes a review summary). See [Merge approval](docs/extending.md#merge-approval-reposdb-require_approval-reposdbapproval).

Python ≥ 3.11; the `beads_orch` package has no required runtime dependencies (standard library only). The one optional extra, `beads-orch[keyring]`, adds system keyring support for secrets; orch installs and runs without it (see ADR-0004 and ADR-0035).

## Install

The package is not on PyPI, and the names `orch` and `orchestra` there belong to unrelated projects. Install from the git tag:

```bash
pipx install "beads-orch @ git+ssh://git@github.com/<owner>/beads-orch.git@v0.1.0"
orch --version
```

To keep the ntfy topic URL out of the committed `orch.toml`, install with the keyring extra and use a reference:

```bash
pipx install "beads-orch[keyring] @ git+ssh://git@github.com/<owner>/beads-orch.git@v0.1.0"
orch secret set ntfy-url        # reads the value from a prompt or stdin
```

```toml
[notify]
ntfy_url = { secret = "ntfy-url" }   # or { secret = "ntfy-url", env = "NTFY_URL" }
```

Notifications are typed events. `[notify] channels` names the channels (`ntfy`, `hook` or a plugin's) and `[notify.events.<name>]` sets `enabled`, `priority`, `channels` and `repeat_minutes` per event or group (`action`, `info`); `machine.toml` profiles can override them. `[notify.events.info] enabled = false` keeps orch silent about finished work. See [Notifications](docs/extending.md#notifications).

A reference resolves at each use, from the environment first, then from the keyring. `orch secret list`, `check` and `rm` show and remove them; no command prints a value.

- Set `ORCH_SECRET_*` and the `env` variables of references only in the environment of the orch process (a service unit, an env file, `VAR=… orch run`), never in shell startup files (`~/.profile`, `~/.bashrc`), because the gate's login shell (`bash -lc`) and agents' own shells re-read them and undo the drop.
- The keyring and orch's environment are readable by every process of the dispatcher's user, agents included, so the dispatcher's user (in its container or VM) should have a keyring with orch's secrets only.
- Rollback: an older version reads a reference table as the `ntfy_url` value and fails in `notify`. Before a rollback, put a literal string back.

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
orch doctor                                     # check this host, the configuration and the tools
orch plan "Users can delete their account"     # system-level plan
orch plan --repo my-app "Fix ..."               # repo-only plan
orch plan --repo my-app --change add-json-export # plan an OpenSpec change
orch plan --repo my-app --spec specs/003-export  # plan a Spec Kit feature folder
orch run                                        # loop: polls every poll_s seconds when nothing is ready
orch run --once                                 # one pass: stops instead of polling (tests, manual runs)
orch questions [--all | --triaged]              # open human questions; --triaged lists answers given without you
orch answer <id> A [--note ...] [--general]
orch pending / orch approve <id> [<id> ...]    # record approval; orch run merges at its next pass
orch pause <provider> [--for <duration> | --until <time>] | --all [--for <duration> | --until <time>]
orch notify                                     # send a notification for open human questions
orch secret set|check|list|rm [<name>]          # secrets for orch.toml references (keyring extra)
orch status                                     # includes a "Tools:" block (tool, agent, provider, family, model) and a "Paused providers:" block while a provider is paused
orch unpause [<provider>]                       # end a provider pause early (all providers without a name)
orch expedite <ticket>|--change <name> [--repo <name>]   # run a ticket tree or an OpenSpec change first
orch unexpedite <ticket>|--change <name> [--repo <name>]   # remove an expedite mark
orch logs <ticket> [--repo <name>] [--last | --run <n>]   # find a ticket's runs and print a log with the transcript path
orch gate run <ticket|branch> --stage <attempt|integration|base|release> [--backend <name>]...   # replay a stage's gate through its gate backends; writes no state
orch metrics [--since <date>] [--csv <dir>] [--tests]   # time, tokens and cost per change, ticket, role, tool, day and gate scope; --tests: slowest tests
orch candidates [--json]                       # show the stored ranking of open OpenSpec candidates
orch candidates rank                            # create a ranking ticket (the `rank` role runs it)
orch candidates accept all|N [N ...]            # apply shown batches and housekeeping (autonomy 1 and 2)
orch candidates pin ID [ID ...] | --clear         # keep the batches of these candidates on top, in your order
orch pipeline [start BATCH | pause | resume | skip STEP]   # the change pipeline of a repo (see below)
orch flow show [--repo DB] [--level pipeline|change|ticket] [--format text|mermaid|dot|bpmn|json]   # print the built-in flow
orch graph [<ticket> | --change <name>] [--format text|mermaid|dot|bpmn|json]   # print the live tickets, changes and reviews as instances of the flow; read-only
orch prompts [--copy <name>|all]                # list or customise the bundled role prompts
orch spec-constitution                          # print a Spec Kit constitution that points to AGENTS.md and ADRs
orch completion bash                            # print a bash completion script
orch ask / orch backlog                         # for agents: a blocking question, an out-of-scope finding
```

Every command and option has help: `orch --help`, `orch <command> --help`.

`orch status` also lists the in-review, ready-to-merge and waiting sections, the `Pipeline:` and WIP lines, an `Expedited:` line and a `Running:` line.  New work waits while more than `[general] wip_limit` (default 2) tickets are in review or merge; `wip_limit = 0` switches the hold off.

`orch candidates` ranks the open OpenSpec candidates (Beads issues labelled `openspec-candidate`) with a `rank` agent role and groups them into batches, one future OpenSpec change each, plus proposals to close, merge, split or link candidates. The table shows your pins and expedited work on top, then the agent's order with a reason each. `[candidates] autonomy` limits what orch writes: `0` (the default) writes nothing to candidates, `1` writes only what you `accept`, `2` also sets `batch:<name>` labels and `related` links after each ranking. See [Candidate ranking](docs/extending.md#candidate-ranking-candidates-rolesrank).

Each agent run and gate is appended to `<data_dir>/runs.jsonl`, the run journal (`[general] journal = false` turns it off).  `orch logs` finds a ticket's runs and prints a log with the transcript path.  `orch metrics` sums time, tokens and cost per change, ticket, role, tool and day, gate time per gate scope, and says how many runs have usage.

`orch run` is single-instance per workspace: a second start while the first is running exits immediately.  Ctrl+C is two-step: the **first** Ctrl+C lets the current ticket finish and then exits 0; the **second** Ctrl+C (sent while a ticket is in progress) aborts the agent, reopens the ticket, and exits 130.  If `orch` crashes, the next run recovers the interrupted ticket automatically.

`orch run` keeps polling every `poll_s` seconds (`[general]`) when no ticket is ready; `orch run --once` stops at that point instead, which the test suite and a single manual pass use.  The loop, not a model, runs the gates, commits and merges; see [A ticket's life](docs/architecture.md#a-tickets-life).

When a coding agent hits a usage limit or a network failure, `orch` pauses that agent's provider without counting an attempt; its tickets stay `open` and wait, while other providers and merges continue. `orch pause <provider>` sets a manual provider pause, and `orch pause --all` holds every new ticket and agent run until its end or `orch unpause`. `orch status` and `orch pending` show approvals and pauses; `orch unpause [<provider>]` ends pauses early. See [Provider pauses](docs/architecture.md#provider-pauses).

Agents call back with `orch ask` (a question that blocks their ticket) and `orch backlog` (an out-of-scope finding, linked with `discovered-from`).

## Gates

orch runs the acceptance gate itself: an attempt gate after each agent run and a merge gate before each merge. Each repo's `test_command` is the full gate. Three optional keys in `[repos.<db>]` make it cheaper without weakening what reaches the base branch: `attempt_test_command` for attempts, `gate_rerun` for one rerun of a failed gate, and `integration_test_command` for ticket merges into a change's integration branch (with `integration_branches = true`). A ticket merge into the base branch, the change merge and the release always run `test_command`. orch picks the command from the merge target, never from ticket text.

orch passes data to the gate command in environment variables, never inside the command string:

- `ORCH_GATE_SCOPE`: `attempt`, `integration` or `full`.
- `ORCH_GATE_CHANGED` (merge and release gates): a file with the paths changed against the merge target, each followed by a NUL byte. `*` means "select everything". A test selector can use it to run only the affected tests. The paths come from agent-written code, so read them NUL-separated and never `eval` them.
- `ORCH_GATE_REPORT` (merge and release gates): an empty directory. JUnit XML files written there are summarised into the run journal and never change the gate's result.

`orch metrics` shows gate time per scope; `orch metrics --tests` shows the slowest tests, files and test groups from those reports, the full-gate trend per change and the `budget` table. With `gate_target_s` (and optionally `gate_target_window` and `gate_debt_role`) orch files one `gate-debt` ticket when the median full merge gate exceeds the target, so a test role trims the suite. The optional `test_budget_s`, `test_budget_e2e` and `test_budget_e2e_group` keys measure each change at its change merge and can file a `test-debt` candidate. The time limit uses estimated gate time from test counts (`est_s`); orch measures test-debt changes at their change merge. See [The test budget](docs/extending.md#the-test-budget-adr-0029) for the keys, budget table and candidate details.

For gates in other languages (JUnit reports and affected-test selection for Go, TypeScript, Rust and Java) see [Gates in other languages](docs/extending.md#gates-in-other-languages).

## Roles

Each `[roles.<name>]` in `orch.toml` says which kind of work a role does, which tools (agents) run it and with which prompt. The planner prompts list the configured roles themselves (`$ROLES`): every `work` or `plan` role of the repo's level with a `description` and at least one installed tool, with the tools' family and model. Set `description` on your own roles to have them offered, and `plannable = false` to keep one out of the list. The list is advice to the planner, not a permission check.

A work role with `question_triage = "answer-opus"` has its questions to the human answered by that answer role first, and a literal repeat on the same ticket gets the earlier answer; only what the answer role escalates reaches you, and `orch questions --triaged` lists every answer given without you. See [Question triage](docs/extending.md#question-triage-adr-0037). With `needs_human_triage = true` on the same role, a ticket that hits its limit of failed attempts or review rounds goes to that answer role once per cause before it needs you; see [Needs-human triage](docs/extending.md#needs-human-triage-adr-0048).

A review role with `cross_family = true` prefers a reviewer of another model family than the implementer, for example codex for work written by Claude. It is a preference: when no other family is available the review runs in the same family and logs that. orch notes the reviewing tool on the review ticket, and the merge commit gets a `Reviewed-by:` trailer from that tool's `coauthor`. `orch doctor` warns about plannable roles without a description, single-family `cross_family` roles and escalations that only retry the same tools and prompt. See [The role catalog](docs/extending.md#the-role-catalog-adr-0027) and [Cross-family reviews](docs/extending.md#cross-family-reviews-cross_family-adr-0027).

## Change pipeline

With a `[repos.<db>.pipeline]` table, `orch` runs a list of steps after each finished change of that repo: close the covered candidates, request a release, run commands from your configuration, propose the next batch of candidates as an OpenSpec change, wait for your `orch approve`, and plan it. A failing step holds the pipeline with a `needs-human` ticket. Without the table nothing changes. The pipeline never pushes (review branches are the one exception, ADR-0090).

```
orch pipeline [--json]                          # the current step per repo
orch pipeline start BATCH [--repo DB]           # start a run at the propose step now
orch pipeline pause | resume [--repo DB]        # stop or continue a run
orch pipeline skip STEP [--repo DB]             # continue after a held step
```

The commands of a pipeline (`command:<name>` steps, `version_command`) come from your `orch.toml` only and run with the dispatcher's rights and environment, through the gate shell like the gate. They carry the same accepted risk as the `TEST:` line and need the same container or VM (see [Security assumptions](#security-assumptions)). The steps, keys and `[candidates] autonomy = 3` are in [Change pipeline](docs/extending.md#change-pipeline-reposdbpipeline).

## Office hours

An optional machine-local `machine.toml` (`~/.config/orch/machine.toml`, `%APPDATA%\orch\machine.toml` on Windows, or the file named by `ORCH_MACHINE_CONFIG`) sets time windows with resource profiles, so orch leaves more of the machine to your own work during office hours. A profile can hold new tickets, merges or pipeline steps, limit gate workers through `ORCH_GATE_WORKERS` (read by your gate command, for example `pytest -n "${ORCH_GATE_WORKERS:-auto}"`) and lower the priority of agents and gates; switches apply at the next loop pass and running work finishes. `orch status` and `orch doctor` show the active window; without the file nothing changes. See [Office hours](docs/extending.md#office-hours-machine-local-machinetoml-adr-0045).

## Parallel runs

By default `orch run` does one thing at a time. A profile in `machine.toml` can let it run several tickets, merges and pipeline steps at once: `max_parallel` sets the number of jobs, `max_gates` the number of gates (both default 1), and `memory_reserve_mb`, `cpu_target` and `gate_cpu_target` make agent runs and gates wait until the machine has room for them, estimated from the memory and CPU time the journal recorded for earlier runs. `[tools.<name>] max_parallel` in `orch.toml` limits the concurrent runs of one tool. `orch status` lists running jobs and waiting starts with their reasons. See [Parallel runs](docs/extending.md#parallel-runs-max_parallel-max_gates-memory_reserve_mb-cpu_target-gate_cpu_target-adr-0046).

## Check the host: `orch doctor`

`orch doctor` checks whether orch can run on this host and workspace and prints one line per check (`ok`, `warn` or `fail`, with a hint for each failure), then a summary. It covers the programs `orch` needs (`git`, `bd`, the tools your roles use, `openspec`), the gate shell, the configuration, each repo's path and base branch, and the login state of the agent tools. Run it after install and whenever something fails at start-up. A broken `orch.toml` is a `fail` line, not a crash.

```bash
orch doctor                 # the checks that cost nothing
orch doctor --list          # list the checks (plugins can add their own)
orch doctor --only gate     # run one check (needs the flag of that check, here --gate)
orch doctor --gate          # also run each repo's configured gate_setup, like a gate does
orch doctor --live          # also send one prompt per agent tool; this costs tokens
```

`--gate` runs the configured `gate_setup` like a gate and `--live` sends one prompt per tool and costs tokens. Both are off by default and refused inside an agent run. Exit codes: 0 when no check failed (warnings allowed), 1 when at least one check failed, 2 for a usage error (unknown option, unknown check name, or a refused flag).

## Shell completion

Install completion support with `pip install "beads-orch[completion]"` (or `pipx install "beads-orch[completion]"`). Bash, zsh and fish load completion automatically when their completion directories are searched. The wheel ships loaders for all three shells. To load it manually in the current shell:

```bash
source <(orch completion bash)                      # bash, for this shell
eval "$(orch completion zsh)"                       # zsh, for this shell
orch completion fish | source                       # fish, for this shell
```

Completion offers open tickets with a `role:` label for `prompts show --ticket`, tickets with journaled runs for `logs`, open root tickets not already expedited for `expedite`, expedited tickets for `unexpedite`, ready-to-merge tickets for `approve`, and open questions for `answer`. It also offers open OpenSpec candidates for `candidates pin` and unregistered decisions for `decisions accept`. Each ticket list is capped at 20; typed values remain accepted. It also completes repositories and other names for each argument. Zsh and fish display ticket titles alongside ids. Only path arguments complete file names.

## Windows

`orch` runs agents and the gate through bash and git worktrees, so the supported Windows setup is **WSL2**: install orch inside a WSL2 distribution, keep the workspace on its Linux file system (not under `/mnt/c`) and follow the Linux steps above. Running natively is possible (Git Bash or MSYS2) but has pitfalls that `orch doctor` reports where it can:

- MSYS2 `bash` found before Git Bash on `PATH`: the gate shell is the wrong one.
- `~` and the working directory in MSYS2 login shells (`bash -lc`): the login shell can start in another directory or home.
- Git Bash without `/usr/bin` on `PATH`, so tools such as `sed` and `grep` are missing in the gate.
- `bin/` vs `Scripts/` in virtual environments: the gate venv's programs live in `Scripts/` on Windows.
- A relative `PYTHONPATH`, which stops resolving once a tool changes the working directory.
- A removed `codex --full-auto` flag in newer Codex releases.
- A codex sandbox user without access to `bd.exe`.

Run `orch doctor` (and `orch doctor --gate`) first; if it keeps failing, use WSL2.

## Security assumptions

Read this before you run `orch` on a workspace. The full threat model is in [docs/security/threat-model.md](docs/security/threat-model.md). Security agents accept only low risks themselves (likelihood and impact both 2 or less), and every other acceptance is a human decision recorded in the [risk register](docs/security/risk-register.md).

- **A ticket's gate command runs as a shell command.** The gate command is the ticket's Beads metadata key `test`, else the first `TEST:` line of its description ([ADR-0082](docs/adr/0082-gate-command-field.md), Decision 8). The acceptance gate runs it with the configured gate shell (`[general] gate_shell`, default `bash -lc`) in the ticket's worktree, with your user's rights and the dispatcher's environment. Planner agents write these commands, and `orch` (from checked input), humans with `bd` and agents on tickets other than their run's ticket can set them, so an agent-written ticket can run any command. This is an **accepted risk**: the gate is a shell command by design. Use the strongest model for planning and read the gate commands of new tickets.
- **Run the dispatcher in a container or VM with only the workspace mounted.** Agents run headless with their Bash tool and can do anything your user can. `orch` keeps them out of the dispatcher (scrubbed environment, `orch-agent` wrapper), but it is not a sandbox. The container or VM is what limits the damage from a bad gate command, a manipulated agent or a tampered test fake. Do not mount your home directory, SSH keys or push credentials into it. A repo with `review_requests` needs git credentials for its remote and a provider token: scope them to the review project only, with no push rights to base branches where the host allows it.
- **Keep `[workspace] root` relative** (the default `".."`). An agent in a worktree of the system repo sees a copy of `orch.toml`. With a relative `root`, that copy resolves inside `.orch-worktrees/` and cannot reach your real repos. An absolute `root` would let it reach them (R-14 in the [risk register](docs/security/risk-register.md)).
- **Keep the workspace on a local filesystem.** The single-instance lock in `.orchestra/` uses OS file locks, and these are not reliable on network shares such as NFS or SMB (R-4).

## Documentation

- [Documentation site](https://tommylehmann.github.io/beads-orch/): the same pages built with Sphinx; [docs/index.md](docs/index.md) is the entry point in the repository
- [docs/architecture.md](docs/architecture.md): how it works (flow, modules, state, security model)
- [docs/specs.md](docs/specs.md): OpenSpec or Spec Kit for specification and design, orch for everything after (including delta plans and archiving)
- [docs/extending.md](docs/extending.md): new roles, custom prompts, plugin kinds and hooks, and developing `orch` with `orch`
- [docs/development.md](docs/development.md): an optional dev container for working on beads-orch (the maintainer's setup)
- [AGENTS.md](AGENTS.md) and [CONTRIBUTING.md](CONTRIBUTING.md): rules for changing this repo
