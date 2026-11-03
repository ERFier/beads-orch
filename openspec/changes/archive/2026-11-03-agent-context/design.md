# Design

## Context

Code facts this design fits (develop at 640d338d):
- `cli.cmd_spec_constitution` prints `speckit.constitution(db)`. That function fills the bundled `constitution.md` through `C.prompt_text`, so a `prompts_dir` copy replaces it. Its placeholders are `$REPO`, `$ADR_DIR`, `$SECURITY_DIR`, `$SCHEMAS_DIR`, `$GATE` and `$SYSTEM_REPO`, all from `orch.toml`.
- `tests/e2e/test_speckit.py` calls `orch spec-constitution`.
- OpenSpec reads `openspec/config.yaml`: `schema`, a `context` string (at most 50 KB) and `rules` keyed by artifact id. `openspec instructions` puts both into every artifact instruction. This repo's file (hand-written 2026-10-19, last changed in `dc43fe80`) is the reference for the structure and the rule topics.
- `beads_orch` has no YAML parser and may not add one (ADR-0004, ADR-0035).
- `cli.detect_base_branch(cwd)` and `cli.detect_gate(cwd)` return `(value, detected)`. `cmd_init` runs without a configuration (`needs_config=False`).
- `doctor._prompts_dir` compares each `prompts_dir/*.md` with the bundled prompt of its name and warns about differences. Checks register as `Check(name, scope, fn, doc=...)`.
- `repos.*.openspec_archive` and `repos.*.openspec_validate` have defaults (decision 2026-10-31, `beads-orch-9czw`), so they are set for every repo, whether it uses OpenSpec or not.
- Agent strategies register in `hooks.STRATEGIES`. `ClaudeCode` and `Codex` carry `probe_program`. `util.program_path(name)` is a `PATH` lookup that starts no process.
- `orch decisions import --repo DB PATH [--dry-run]` imports a decision log file or an ADR folder as decision records (ADR-0074, ADR-0076).
- Hatch packages everything under `src/beads_orch`, so a new folder `skills/` is package data without a build change.

Security contracts touched: the security model of `docs/architecture.md` (ticket, candidate and result text never become code or arguments) and the trust class of `[workspace]` keys (ADR-0086).

## Goals / Non-Goals

Goals:
- One command prints the agent context for both spec formats, from `orch.toml` values only.
- A workspace can write the OpenSpec context into its config without losing its own keys.
- `orch doctor` tells an OpenSpec repo that its config has no context.
- Interactive agent sessions can onboard a project and operate orch from bundled skills that stay correct across releases.

Non-goals:
- A YAML parser or a general YAML writer.
- Writing a Spec Kit constitution file (`/speckit.constitution` does that).
- Machine-readable output of `orch doctor`.
- Installing skills from `orch init` or into a home directory by default.

## Decisions

### Decision 1: One command, two formats, two bundled templates

`orch spec-context --repo R --format speckit|openspec`. `--format` is required. `--repo` defaults to the system repo, as in `spec-constitution`.

