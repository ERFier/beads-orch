# Design

## Context

The decisions rely on these facts (`src/beads_orch/cli.py`, `src/beads_orch/templates/completion.bash`, `src/beads_orch/secrets.py`, `pyproject.toml`, `completions/bash/orch`, argcomplete 3.6.2's `shell_integration.py` and `finders.py`; ADR-0004, ADR-0023, ADR-0035, ADR-0068; 2026-10-30):

- **The completion today.**
  - `render_bash` fills `templates/completion.bash` from the parser. It validates every static word against `^-{0,2}[A-Za-z0-9][A-Za-z0-9_.-]*$`.
  - The script finds the first subcommand word and completes that subcommand's options, choices and one positional kind from `COMPLETE_KINDS` (9 entries). It does not complete the arguments of nested actions.
  - Dynamic values come from `command orch __complete <kind>`. They are read line by line, matched literally, and added as `printf %q` words (REQ-124).
  - `__complete` loads the config without plugins, catches every error and prints nothing on failure. It filters values to printable `str` of at most 200 characters, and it caches the `approve` kind for 10 s in `completion-approve.json` (REQ-125).
  - The script registers with `complete -o default`, so every slot without values completes file names.
- **The loader (ADR-0068).** `completions/bash/orch` is wheel shared data at `share/bash-completion/completions/orch`. Its only command is `eval -- "$(command orch completion bash 2>/dev/null)"`.
- **The optional-extra rule (ADR-0035, AGENTS.md).** An optional runtime extra must meet four conditions:
  - orch installs and runs without it;
  - the extra has an upper bound;
  - exactly one module imports it, lazily, inside a function;
  - its absence gives a message naming the extra.
  `keyring` is the only extra today: `secrets._keyring()` imports it and `EXTRA_HINT` names it. Another extra needs a new ADR.
- **argcomplete 3.6.2.**
  - `argcomplete.autocomplete(parser, ...)` returns at once when `_ARGCOMPLETE` is not set. Otherwise it parses `COMP_LINE` with the given parser, calls the `completer` attribute of the argument under the cursor with `prefix`, `action`, `parser` and `parsed_args`, writes the candidates to file descriptor 8 and ends the process with `os._exit`.
  - A completer may return a `dict` of value → description. zsh (`_describe`) and fish (`_ARGCOMPLETE_DFS`) show the descriptions. bash gets the values only.
  - Arguments without a completer use `default_completer`, which defaults to `FilesCompleter()`.
  - Nested subparsers are walked natively.
  - For bash, `quote_completions` backslash-escapes `\();<>|&!`$*`, space, tab, newline and both quotes. It does not escape `{`, `~`, `#`, `[`, `?` or `=`.
  - `shellcode(["orch"], shell=..., complete_arguments=..., argcomplete_script=...)` renders the registration code:
    - bash and zsh share one code. It runs `${script:-$1}` (bash) or `${script:-${words[1]}}` (zsh), so without `argcomplete_script` it runs the typed command.
    - fish runs `argcomplete_script` or the executable.
    - The default bash options are `-o nospace -o default -o bashdefault`.
    - The zsh code works both when `eval`'d and when autoloaded from `fpath` as `_orch` (`#compdef orch`).
- **Measured cost** (proposal Why): one `orch` process start costs 0.127 s for the import of `beads_orch.cli`. argcomplete's own import is not measured.

Goals:
- Every argument that wants an id or a name completes candidates of that kind, and only path arguments complete files.
- Nested actions complete their options and values.
- zsh and fish show a ticket's title next to its id and insert only the id. bash inserts ids.
- Completion loads without a profile line in bash, zsh and fish after a normal install with the extra.
- orch installs and runs without argcomplete.

Non-goals:
- tcsh and PowerShell loaders.
- A doctor check for the extra or the loaders.
- Completion of `orch-agent`.
- Making `orch` start faster.

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. The ADDED requirements get the reserved ids REQ-373..REQ-378 (`orch-agent ids REQ-`), each with class `spec` in the threat model's Requirement index. The MODIFIED requirements keep their ids, REQ-353 and REQ-354. The security requirements REQ-124 and REQ-125 keep their ids and are revised for the new mechanism (Decision 9). The ADR number ADR-0077 is reserved.

| ID | Requirement | Capability |
|---|---|---|
| REQ-373 | Every value argument declares its completion | cli-help |
| REQ-374 | Tickets complete per command and bounded | cli-help |
| REQ-375 | zsh and fish show titles and insert ids | cli-help |
| REQ-376 | Names complete for every name argument | cli-help |
| REQ-377 | Completion is an optional extra | cli-help |
| REQ-378 | Help says which tickets completion leaves out | cli-help |

## Decisions

### Decision 1: argcomplete as the optional extra `completion`

`pyproject.toml` gets `completion = ["argcomplete>=3.5,<4"]` in `[project.optional-dependencies]`, and the same pin in `dev`. `dependencies = []` stays.

`main()` first checks `"_ARGCOMPLETE" in os.environ`. Only then does it call `_argcomplete(parser)`, the only function of `beads_orch` that imports argcomplete:
- It imports `argcomplete` inside a `try`. On `ImportError`, it exits 1 at once and writes nothing. Without that early exit, the program would go on and run `orch` with no arguments.
- It calls `argcomplete.autocomplete(parser, default_completer=argcomplete.completers.FilesCompleter(), always_complete_options="long", exclude=...)`. `exclude` lists the hidden commands. It does not return.

`main()` builds the parser first, then checks `_ARGCOMPLETE`, then parses. Config, plugins and strategies load only in the normal path after `parse_args`.

`orch completion <shell>` (`shell` in `bash`, `zsh` and `fish`) also imports argcomplete through one function. It prints `argcomplete.shellcode(["orch"], shell=<shell>, complete_arguments=["-o", "nospace"], argcomplete_script="orch")`. Without the extra, it prints `shell completion not installed: pip install "beads-orch[completion]"` to stderr and exits 1. Both callers share one module-level constant for that hint, as `secrets.EXTRA_HINT` does for `keyring`. The one-module rule holds: only `cli.py` imports argcomplete, and only inside functions.

*Rejected:*
- **Keeping the stdlib renderer and adding zsh by hand** (`_describe` code rendered from the parser, the first idea of the user's 2026-10-30 note). That means two renderers, two sets of quoting rules and a nested-action walker in shell code. The user then chose argcomplete, which brings all three.
- **The stdlib script as a fallback without the extra.** It would keep `COMPLETE_KINDS`, `render_bash`, `__complete` and their tests next to argcomplete. The user's decision says argcomplete replaces them, and that a missing extra is named instead.
- **A required dependency.** ADR-0004 and ADR-0035 forbid it.

### Decision 2: Every value argument declares one completion kind

`build_parser()` passes each value-taking argument through a helper `_completes(action, kind)`:
- for a value kind, it sets `action.completer` to the kind's completer function of `cli.py`;
- for `none`, it sets a completer that returns no candidate;
- for `path`, it sets no completer and adds the action to `PATH_ARGUMENTS`. argcomplete's `default_completer` (`FilesCompleter`) serves those arguments.

The completers are plain functions. They need no argcomplete import, so `build_parser()` stays importable without the extra. Arguments with `choices` need no kind, because argcomplete offers the choices.

The `path` arguments are `--config`, `plan --file`, `plan --spec`, `metrics --csv` and `decisions import PATH`.

The `none` arguments are:
- free text and numbers: `plan TEXT`, `run --max`, `ids PREFIX`, `ids --count`, `answer ANSWER`, `answer --note`, `logs --run`, `metrics --since`, `metrics --host`, `pause --for`, `pause --until`, `pause --reason`, `candidates accept ITEMS`, `decisions import --only`;
- the text options of `ask` and `backlog`;
- `ask --blocks` and `backlog --from`.

`ask --db` and `backlog --db` use the repo kind.

The test `test_req373_every_value_argument_declares_completion` walks the parser like `test_cli_help`. It fails when an action that takes a value has no `choices`, no `completer` and is not in `PATH_ARGUMENTS`, and its message names the subcommand path and the option. That test also covers the action `retire` that the parallel change `decisions-retire` adds: whichever change merges second marks its arguments.

*Rejected:*
- **A table like `COMPLETE_KINDS` keyed by (command, dest).** It drifts from the parser, and nested actions need a path key.
- **No mark for free text, relying on an empty default.** A forgotten argument would then pass the test silently, and argcomplete's default completes files.

### Decision 3: Ticket candidates per command, bounded to 20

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

- When the line already holds `--repo <db>` (argcomplete's `parsed_args.repo`) and `<db>` is a configured repo, only that repo's tickets are offered.
- `logs` reads its ids from the run journal (`journal.read`), so it needs no `bd` call for the ids. The titles come from one `bd list --all` call per repo that has an offered id. When that call fails, the ids are offered without titles.
- The completer for `approve` keeps today's 1000-id cap on its cache. It offers at most `COMPLETE_MAX_TICKETS` entries.

*Rejected:*
- **All open tickets everywhere.** In this repo that is hundreds of ids. The user asked for the likely ones, bounded.
- **No closed tickets for `logs`.** The user decided that logs of a just-closed ticket are a common need.

### Decision 4: Descriptions are cleaned titles; only the id is inserted

- A completer returns a `dict` of id → description. argcomplete inserts the key and shows the value in zsh and fish. bash gets the keys only, so bash needs no display trick (user decision 2026-10-30).
- A description is cleaned by `_complete_title`: newlines and tabs become spaces, every other non-printable character is dropped, runs of spaces become one, and the text is cut to 80 characters with `…`. The fish separator (tab) and argcomplete's separator (`\v`) can therefore never appear in it.
- A description that is empty after cleaning is left out, and the id is still offered.
- The 80-character cut replaces "cut to the terminal width". The completer cannot know the width, because neither bash nor zsh exports `COLUMNS` to it.

*Rejected:* Cobra-style padded display strings in bash (the user's first note). The user's later decision drops titles for bash.

### Decision 5: Values are validated words

Every value a completer returns, from every source and every cache, must match `^[A-Za-z0-9][A-Za-z0-9_.-]{0,199}$`. Other values are dropped. This is stricter than today's "printable, at most 200 characters". It makes argcomplete's partial escaping irrelevant: a value has no character any shell treats specially. Today's sources fit the rule:
- ticket and question ids;
- repo, provider, check (`doctor.NAME_RE`), secret (`secrets.NAME_RE`), role, step and batch names;
- prompt file names;
- change names (ADR-0021).

A value with other characters can still be typed.

*Rejected:* relying on argcomplete's quoting. It escapes neither `{`, `~`, `#` nor `[`, and a forged id like `x{a,b}` or `~root` would expand when the line runs (the DR22 threat).

### Decision 6: Bounded `bd` calls through a cache per kind

A completer that needs `bd` makes at most one `bd list` call per configured repo, and only `list` (with `--all` only for `logs` titles). Its result goes into `<data_dir>/completion-<kind>.json`. That file follows the rules of today's `completion-approve.json` (ADR-0023 D6, REQ-125 (d)):
- it is used only when `v`, `config` and `time` (within 10 s) match;
- it is read only as a regular file of at most 1 MiB, opened with `O_NOFOLLOW`;
- it is written only into an existing data directory, through `O_EXCL` and `os.replace`;
- every `OSError` is ignored.

The `approve` kind keeps its file name `completion-approve.json`. Kinds that read only local files (questions, journal, state, config, prompts, change folders) use no cache.

*Rejected:* one shared cache of `bd list` output for all kinds. Its entries would be large, and a forged entry would reach every kind.

### Decision 7: Static argcomplete loaders for bash, zsh and fish

The repo files are rendered by `argcomplete.shellcode` with `argcomplete_script="orch"` and `complete_arguments=["-o", "nospace"]`, and checked in:
- `completions/bash/orch` → `share/bash-completion/completions/orch` (ADR-0068 path, content replaced);
- `completions/zsh/_orch` → `share/zsh/site-functions/_orch` (bash/zsh code, which starts with `#compdef orch`);
- `completions/fish/orch.fish` → `share/fish/vendor_completions.d/orch.fish`.

Each file starts with a comment that names ADR-0077 and says how to regenerate it. A unit test checks that each file, without its comment header, equals the `orch completion <shell>` output. That test needs argcomplete, which the `dev` extra provides.

The loaders run no program when sourced. On Tab, they run `orch` from `$PATH`, never a typed path (`argcomplete_script="orch"`), which keeps ADR-0068 Decision 3. `-o default` and `-o bashdefault` are dropped, so bash never falls back to file names.

*Rejected:*
- **Keeping the bash loader as `eval -- "$(command orch completion bash 2>/dev/null)"`.** It works, but it starts `orch` once per shell, and zsh and fish need static files anyway. The user asked for the three static loaders.
- **The default `register-python-argcomplete orch` output.** It runs the typed command (`$1`), which ADR-0068 Decision 3 rejects.

### Decision 8: Silent without the extra on Tab, and loud in `orch completion`

- On Tab without argcomplete, `orch` exits 1 and writes nothing. argcomplete's bash code then unsets `COMPREPLY`, and zsh and fish show nothing.
- `orch completion <shell>` names the extra.
- The README section "Shell completion" says that completion needs `beads-orch[completion]`, and the `changed` fragment says that completion needs the extra from this release on.

*Rejected:* writing the hint to file descriptor 9 (the terminal's stderr in argcomplete's bash code) on Tab. It would print in the middle of the command line, and ADR-0023 Decision 6 keeps completion silent on errors.

### Decision 9: REQ-124 and REQ-125 are revised, not dropped

The threat model's controls move to the new mechanism with the same strength. The ids stay.

REQ-124:
- (a) The loaders and `orch completion` output contain no `eval` of a value, and run only `orch`.
- (b) Every value is a validated word (Decision 5).
- (c) Every static parser word (subcommands, options, choices) matches today's word pattern, checked by a unit test over `build_parser()`.
- (d) Hidden commands are excluded from completion.

REQ-125:
- (a) and (e) No plugin is loaded and only `bd list` runs.
- (b) Values pass the word rule, and descriptions pass `_complete_title`, from every source and every cache.
- (c) Every completer catches `Exception` and `SystemExit` and returns nothing on error. The process writes nothing to stderr.
- (d) The cache rules of Decision 6.

Every existing `test_req124_*` and `test_req125_*` case is kept. Each one is rewritten against the completers or argcomplete. None is dropped without a replacement that proves the same clause.

## Invariants

- **No required runtime dependency (ADR-0004, ADR-0035).** `dependencies = []` stays. argcomplete is the second optional extra and meets all four conditions (Decision 1). ADR-0077 amends ADR-0035's "keyring is the only extra".
- **Agent output and ticket text never become code.** Ticket ids, titles and question text are only offered as candidates (Decisions 4 and 5). The loaders evaluate no value.
- **No `shell=True`.** Completers call `bd` through `beads.bd` with fixed argument lists.
- **No push, no branch move, hooks never stop the loop.** Untouched. Completion fires no hook event.
- **Agent-run refusals.** Unchanged. `orch completion` loads no config. The completers load it without plugins, as `__complete` does today, and only read. They never reach a command function, so no refusal applies to them.

## Risks / Trade-offs

- **Users without the extra lose completion.** In 0.44.0, completion of subcommands and options worked with no extra. The `changed` fragment and the README say so, and `.devcontainer/post-create.sh` installs the extra.
- **Every Tab starts `orch`.** That is 0.127 s of import measured today, plus argcomplete's import, which is not measured. The `bd` calls are bounded and cached (Decision 6). The Workflow follow-up measures the Tab time. A ticket for a slimmer completion import path follows only if the time is too long for the user.
- **zsh and fish autoload directories.** `share/zsh/site-functions` is in zsh's default `fpath` only for some prefixes (for example `/usr/local/share` on Debian), not for a pipx venv. fish reads `vendor_completions.d` from `$XDG_DATA_DIRS` and its own data directory. The manual lines `eval "$(orch completion zsh)"` and `orch completion fish | source` stay documented. The Workflow follow-up checks the devcontainer.
- **argcomplete code changes within 3.x.** The loader test compares the checked-in files with the installed argcomplete's output. A new argcomplete release can then fail the test until the files are regenerated. The upper bound `<4` limits that.
- **The gate venv needs argcomplete.** Task 2.1 asks the human to install it. Tasks that import argcomplete depend on task 2.1.
- **Title cut.** 80 characters can wrap in a narrow zsh list. The Workflow follow-up looks at it.

## Migration Plan

1. Install the extra: `pipx install "beads-orch[completion]"`, or `pip install "beads-orch[completion]"`.
2. A profile line `source <(orch completion bash)` keeps working, and loads argcomplete's code.
3. Rollback: revert the change. The old bash loader and `__complete` come back with the old release.
