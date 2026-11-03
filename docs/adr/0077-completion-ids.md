# ADR-0077: Shell completion through argcomplete, with a completion per argument

Status: Accepted · Date: 2026-10-30 · Candidate `beads-orch-3ra6` · Spec `openspec/changes/completion-ids` · Amends ADR-0035 (argcomplete is the second optional extra, `completion`; `cli.py` is its only importing module), ADR-0004 through ADR-0035 (Decision 1: optional runtime extras), ADR-0023 Decisions 6 and 10 (completion through argcomplete, no `orch __complete`, one cache file per `bd`-backed kind) and ADR-0068 (three static argcomplete loaders replace the `eval` loader; Decision 3 is kept) · Builds on ADR-0044 Decision 5 (functional rules go to OpenSpec specs)

## Context

- **Most id and name arguments complete file names.** User report 2026-10-30 on orch 0.44.0 (`beads-orch-3ra6`): `orch logs <Tab>` and `orch answer <Tab>` with no open question list `docs/*.md`. The parser has 68 value-taking arguments (counted from `build_parser()` on 2026-10-30, the top-level `--config` included, hidden commands left out). `COMPLETE_KINDS` gives 9 of them a value kind. Every other argument falls back to file names, because the script ends with `complete -o default -F _orch orch`. That fallback also applies when a value kind returns nothing.
- **Nested actions complete only their names.** `templates/completion.bash` finds the first subcommand word and completes that subcommand's words. For `orch decisions accept`, `orch pipeline skip`, `orch secret rm`, `orch candidates pin` and `orch prompts show`, it offers the action names, but no option or value of the action.
- **Ticket ids are not human friendly.** The user asked on 2026-10-30 that the list shows a ticket's title next to its id, and that only the id is inserted. bash has no native descriptions. The user prefers zsh, and zsh and fish show descriptions natively.
- **The user approved `argcomplete` on 2026-10-30.** It is an optional extra, imported lazily in one function of `cli.py` (ADR-0035's rule for an extra), and it needs a new ADR: this one. argcomplete gives every argparse argument its own completer, walks nested subparsers itself, and ships registration code for bash, zsh (with descriptions) and fish (with descriptions).
- **Measured cost (2026-10-30, devcontainer, median of 7 process starts):** `python -c pass` takes 0.008 s, `python -c "import beads_orch.cli"` takes 0.127 s, and `orch __complete prompts` takes 0.118 s. Today a Tab on a subcommand or option name starts no process; with argcomplete every Tab starts one `orch`. argcomplete's own import time is not measured (it is not installed in the gate venv). No saving is claimed. The requirements bound the `bd` calls per Tab, and the Workflow follow-up measures the Tab time.
- **Code facts the decisions rely on** (`src/beads_orch/cli.py`, `templates/completion.bash`, `secrets.py`, `pyproject.toml`, `completions/bash/orch`, argcomplete 3.6.2's `shell_integration.py` and `finders.py`; 2026-10-30):
  - *The completion today.* `render_bash` fills `templates/completion.bash` from the parser and validates every static word against `^-{0,2}[A-Za-z0-9][A-Za-z0-9_.-]*$`. Dynamic values come from `command orch __complete <kind>`, read line by line, matched literally and added as `printf %q` words (REQ-124). `__complete` loads the config without plugins, catches every error, prints nothing on failure, keeps printable `str` values of at most 200 characters, and caches the `approve` kind for 10 s in `completion-approve.json` (REQ-125, ADR-0023 Decision 6).
  - *The loader (ADR-0068).* `completions/bash/orch` is wheel shared data at `share/bash-completion/completions/orch`. Its only command is `eval -- "$(command orch completion bash 2>/dev/null)"`.
  - *The optional-extra rule (ADR-0035, AGENTS.md).* orch installs and runs without the extra; the extra has an upper bound; exactly one module imports it, lazily, inside a function; its absence gives a message naming the extra. `keyring` was the only extra: `secrets._keyring()` imports it and `secrets.EXTRA_HINT` names it.
  - *argcomplete 3.6.2.* `argcomplete.autocomplete(parser, ...)` returns at once when `_ARGCOMPLETE` is not set. Otherwise it parses `COMP_LINE`, calls the `completer` attribute of the argument under the cursor with `prefix`, `action`, `parser` and `parsed_args`, writes the candidates to file descriptor 8 and ends the process with `os._exit`. A completer may return a `dict` of value → description; zsh (`_describe`) and fish (`_ARGCOMPLETE_DFS`) show descriptions, bash gets the values only. Arguments without a completer use `default_completer` (default `FilesCompleter()`). Nested subparsers are walked natively. For bash, `quote_completions` backslash-escapes ``\();<>|&!`$*``, space, tab, newline and both quotes, but not `{`, `~`, `#`, `[`, `?` or `=`. `shellcode(["orch"], shell=..., complete_arguments=..., argcomplete_script=...)` renders the registration code: bash and zsh share one code that runs `${script:-$1}` (bash) or `${script:-${words[1]}}` (zsh), so without `argcomplete_script` it runs the typed command; fish runs `argcomplete_script` or the executable; the default bash options are `-o nospace -o default -o bashdefault`; the zsh code works both `eval`'d and autoloaded from `fpath` as `_orch` (`#compdef orch`).

Goals: every argument that wants an id or a name completes candidates of that kind, and only path arguments complete files; nested actions complete their options and values; zsh and fish show a ticket's title next to its id and insert only the id, bash inserts ids; completion loads without a profile line in bash, zsh and fish after a normal install with the extra; orch installs and runs without argcomplete. Non-goals: tcsh and PowerShell loaders; a doctor check for the extra or the loaders; completion of `orch-agent`; making `orch` start faster; completion for agent-only arguments (`ask`, `backlog`, `ids`) beyond `none` and the repo kind.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5). The ADDED requirements of `cli-help` have the reserved ids REQ-373 to REQ-378 (class `spec`). The MODIFIED requirements keep REQ-353 and REQ-354. The security requirements REQ-124 and REQ-125 keep their ids and are revised (Decision 9); the security architect revises their text and the threat model in a separate ticket.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-373 | Every value argument declares its completion | cli-help | ADDED |
| REQ-374 | Tickets complete per command and bounded | cli-help | ADDED |
| REQ-375 | zsh and fish show titles and insert ids | cli-help | ADDED |
| REQ-376 | Names complete for every name argument | cli-help | ADDED |
| REQ-377 | Completion is an optional extra | cli-help | ADDED |
| REQ-378 | Help says which tickets completion leaves out | cli-help | ADDED |
| REQ-353 | The wheel ships the completion loaders (bash, zsh, fish) | cli-help | MODIFIED |
| REQ-354 | The loader loads only the installed orch and stays silent | cli-help | MODIFIED |
| REQ-124 | Completion never evaluates a value (revised for argcomplete) | security | revised |
| REQ-125 | Completion reads only local data and `bd list`, bounded and silent (revised) | security | revised |

## Decision

### Decision 1: argcomplete as the optional extra `completion` (REQ-377)

`pyproject.toml` gets `completion = ["argcomplete>=3.5,<4"]` in `[project.optional-dependencies]`, and the same pin in `dev`. `dependencies = []` stays.

`main()` builds the parser, then checks `"_ARGCOMPLETE" in os.environ`, and only then calls `_argcomplete(parser)`, the only function of `beads_orch` that runs `argcomplete.autocomplete`:

- It imports `argcomplete` inside a `try`. On `ImportError` it exits 1 at once and writes nothing; without that early exit the program would go on and run `orch` with no arguments.
- It calls `argcomplete.autocomplete(parser, default_completer=argcomplete.completers.FilesCompleter(), always_complete_options="long", exclude=sorted(HIDDEN_COMMANDS))`. It does not return.

Config, plugins and strategies load only in the normal path after `parse_args`.

`orch completion <shell>` (`shell` in `bash`, `zsh`, `fish`) imports argcomplete inside its command function and prints `argcomplete.shellcode(["orch"], shell=<shell>, complete_arguments=["-o", "nospace"], argcomplete_script="orch")`. Without the extra it prints `shell completion not installed: pip install "beads-orch[completion]"` to stderr and exits 1. Both callers share one module-level constant for that hint, as `secrets.EXTRA_HINT` does for `keyring`. The one-module rule holds: only `cli.py` imports argcomplete, and only inside functions.

Rejected:

- **Keeping the stdlib renderer and adding zsh by hand** (`_describe` code rendered from the parser, the first idea of the user's 2026-10-30 note). Two renderers, two sets of quoting rules and a nested-action walker in shell code. The user then chose argcomplete, which brings all three.
- **The stdlib script as a fallback without the extra.** It would keep `COMPLETE_KINDS`, `render_bash`, `__complete` and their tests next to argcomplete. The user's decision says argcomplete replaces them, and that a missing extra is named instead.
- **A required dependency.** ADR-0004 and ADR-0035 forbid it.

### Decision 2: Every value argument declares one completion kind (REQ-373)

`build_parser()` passes each value-taking argument through a helper `_completes(action, kind)`:

- for a value kind, it sets `action.completer` to that kind's completer function in `cli.py`;
- for `none`, it sets a completer that returns no candidate;
- for `path`, it sets no completer and adds the action to `PATH_ARGUMENTS`; argcomplete's `default_completer` (`FilesCompleter`) serves those arguments.

Completers are plain functions that need no argcomplete import, so `build_parser()` stays importable without the extra. Arguments with `choices` need no kind; argcomplete offers the choices.

- `path`: `--config`, `plan --file`, `plan --spec`, `metrics --csv`, `decisions import PATH`.
- `none`: `plan TEXT`, `run --max`, `ids PREFIX`, `ids --count`, `answer ANSWER`, `answer --note`, `logs --run`, `metrics --since`, `metrics --host`, `pause --for`, `pause --until`, `pause --reason`, `decisions import --only`; the text options of `ask` and `backlog`; `ask --blocks` and `backlog --from`.
- Repo kind: every `--repo`, plus `ask --db` and `backlog --db`.
- Candidate row kind (`candidate-rows`): `candidates accept ITEMS`. It offers the row numbers of the table that `orch candidates` last showed (the stored shown binding, in its order, so the numbers are the ones `accept` applies), each with the row's short action as description, plus `all` when no number is typed yet; numbers already on the line are not offered again, and `01` counts as row 1. It offers nothing without a valid shown table (none, or one from an older ranking, or one whose rows changed) or at autonomy 0, where `accept` refuses everything. A shown empty table offers `all` only.
- Other value kinds: Decisions 3 and the table of REQ-376 (roles, doctor checks, secret names, providers, paused providers, prompt names, change names, pipeline batches and the current step).

The test `test_req373_every_value_argument_declares_completion` walks the parser like `test_cli_help`. It fails when an action that takes a value has no `choices`, no `completer` and is not in `PATH_ARGUMENTS`, and its message names the subcommand path and the option. It also covers the action `retire` that the parallel change `decisions-retire` adds: whichever change merges second marks its arguments.

Rejected:

- **A table like `COMPLETE_KINDS` keyed by (command, dest).** It drifts from the parser, and nested actions need a path key.
- **No mark for free text, relying on an empty default.** A forgotten argument would pass the test silently, and argcomplete's default completes files.

### Decision 3: Ticket candidates per command, bounded to 20 (REQ-374)

`COMPLETE_MAX_TICKETS = 20`. Each ticket kind returns at most that many `id → title` entries, most likely first:

| Argument | Candidates | Order |
|---|---|---|
| `prompts show --ticket` | open tickets with a label starting `role:` | priority, then id |
| `logs TICKET` | tickets with journaled runs, closed ones included (user decision 2026-10-30) | most recent run first |
| `expedite TICKET` | open roots (open tickets without an open parent) that are not expedited | priority, then id |
| `unexpedite TICKET` | expedited tickets (`state.json` `expedited`, kind ticket) | newest mark first |
| `approve IDS` | ready-to-merge tickets (unchanged source) | as today |
| `answer QID` | open questions, described by their question text | as today |
| `candidates pin NAMES` | open tickets labelled `openspec-candidate` | priority, then id |
| `decisions accept IDS` | decision records of the repo that are not registered | id |

- When the line already holds `--repo <db>` (`parsed_args.repo`) and `<db>` is a configured repo, only that repo's tickets are offered.
- `logs` reads its ids from the run journal (`journal.read`), so it needs no `bd` call for the ids. The titles come from one `bd list --all` call per repo that has an offered id; when that call fails, the ids are offered without titles.
- `approve` keeps today's 1000-id cap on its cache and offers at most `COMPLETE_MAX_TICKETS` entries.
- The `--help` of `prompts show`, `expedite`, `unexpedite`, `approve`, `candidates pin` and `decisions accept` says which tickets are offered and that tickets left out (closed ones and those beyond the bound, where the command accepts them) still work when typed; `logs --help` says that only tickets with journaled runs are offered (REQ-378).

Rejected:

- **All open tickets everywhere.** In this repo that is hundreds of ids. The user asked for the likely ones, bounded.
- **No closed tickets for `logs`.** The user decided that logs of a just-closed ticket are a common need.

### Decision 4: Descriptions are cleaned titles; only the id is inserted (REQ-375)

- A completer returns a `dict` of id → description. argcomplete inserts the key and shows the value in zsh and fish. bash gets the keys only, so bash needs no display trick (user decision 2026-10-30).
- `_complete_title(text: str) -> str` cleans a description: newlines and tabs become spaces, every other non-printable character is dropped, runs of spaces become one, and the text is cut to 80 characters with `…`. The fish separator (tab) and argcomplete's separator (`\v`) can therefore never appear in it.
- A description that is empty after cleaning is left out; the id is still offered.
- The 80-character cut replaces "cut to the terminal width": neither bash nor zsh exports `COLUMNS` to the completer.

Rejected: **Cobra-style padded display strings in bash** (the user's first note). The user's later decision drops titles for bash.

### Decision 5: Values are validated words (REQ-124 (b), REQ-125 (b))

Every value a completer returns, from every source and every cache, must match `^[A-Za-z0-9][A-Za-z0-9_.-]{0,199}$` (`COMPLETE_WORD_RE`); other values are dropped. This is stricter than today's "printable, at most 200 characters" and makes argcomplete's partial escaping irrelevant: a value has no character any shell treats specially. Today's sources fit the rule: ticket and question ids; repo, provider, check (`doctor.NAME_RE`), secret (`secrets.NAME_RE`), role, step and batch names; prompt file names; change names (ADR-0021). A value with other characters can still be typed.

Rejected: **relying on argcomplete's quoting.** It escapes neither `{`, `~`, `#` nor `[`, and a forged id like `x{a,b}` or `~root` would expand when the line runs (the DR22 threat).

### Decision 6: Bounded `bd` calls through a cache per kind (REQ-125 (d))

A completer that needs `bd` makes at most one `bd list` call per configured repo, and only `list` (with `--all` only for the `logs` titles). Its result goes into `<data_dir>/completion-<kind>.json`, under the rules of today's `completion-approve.json` (ADR-0023 Decision 6):

- used only when `v`, `config` and `time` (within 10 s) match;
- read only as a regular file of at most 1 MiB, opened with `O_NOFOLLOW`;
- written only into an existing data directory, through `O_EXCL` and `os.replace`;
- every `OSError` is ignored.

The `approve` kind keeps its file name `completion-approve.json`. Kinds that read only local files (questions, journal, state, config, prompts, change folders) use no cache.

Rejected: **one shared cache of `bd list` output for all kinds.** Its entries would be large, and a forged entry would reach every kind.

### Decision 7: Static argcomplete loaders for bash, zsh and fish (REQ-353, REQ-354)

The repo files are rendered by `argcomplete.shellcode` with `argcomplete_script="orch"` and `complete_arguments=["-o", "nospace"]`, and checked in:

- `completions/bash/orch` → `share/bash-completion/completions/orch` (ADR-0068 path, content replaced);
- `completions/zsh/_orch` → `share/zsh/site-functions/_orch` (the bash/zsh code, which starts with `#compdef orch`);
- `completions/fish/orch.fish` → `share/fish/vendor_completions.d/orch.fish`.

Each file starts with a comment that names ADR-0077 and says how to regenerate it (`orch completion <shell>`). A unit test checks that each file, without its comment header, equals the `orch completion <shell>` output; that test needs argcomplete, which the `dev` extra provides.

The loaders run no program when sourced. On Tab they run `orch` from `$PATH`, never a typed path (`argcomplete_script="orch"`), which keeps ADR-0068 Decision 3. `-o default` and `-o bashdefault` are dropped, so bash never falls back to file names. `source <(orch completion bash)` keeps working.

Rejected:

- **Keeping the bash loader as `eval -- "$(command orch completion bash 2>/dev/null)"`.** It works, but it starts `orch` once per shell, and zsh and fish need static files anyway. The user asked for the three static loaders.
- **The default `register-python-argcomplete orch` output.** It runs the typed command (`$1`), which ADR-0068 Decision 3 rejects.

### Decision 8: Silent without the extra on Tab, loud in `orch completion` (REQ-377)

- On Tab without argcomplete, `orch` exits 1 and writes nothing. argcomplete's bash code then unsets `COMPREPLY`; zsh and fish show nothing.
- `orch completion <shell>` names the extra.
- The README section "Shell completion" says that completion needs `beads-orch[completion]`, and the `changed` fragment says that completion needs the extra from this release on.

Rejected: **writing the hint to file descriptor 9** (the terminal's stderr in argcomplete's bash code) on Tab. It would print in the middle of the command line, and ADR-0023 Decision 6 keeps completion silent on errors.

### Decision 9: REQ-124 and REQ-125 are revised, not dropped

The threat model's controls move to the new mechanism with the same strength; the ids stay.

- REQ-124: (a) the loaders and the `orch completion` output contain no `eval` of a value and run only `orch`; (b) every value is a validated word (Decision 5); (c) every static parser word (subcommands, options, choices) matches today's word pattern, checked by a unit test over `build_parser()`; (d) hidden commands are excluded from completion.
- REQ-125: (a) and (e) no plugin is loaded and only `bd list` runs; (b) values pass the word rule and descriptions pass `_complete_title`, from every source and every cache; (c) every completer catches `Exception` and `SystemExit` and returns nothing on error, and the process writes nothing to stderr; (d) the cache rules of Decision 6.

Every existing `test_req124_*` and `test_req125_*` case is kept, rewritten against the completers or argcomplete. None is dropped without a replacement that proves the same clause.

### Invariants

- **No required runtime dependency (ADR-0004, ADR-0035).** `dependencies = []` stays. argcomplete is the second optional extra and meets all four conditions (Decision 1). This ADR amends ADR-0035's "keyring is the only extra"; a third extra still needs a new ADR.
- **Agent output and ticket text never become code.** Ticket ids, titles and question text are only offered as candidates (Decisions 4 and 5). The loaders evaluate no value.
- **No `shell=True`.** Completers call `bd` through `beads.bd` with fixed argument lists.
- **No push, no branch move, hooks never stop the loop.** Untouched. Completion fires no hook event.
- **Agent-run refusals.** Unchanged. `orch completion` loads no config. The completers load it without plugins, as `__complete` does today, and only read; they never reach a command function, so no refusal applies to them.
- **Completion reads only local files and `bd list`,** loads no plugin, never evaluates a value, and is silent on every error.

## Implementation guidance

The tasks of `openspec/changes/completion-ids/tasks.md` (2–6) cut this into tickets; each names its tests. Tasks that import argcomplete depend on task 2.1 (the human installs argcomplete into the gate venv).

- `pyproject.toml`: extra `completion = ["argcomplete>=3.5,<4"]`, the same pin in `dev`, `dependencies = []`; `[tool.hatch.build.targets.wheel.shared-data]` maps the three loader files (Decision 7).
- `src/beads_orch/cli.py`:
  - `COMPLETION_EXTRA_HINT = 'shell completion not installed: pip install "beads-orch[completion]"'`.
  - `_argcomplete(parser: argparse.ArgumentParser) -> NoReturn` (the only `autocomplete` call; `sys.exit(1)` on `ImportError`), called from `main()` between `build_parser()` and `parse_args` when `"_ARGCOMPLETE" in os.environ`.
  - `cmd_completion(a, cfg) -> int` for `bash`, `zsh`, `fish` (Decision 1; exit 1 with the hint).
  - `_completes(action: argparse.Action, kind: str) -> argparse.Action`; `PATH_ARGUMENTS: set[argparse.Action]`.
  - Completers with argcomplete's keyword signature `(prefix: str, action: argparse.Action, parser: argparse.ArgumentParser, parsed_args: argparse.Namespace, **kw: object) -> dict[str, str]`, one per kind of Decisions 2 and 3; each catches `Exception` and `SystemExit` and returns `{}`.
  - `COMPLETE_MAX_TICKETS = 20`; `COMPLETE_WORD_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,199}$")`; `_complete_title(text: str) -> str`.
  - Cache helpers `_complete_cache_read(cfg, kind: str) -> list | None` and `_complete_cache_write(cfg, kind: str, rows: list) -> None` (Decision 6), generalising today's `approve` cache.
  - Help texts of REQ-378.
  - Removed: `COMPLETE_KINDS`, `render_bash`, `cmd_complete` and `__complete` from `HIDDEN_COMMANDS`; `src/beads_orch/templates/completion.bash`.
- `completions/bash/orch` (rewritten), `completions/zsh/_orch` and `completions/fish/orch.fish` (new), each with the ADR-0077 comment header.
- `.devcontainer/post-create.sh`: the pipx install takes the extra.
- Tests, offline: `tests/unit` (the REQ-373 declaration test, word and title cleaners, extra handling with argcomplete hidden, static-word test of REQ-124 (c), loader texts, build mapping; completers in process through `argcomplete.CompletionFinder`); `tests/integration/test_completion.py` rewritten around a helper `tab(ws, line, shell="bash")` that runs `python -m beads_orch` with `_ARGCOMPLETE=1`, `COMP_LINE`, `COMP_POINT`, `_ARGCOMPLETE_SHELL`, `ARGCOMPLETE_USE_TEMPFILES=1` and `_ARGCOMPLETE_STDOUT_FILENAME`; bash cases use a stand-in `orch`. No e2e test (no loop behaviour changes); `tests/fakes/` is unchanged.
- Docs: `README.md` "Shell completion", `docs/development.md`, `docs/architecture.md`, the generated CLI reference, `docs/security/threat-model.md` and `docs/security/security-requirements.md` (REQ-124/REQ-125, security-architect ticket), `changelog.d/+completion-ids.added.md` and `changelog.d/+completion-ids.changed.md`.

## Consequences and risks

- **Contract.** Not BREAKING for `orch.toml`, `state.json` or the result file. No new `orch.toml` key, state field, result-file field, journal field, hook event, kind, label, placeholder or doctor check. `dependencies = []` stays.
  - Added: the optional extra `completion`; the shells `zsh` and `fish` of `orch completion`; the wheel data files `share/zsh/site-functions/_orch` and `share/fish/vendor_completions.d/orch.fish`; the cache files `completion-<kind>.json` in the data directory.
  - Removed: the hidden command `orch __complete` (internal: only the completion script called it).
  - Changed: without the extra `completion`, Tab offers nothing (since 0.44.0 it completed subcommands and options); an existing `source <(orch completion bash)` profile line loads argcomplete's code, and without the extra loads nothing.
- **Amended ADRs.** ADR-0035 and, through it, ADR-0004 Decision 1: argcomplete is the second optional extra, `cli.py` its only importing module. ADR-0023 Decision 6 (completion through argcomplete; no `__complete`; a cache per kind) and Decision 10 (completion writes only its per-kind cache files). ADR-0068: the `eval` loader is replaced by three static argcomplete loaders; Decision 3 (run the `orch` of `$PATH`, never the typed path) is kept.
- **Security.** REQ-124 and REQ-125 are revised for the new mechanism (Decision 9); the security architect updates their text and the threat model in a separate ticket.
- **Risks and trade-offs.**

  | Risk | Mitigation |
  |---|---|
  | Users without the extra lose completion they had in 0.44.0. | The `changed` fragment and the README say so; `.devcontainer/post-create.sh` installs the extra. |
  | Every Tab starts `orch` (0.127 s of import, plus argcomplete's unmeasured import). | `bd` calls are bounded and cached (Decision 6). The Workflow follow-up measures the Tab time; a slimmer completion import path is ticketed only if the user finds it too slow. |
  | zsh's default `fpath` holds `share/zsh/site-functions` only for some prefixes (e.g. `/usr/local/share` on Debian), not for a pipx venv; fish reads `vendor_completions.d` from `$XDG_DATA_DIRS` and its own data directory. | The manual lines `eval "$(orch completion zsh)"` and `orch completion fish \| source` stay documented. The Workflow follow-up checks the devcontainer. |
  | argcomplete's generated code changes within 3.x. | The loader test compares the checked-in files with the installed argcomplete's output and fails until they are regenerated; the upper bound `<4` limits the drift. |
  | The gate venv lacks argcomplete. | Task 2.1 asks the human to install it; tasks that import argcomplete depend on it. |
  | An 80-character title wraps in a narrow zsh list. | The Workflow follow-up looks at it. |

## Migration

1. Install the extra: `pipx install "beads-orch[completion]"` or `pip install "beads-orch[completion]"`.
2. A profile line `source <(orch completion bash)` keeps working and loads argcomplete's code; zsh and fish users without an autoloaded loader add `eval "$(orch completion zsh)"` or `orch completion fish | source`.
3. Rollback: revert the change. The old bash loader and `__complete` come back with the old release.