- `speckit` returns `speckit.constitution(R)`, unchanged.
- `openspec` returns `openspec.config_text(R)`: the bundled template `prompts/openspec-config.yaml`, read through `C.prompt_text`, filled with `string.Template.safe_substitute`. The placeholders are those of the constitution, plus `$BASE` (the repo's base branch).

Rejected:
- A default format guessed from the repo. A guess that differs from what the user meant prints the wrong file, and both formats can coexist in one repo (`docs/specs.md`).
- Generating the OpenSpec text in code. A workspace could then not adapt it, while the constitution is already overridable.

### Decision 2: The text stays valid YAML by construction

The template is YAML text. Placeholders appear only inside the `context: |` block scalar, never in keys or in `rules`. Before substitution, orch replaces every line break in a value by a space, so a value cannot end the block. The `rules` items are fixed text in the template.

Rejected:
- A YAML library. It would be a runtime dependency (ADR-0004).
- Quoting each value. A block scalar needs no quoting once the value is on one line.

### Decision 3: `--write` merges by top-level keys

`openspec.merge_config(old, new, force)` works on lines:
- A top-level key is a line matching `^[A-Za-z_][A-Za-z0-9_-]*:` at column 0. Its block runs to the next such line.
- When `old` has a `context` or `rules` block and `force` is false, orch exits 1, names the key and leaves the file unchanged.
- Otherwise orch drops the `context` and `rules` blocks of `old`, keeps every other line byte for byte, and appends the `context` and `rules` blocks of `new`. `schema` is taken from `new` only when `old` has none.
- A missing file is written as `new`.
- A result over 51 200 bytes is refused with exit 1.

The file is `openspec/config.yaml` below `config.repo_path(R)`, written through a temporary file and `os.replace`. orch prints the path and does not commit. `--write` with `--format speckit` exits 2 and names `/speckit.constitution`.

Rejected:
- Replacing the whole file. It would drop keys OpenSpec or the user added, such as a custom `schema`.
- Writing to the base branch through a commit. A commit outside a ticket's worktree would be a new branch move (ADR-0019). The user commits the file on a `docs/` branch.

### Decision 4: `spec-constitution` stays one release

`orch spec-constitution [--repo R]` calls the same function as `spec-context --format speckit`. Its stdout is unchanged. It prints `orch: spec-constitution is deprecated, use spec-context --format speckit` on stderr. Removal comes one release later with a `removed` fragment.

Rejected: removing it now. `tests/e2e/test_speckit.py` and existing scripts call it.

### Decision 5: Doctor checks the base branch for OpenSpec use

The check `spec-context` (scope `repo`) runs per repo:
1. `git cat-file -e <base>:openspec`. When it fails, the repo gets no line.
2. `git show <base>:openspec/config.yaml`, at most 51 200 bytes.
3. A missing file, or one without a top-level `context` line (Decision 3), gives `warn` with the hint `orch spec-context --repo R --format openspec --write`. Otherwise `ok`.

It never reports `fail`. A git error gives `warn` with the message.

Rejected:
- Deciding OpenSpec use from `openspec_archive`/`openspec_validate`. Both have defaults and are set for every repo.
- Reading the checkout. Its branch may differ from the base. Repo files are read from the base branch (layered-config).

### Decision 6: The proposer prompt points to the context, keeping orch's own rules

`proposer.md` gains one line under "What you do": follow the repo's conventions in `openspec/config.yaml` (`context` and `rules`, which `openspec instructions` already shows) or in the Spec Kit constitution. It keeps its first line, the `Candidates:` line, the folder limit, the `orch.toml` task rule and the Workflow follow-up rule. orch checks those itself, and a repo without a generated context still needs them.

Rejected: dropping those rules from the prompt. A repo without a context would lose them, and the plan's coverage checks depend on them.

### Decision 7: Skills are bundled folders with a fixed file name

Each skill is `src/beads_orch/skills/<name>/SKILL.md`, with YAML front matter holding `name` (equal to the folder name) and `description` on one line each. Claude Code (`.claude/skills/`) and generic agents (`.agents/skills/`) read the same layout, so one file serves both. The five names are `orch-onboard`, `orch-operate`, `orch-candidates`, `orch-configure` and `orch-troubleshoot`.

Rejected:
- One large skill. An agent loads a skill by its description, and five focused descriptions match better than one.
- Skills generated from the docs. The docs are developer documentation, and a generated skill would still need a check that its commands exist (Decision 10).

### Decision 8: `orch skills install` writes only skill files

`orch skills install [--target claude|agents|all] [--dir D] [--force] [--check]`:
- `D` defaults to the current directory. `--target` defaults to `all`.
- For each resolved skill (Decision 9) and target, it writes `<D>/.claude/skills/<name>/SKILL.md` or `<D>/.agents/skills/<name>/SKILL.md`.
- An identical file is reported `unchanged`. A differing file is kept and reported unless `--force`. Any kept file makes the exit code 1.
- `--check` writes nothing. It reports missing and differing files and exits 1 if there is one.
- It writes no other file, deletes nothing, and never commits. It runs without an `orch.toml` (`needs_config=False`). With one, it uses `skills_dir`.

`orch skills list` prints one line per resolved skill: name, source (`bundled` or the override path) and description.

Rejected:
- Installing from `orch init`. Init writes `orch.toml`, and onboarding starts before it exists.
- Symlinks into the package. They break on upgrade and on Windows without developer mode.

### Decision 9: `skills_dir` overrides like `prompts_dir`

`[workspace] skills_dir` names a folder relative to the workspace. A `<skills_dir>/<name>/SKILL.md` replaces the bundled skill of that name. Other names are added. A file whose front matter `name` differs from its folder name is skipped with a message. The key is declared in `confkeys.py` with class `policy`, like `workspace.prompts_dir`.

The doctor check `skills-dir` (scope `host`) mirrors `prompts-dir`. It warns for each override of a bundled skill whose text differs from the bundled one, names the skill and orch's version, and reports `ok` otherwise or without `skills_dir`.

The key enables no function of orch, so no Feature is registered.

Rejected: reusing `prompts_dir` for skills. A skill is a folder, prompts are flat files, and `prompts-dir` compares only `*.md`.

### Decision 10: Skills name only what exists, and a test proves it

Skills point to orch's commands and docs instead of copying their output. A unit test reads every bundled skill and checks:
- every inline code span starting with `orch ` names a subcommand path and options that `cli.build_parser()` accepts (parsing stops at the first placeholder in `<…>`);
- every `orch.toml` key written as `[table] key` or as a dotted path is in the `confkeys` catalog;
- every docs reference written as `docs/<path>.md#<anchor>` names an existing file and a heading whose anchor matches.

So a release that renames a command, key or section fails the test until the skill follows.

Rejected: checking at install time. The user would see a broken skill only after the release.

### Decision 11: The onboarding inventory is `orch init --detect --json`

`orch init --detect --json` writes nothing and prints one JSON object for the current directory:
- `base_branch` and `test_command`, each `{"value", "detected"}`, from the existing detectors;
- `beads`: whether `.beads/` exists;
- `spec_formats`: `openspec` when `openspec/` exists, `speckit` when `.specify/` or a `specs/*/spec.md` exists;
- `decision_sources`: the existing paths among `docs/adr`, `doc/adr`, `adr`, `docs/decisions`, `decisions`, `docs/decisions.md` and `DECISIONS.md`;
- `agent_programs`: for each registered strategy with a `probe_program`, whether it resolves on `PATH`.

`--detect` without `--json`, or `--json` without `--detect`, exits 2.

Rejected:
- Probing versions or logins. That starts processes and can use quota. `orch doctor --live` does it.
- Letting the skill inspect the project itself only. The agent can, but the JSON is the same answer every time and is tested.

### Decision 12: What the skills say about decisions and answers

- `orch-onboard` finds decision sources (`decision_sources`), shows them, asks the human which count as binding, and imports those with `orch decisions import --dry-run` first, then without. It leaves ADR documents where they are and never sets `decisions_file`.
- It asks the human only these decisions: approval mode, candidate autonomy, budget and office hours, and which agents may do what. It finds out the rest from the inventory and by running the gate once.
- `orch-operate` lets an agent answer a question only when the answer follows from the ticket, the ADRs or the decision records. Risk acceptance, outward-facing actions (push, tag, publish, real external services), product and priority questions go to the human. An `orch.toml` change is checked on a copy with `orch --config <copy> doctor` before it replaces the live file.
- `orch-candidates` uses the label `openspec-candidate` only. The label `backlog` is reserved for findings filed by `orch backlog`.

Rejected: letting an agent accept a risk when the human is away. Risk acceptance stays human (ADR-0044, AGENTS.md must-do 6 for outward-facing actions).

## Invariants

- **No push, tag or branch move.** `--write` and `orch skills install` write files in a directory the operator names. Neither commits.
- **Merges only through `merge_into`.** Untouched.
- **Hooks never stop the loop.** No hook event is added.
- **Untrusted text.** The generated context takes values only from `orch.toml`. The skills are bundled or come from the operator's `skills_dir`. No ticket, candidate or result text reaches either.
- **No runtime dependency.** The YAML handling is line-based (Decision 2 and 3).

## Risks / Trade-offs

- **R-197: a skill leads an interactive agent to an unsafe or outward-facing action.** A bundled or overridden skill is text an agent follows. Mitigations: the bundled skills name the human-only decisions (Decision 12) and never tell the agent to push, tag or publish; `skills_dir` has class `policy`; `skills-dir` warns about overrides that differ; the reference test keeps commands real.
- **Line-based YAML merge.** A top-level key written in flow style on several lines could be split wrongly. Mitigation: only `context` and `rules` blocks are touched, the rest is kept byte for byte, and `--write` prints the path for review before commit.
- **A stale installed skill.** After an upgrade, an installed copy may name a removed option. Mitigation: `orch skills install --check`, documented in `docs/guide/skills.md` and in the release notes.

## Migration Plan

Nothing to migrate. `spec-constitution` keeps its output and warns on stderr. A workspace adopts the change by running `orch spec-context --format openspec --write` once and `orch skills install` in its repos.

## Open Questions

None.
