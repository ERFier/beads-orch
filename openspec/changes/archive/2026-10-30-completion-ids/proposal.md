# Proposal

## Why

- **Most id and name arguments complete file names.** User report 2026-10-30 on orch 0.44.0 (`beads-orch-3ra6`): `orch logs <Tab>` and `orch answer <Tab>` with no open question list `docs/*.md`. The parser has 68 value-taking arguments (counted from `build_parser()` on 2026-10-30, the top-level `--config` included, hidden commands left out). `COMPLETE_KINDS` gives 9 of them a value kind. Every other argument falls back to file names, because the script ends with `complete -o default -F _orch orch`. That fallback also applies when a value kind returns nothing.
- **Nested actions complete only their names.** `templates/completion.bash` finds the first subcommand word and completes that subcommand's words. For `orch decisions accept`, `orch pipeline skip`, `orch secret rm`, `orch candidates pin` and `orch prompts show`, it offers the action names, but no option or value of the action.
- **Ticket ids are not human friendly.** The user asked on 2026-10-30 that the list shows a ticket's title next to its id, and that only the id is inserted. bash has no native descriptions. The user prefers zsh, and zsh and fish show descriptions natively.
- **The user approved `argcomplete` on 2026-10-30.** It is an optional extra, imported lazily in one function of `cli.py` (ADR-0035's rule for an extra), and it needs a new ADR. argcomplete gives every argparse argument its own completer, walks nested subparsers itself, and ships registration code for bash, zsh (with descriptions) and fish (with descriptions).
- **Measured cost (2026-10-30, devcontainer, median of 7 process starts):** `python -c pass` takes 0.008 s, and `python -c "import beads_orch.cli"` takes 0.127 s. `orch __complete prompts` takes 0.118 s. Today, a Tab on a subcommand or option name starts no process. With argcomplete, every Tab starts one `orch`. The time argcomplete's own import adds is not measured: argcomplete is not installed in the gate venv. The change claims no saving. Its requirements bound the `bd` calls per Tab, and the Workflow follow-up measures the Tab time.

This change takes the candidate `beads-orch-3ra6`.

Candidates: beads-orch-3ra6

## What Changes

- **Completion runs through argcomplete (optional extra `completion`).** `pyproject.toml` gets the extra `completion = ["argcomplete>=3.5,<4"]`. The `dev` extra gets the same pin.
  - `main()` checks for the variable `_ARGCOMPLETE` before anything else. Only then does it call the one function that imports argcomplete. Without the extra, that function exits 1 at once and writes nothing.
  - `orch completion bash|zsh|fish` prints argcomplete's registration code for `orch`. Without the extra, it exits 1 and names the extra: `pip install "beads-orch[completion]"`.
  - `COMPLETE_KINDS`, `render_bash`, `templates/completion.bash` and the hidden command `orch __complete` are removed.
- **Every value argument declares how it completes.** Each value-taking argument gets a completion kind:
  - `path`: files, for `--config`, `plan --file`, `plan --spec`, `metrics --csv` and `decisions import PATH`;
  - `none`: free text and numbers;
  - or a value kind.
  A unit test fails when an argument has none and names the subcommand and the option, as `test_cli_help` does for help texts. No argument other than a `path` one completes file names.
- **Value kinds:** tickets per command (bounded to 20), open questions, ready-to-merge tickets, repos (every `--repo` and `--db`), roles, doctor checks, secret names, providers, paused providers, prompt names, change names, pipeline batches and the current step, decision records that are not registered, and candidate ids.
- **Tickets per command:**
  - `prompts show --ticket`: open tickets with a `role:` label;
  - `logs`: tickets with journaled runs, closed ones included, most recent run first;
  - `expedite`: open roots;
  - `unexpedite`: expedited tickets;
  - `approve`: ready-to-merge tickets;
  - `answer`: open questions.
  A `--repo` already typed on the line narrows the tickets to that repo.
- **Titles shown, ids inserted.** zsh and fish show `id -- title` (for a question, its text) and insert the id. bash shows ids only. Titles are untrusted text: control characters and newlines are removed, and a title is cut to 80 characters.
- **Commands say what completion leaves out.** The `--help` of `prompts show`, `expedite`, `unexpedite`, `approve`, `candidates pin` and `decisions accept` says which tickets are offered. It also says that tickets left out, closed ones and those cut by the bound, still work when typed, where the command accepts them. `logs --help` says that only tickets with runs are offered.
- **Static loaders for three shells in the wheel.** The bash loader `completions/bash/orch` (ADR-0068) becomes argcomplete's static registration code. Two new files join it: `completions/zsh/_orch` and `completions/fish/orch.fish`. `shared-data` maps them to `share/zsh/site-functions/_orch` and `share/fish/vendor_completions.d/orch.fish`.
  - Every loader runs the `orch` of `$PATH`, never a typed path (ADR-0068 Decision 3 stays).
  - A loader runs nothing when it is sourced.
  - No loader falls back to file names.
- **Bounded `bd` calls.** A completion makes at most one `bd list` call per configured repo, through one cache file per `bd`-backed kind in the data directory. The cache keeps ADR-0023's rules for the `approve` cache (10 s, per config, regular file, at most 1 MiB, `O_EXCL` and `os.replace`).
- **Docs:**
  - ADR-0077, amending ADR-0004/ADR-0035 (the second optional extra), ADR-0023 (Decisions 6 and 10) and ADR-0068;
  - the revised security requirements REQ-124 and REQ-125;
  - `README.md` "Shell completion", `docs/development.md`, `docs/architecture.md` and the generated CLI reference;
  - the changelog fragments `added` and `changed`.

New: the optional extra `completion`, the shells `zsh` and `fish` of `orch completion`, the wheel data files `share/zsh/site-functions/_orch` and `share/fish/vendor_completions.d/orch.fish`, and the cache files `completion-<kind>.json` in the data directory.

Removed: the hidden command `orch __complete`. It is internal: only the completion script called it.

Changed (not BREAKING for `orch.toml`, `state.json` or the result file):
- Without the extra `completion`, `orch <Tab>` completes nothing. Since 0.44.0, it completed subcommands and options. The changelog says so in a `changed` fragment, and the README names the extra.
- An existing `source <(orch completion bash)` profile line loads the new code. Without the extra, that line loads nothing.

No new `orch.toml` key, state field, result-file field, journal field, hook event, kind, label or doctor check. `dependencies = []` stays.

Out of scope:
- Shells for which no orch install has a standard autoload directory: tcsh and PowerShell. argcomplete supports them, but orch ships no loader for them.
- An `orch doctor` check that reports a missing extra or a loader that the shell does not find.
- Completion for `orch-agent`. Agents do not press Tab.
- Completion for arguments that only agents use (`ask`, `backlog`, `ids`) beyond `none` and the repo kind.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `cli-help`:
  - "Bash completion" and "Completion of local values" (modified): argcomplete, nested actions, no file fallback, the new value kinds;
  - REQ-353 and REQ-354 (modified): three static loaders that run only the `orch` of `$PATH`;
  - REQ-373: every value argument declares its completion;
  - REQ-374: tickets per command (decision records and candidates included), bounded;
  - REQ-375: titles shown and ids inserted in zsh and fish;
  - REQ-376: names for repos, roles, checks, secrets, batches and the current step;
  - REQ-377: completion is an optional extra;
  - REQ-378: help says which tickets completion leaves out.

## Impact

- **Code:**
  - `cli.py`: completer functions per kind, a `completion` attribute on every value argument, the lazily importing function, `cmd_completion` for three shells, and the help texts;
  - the cache helpers for each kind;
  - removal of `COMPLETE_KINDS`, `render_bash`, `cmd_complete`, `templates/completion.bash` and `HIDDEN_COMMANDS`' only member.
- **Build:** `pyproject.toml` (extras `completion` and `dev`, `shared-data`), `completions/bash/orch` (rewritten), `completions/zsh/_orch` and `completions/fish/orch.fish` (new), `.devcontainer/post-create.sh` (the pipx install takes the extra).
- **Tests:** offline.
  - `tests/unit`: completers (in process, through `argcomplete.CompletionFinder`), the coverage test, the loader texts and the build mapping.
  - `tests/integration/test_completion.py`: rewritten for argcomplete. Every REQ-124/REQ-125 case is kept against the new mechanism. bash cases use a stand-in `orch`.
  - No e2e test. `tests/fakes/` is unchanged.
- **Gate venv:** argcomplete must be installed in `~/.venvs/beads-orch-gate` before the tests that import it run. Task 2.1 asks the human for that.
- **Docs:** ADR-0077, ADR-0004, ADR-0023, ADR-0035, ADR-0068 status lines, `docs/decisions.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `README.md`, `docs/development.md`, `docs/architecture.md`, `docs/reference/` (generated), `changelog.d/+completion-ids.added.md`, `changelog.d/+completion-ids.changed.md`.
- **Invariants:**
  - Untouched: pushes, merges, branch moves and hooks.
  - Completion still reads only local files and `bd list`, loads no plugin, never evaluates a value, and is silent on every error.
