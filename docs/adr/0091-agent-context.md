# ADR-0091: Agent context: `orch spec-context` for Spec Kit and OpenSpec, and bundled agent skills for onboarding and operating orch

Status: Accepted · Date: 2026-11-02 · Candidates `beads-orch-2mmz`, `beads-orch-b3d` · Spec `openspec/changes/agent-context` · Builds on [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) and [ADR-0035](0035-secrets.md) (no runtime dependency), [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) (branch moves), [ADR-0023](0023-orch-doctor-and-check-registry.md) (doctor check registry), [ADR-0044](0044-threat-model-scope.md) (functional rules in OpenSpec specs, risk acceptance stays human), [ADR-0074](0074-decision-records.md) and [ADR-0076](0076-decisions-retire.md) (decision records, `orch decisions import`), [ADR-0086](0086-layered-config.md) (key catalog and trust classes)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0114](0114-spec-context-placeholders.md) (D1): template placeholders $SCHEMAS_CLAUSE/$FORMATS_SENTENCE; $SCHEMAS_DIR is (none) when unset.

## Context

orch already writes agent context for one spec format. `orch spec-constitution --repo <repo>` (`cli.cmd_spec_constitution`, `speckit.constitution`, bundled `prompts/constitution.md`) prints a Spec Kit constitution that points to `AGENTS.md`, the ADR, security and schema folders and the gate. OpenSpec has no constitution: its counterpart is `openspec/config.yaml` with a `context` string and `rules` per artifact, which `openspec instructions` injects into every artifact it asks an agent to write. orch generates nothing for it.

Observations (proposal "Why"):

- **`spec-constitution` is the only generator.** It covers Spec Kit only. `docs/specs.md` ("Agent instructions") only says to check OpenSpec's own instructions against `AGENTS.md` (user question 2026-10-19, `beads-orch-2mmz`).
- **This repo filled its OpenSpec config by hand.** Until 2026-10-19 this repo's `openspec/config.yaml` held only `schema: spec-driven`. On 2026-10-19 it was filled by hand with a `context` (AGENTS.md, ADRs, security docs, `docs/` branch and `--no-ff`, candidate ids, one ADR per change, untrusted text, offline tests) and `rules` for `proposal`, `specs`, `design` and `tasks`. Every other workspace using OpenSpec has to repeat that work, and nothing tells it that its config is empty.
- **The proposer prompt carries the conventions alone.** The bundled `proposer.md` states the `Candidates:` line, the numbered `orch.toml` task and the Workflow follow-up. An interactive `/opsx:propose` session in the same repo gets none of them unless the config says so.
- **Onboarding and operating knowledge lives outside orch.** `orch init` writes a template `orch.toml` and detects only the base branch and a gate command (`cli.detect_base_branch`, `cli.detect_gate`). How to answer questions by the rules, clear pipeline holds, change `orch.toml` safely or capture candidates exists only in a supervisor session's handover note and script (`beads-orch-b3d`, scope revised by the user on 2026-10-27). Someone onboarding an existing project wants an agent to hold that conversation for them.
- **Existing decisions must not become a decisions file.** Since `beads-orch-x8fk`, decisions are Beads decision records imported with `orch decisions import`. The user asked on 2026-10-29 that onboarding imports a project's existing decision sources and never sets up a `decisions_file`.

**No saving is claimed.** The change adds commands and bundled text. The only new work in a running orch is one `git cat-file` (and at most one `git show`) per repo in `orch doctor`.

Code facts this decision fits (develop `640d338d`):

- `speckit.constitution(db)` fills the bundled `constitution.md` through `C.prompt_text`, so a `prompts_dir` copy replaces it. Its placeholders are `$REPO`, `$ADR_DIR`, `$SECURITY_DIR`, `$SCHEMAS_DIR`, `$GATE` and `$SYSTEM_REPO`, all from `orch.toml`. `tests/e2e/test_speckit.py` calls `orch spec-constitution`.
- OpenSpec reads `openspec/config.yaml`: `schema`, a `context` string (at most 50 KB) and `rules` keyed by artifact id.
- `beads_orch` has no YAML parser and may not add one (ADR-0004, ADR-0035).
- `cli.detect_base_branch(cwd)` and `cli.detect_gate(cwd)` return `(value, detected)`; `cmd_init` runs with `needs_config=False`.
- `doctor._prompts_dir` compares each `prompts_dir/*.md` with the bundled prompt of its name. Checks register as `Check(name, scope, fn, doc=...)`.
- `repos.*.openspec_archive` and `repos.*.openspec_validate` have defaults (decision 2026-10-31, `beads-orch-9czw`), so they are set for every repo whether it uses OpenSpec or not.
- Agent strategies register in `hooks.STRATEGIES`; `ClaudeCode` and `Codex` carry `probe_program`; `util.program_path(name)` is a `PATH` lookup that starts no process.
- `orch decisions import --repo DB PATH [--dry-run]` imports a decision log file or an ADR folder as decision records (ADR-0074, ADR-0076).
- Hatch packages everything under `src/beads_orch`, so a new folder `skills/` is package data without a build change.

This ADR takes the candidates `beads-orch-2mmz` and `beads-orch-b3d`.

Goals:
- one command prints the agent context for both spec formats, from `orch.toml` values only;
- a workspace can write the OpenSpec context into its config without losing its own keys;
- `orch doctor` tells an OpenSpec repo that its config has no context;
- interactive agent sessions can onboard a project and operate orch from bundled skills that stay correct across releases.

Out of scope:
- a YAML parser or a general YAML writer;
- writing a Spec Kit constitution file (`/speckit.constitution` does that);
- `orch doctor --json` and other machine-readable outputs beyond `orch init --detect --json`;
- installing skills from `orch init` or into a home directory by default (`--dir` covers other locations);
- removing the `spec-constitution` alias (a `removed` change one release later, Workflow follow-up);
- notification routing for an operating session (`beads-orch-qdz1`) and a user guide site (`beads-orch-vhku`);
- replacing this repo's own `openspec/config.yaml`, supervisor script and handover note (Workflow follow-up).

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/agent-context`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/agent-context). The ADDED requirements have the reserved ids REQ-469..REQ-480. Each has class `spec` in the threat model's Requirement index.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-469 | orch spec-context prints the agent context of a spec format | agent-context | ADDED |
| REQ-470 | spec-context --write merges the OpenSpec context into the config | agent-context | ADDED |
| REQ-471 | orch spec-constitution stays one release as an alias | agent-context | ADDED |
| REQ-472 | Doctor warns about an OpenSpec repo without a context | agent-context | ADDED |
| REQ-473 | The proposer prompt points to the spec context | agent-context | ADDED |
| REQ-474 | orch bundles a set of agent skills | agent-skills | ADDED |
| REQ-475 | orch skills install writes the skills for Claude Code and generic agents | agent-skills | ADDED |
| REQ-476 | A workspace can override and add skills | agent-skills | ADDED |
| REQ-477 | The onboarding skill holds the onboarding conversation | agent-skills | ADDED |
| REQ-478 | The operating skills state who decides | agent-skills | ADDED |
| REQ-479 | Skills name only existing commands, keys and docs | agent-skills | ADDED |
| REQ-480 | Init prints the detected inventory as JSON | workspace-init | ADDED |
| — | No project-specific names in shipped content (also scans the bundled `skills/` folder and both `orch spec-context` outputs; name and existing scenarios kept) | bundled-content | MODIFIED |

The new risk is R-197 (see "Consequences and risks"). The security-architecture ticket of this change indexes REQ-469..REQ-480, adds R-197 to the risk register and writes the threat-model section `## agent-context surfaces (ADR-0091)`.

## Decision

### Decision 1: One command, two formats, two bundled templates (REQ-469)

`orch spec-context --repo R --format speckit|openspec`. `--format` is required. `--repo` defaults to the system repo, as in `spec-constitution`.

- `speckit` returns `speckit.constitution(R)`, unchanged.
- `openspec` returns `openspec.config_text(R)`: the bundled template `prompts/openspec-config.yaml`, read through `C.prompt_text` (so a `prompts_dir` copy replaces it), filled with `string.Template.safe_substitute`. The placeholders are those of the constitution, plus `$BASE` (the repo's base branch).

Rejected:
- **A default format guessed from the repo.** A guess that differs from what the user meant prints the wrong file, and both formats can coexist in one repo (`docs/specs.md`).
- **Generating the OpenSpec text in code.** A workspace could then not adapt it, while the constitution is already overridable.

### Decision 2: The text stays valid YAML by construction (REQ-469)

The template is YAML text. Placeholders appear only inside the `context: |` block scalar, never in keys or in `rules`. Before substitution, orch replaces every line break (`\r\n`, `\r`, `\n`) in a value by a space, so a value cannot end the block. The `rules` items are fixed text in the template.

Rejected:
- **A YAML library.** It would be a runtime dependency (ADR-0004).
- **Quoting each value.** A block scalar needs no quoting once the value is on one line.

### Decision 3: `--write` merges by top-level keys (REQ-470)

`openspec.merge_config(old, new, force)` works on lines:

- A top-level key is a line matching `^[A-Za-z_][A-Za-z0-9_-]*:` at column 0. Its block runs to the next such line (or the end of the text).
- When `old` has a `context` or `rules` block and `force` is false, orch exits 1, names the key and leaves the file unchanged.
- Otherwise orch drops the `context` and `rules` blocks of `old`, keeps every other line byte for byte, and appends the `context` and `rules` blocks of `new`. `schema` is taken from `new` only when `old` has none.
- A missing file is written as `new`.
- A result over 51 200 bytes is refused with exit 1.

The file is `openspec/config.yaml` below `config.repo_path(R)`, written through a temporary file in the same folder and `os.replace`. orch prints the path and does not commit. `--write` with `--format speckit` exits 2 and names `/speckit.constitution`.

Rejected:
- **Replacing the whole file.** It would drop keys OpenSpec or the user added, such as a custom `schema`.
- **Writing to the base branch through a commit.** A commit outside a ticket's worktree would be a new branch move (ADR-0019). The user commits the file on a `docs/` branch.

### Decision 4: `spec-constitution` stays one release (REQ-471)

`orch spec-constitution [--repo R]` calls the same function as `spec-context --format speckit`. Its stdout is unchanged. It prints `orch: spec-constitution is deprecated, use spec-context --format speckit` on stderr. Removal comes one release later with a `removed` fragment.

Rejected: **removing it now.** `tests/e2e/test_speckit.py` and existing scripts call it.

### Decision 5: Doctor checks the base branch for OpenSpec use (REQ-472)

The check `spec-context` (scope `repo`) runs per repo:

1. `git cat-file -e <base>:openspec`. When it fails, the repo gets no line.
2. `git show <base>:openspec/config.yaml`, at most 51 200 bytes read.
3. A missing file, or one without a top-level `context` line (`openspec.has_context`, the key rule of Decision 3), gives `warn` with the hint `orch spec-context --repo R --format openspec --write`. Otherwise `ok`.

It never reports `fail`. A git error gives `warn` with the message.

Rejected:
- **Deciding OpenSpec use from `openspec_archive`/`openspec_validate`.** Both have defaults and are set for every repo.
- **Reading the checkout.** Its branch may differ from the base. Repo files are read from the base branch (ADR-0086, layered-config).

### Decision 6: The proposer prompt points to the context, keeping orch's own rules (REQ-473)

`proposer.md` gains one line under "What you do": follow the repo's conventions in `openspec/config.yaml` (`context` and `rules`, which `openspec instructions` already shows) or in the Spec Kit constitution. It keeps its first line (the fake agent's role marker), the `Candidates:` line, the folder limit, the `orch.toml` task rule and the Workflow follow-up rule. orch checks those itself, and a repo without a generated context still needs them. The fake agent needs no change.

Rejected: **dropping those rules from the prompt.** A repo without a context would lose them, and the plan's coverage checks depend on them.

### Decision 7: Skills are bundled folders with a fixed file name (REQ-474)

Each skill is `src/beads_orch/skills/<name>/SKILL.md`, with YAML front matter holding `name` (equal to the folder name) and `description` on one line each. Claude Code (`.claude/skills/`) and generic agents (`.agents/skills/`) read the same layout, so one file serves both. The five names are `orch-onboard`, `orch-operate`, `orch-candidates`, `orch-configure` and `orch-troubleshoot`. `orch skills list` prints one line per resolved skill: name, source (`bundled` or the override path) and description, and runs without an `orch.toml`.

Rejected:
- **One large skill.** An agent loads a skill by its description, and five focused descriptions match better than one.
- **Skills generated from the docs.** The docs are developer documentation, and a generated skill would still need a check that its commands exist (Decision 10).

### Decision 8: `orch skills install` writes only skill files (REQ-475)

`orch skills install [--target claude|agents|all] [--dir D] [--force] [--check]`:

- `D` defaults to the current directory. `--target` defaults to `all`.
- For each resolved skill (Decision 9) and target, it writes `<D>/.claude/skills/<name>/SKILL.md` or `<D>/.agents/skills/<name>/SKILL.md`.
- An identical file is reported `unchanged`. A differing file is kept and reported `differs` unless `--force`. Any kept file makes the exit code 1.
- `--check` writes nothing. It reports `missing` and `differs` files and exits 1 if there is one.
- It writes no other file, deletes nothing, and never commits. It runs without an `orch.toml` (`needs_config=False`). With one, it uses `skills_dir`.

Rejected:
- **Installing from `orch init`.** Init writes `orch.toml`, and onboarding starts before it exists.
- **Symlinks into the package.** They break on upgrade and on Windows without developer mode.

### Decision 9: `skills_dir` overrides like `prompts_dir` (REQ-476)

`[workspace] skills_dir` names a folder relative to the workspace. A `<skills_dir>/<name>/SKILL.md` replaces the bundled skill of that name. Other names are added. A file whose front matter `name` differs from its folder name is skipped with a message. The key is declared in `confkeys.py` with class `policy`, like `workspace.prompts_dir` (see "Class assignments").

The doctor check `skills-dir` (scope `host`) mirrors `prompts-dir`. It warns for each override of a bundled skill whose text differs from the bundled one, names the skill and orch's version, and reports `ok` otherwise or without `skills_dir`. A non-regular file gives `warn` without blocking.

The key enables no function of orch, so no Feature is registered.

Rejected: **reusing `prompts_dir` for skills.** A skill is a folder, prompts are flat files, and `prompts-dir` compares only `*.md`.

### Decision 10: Skills name only what exists, and a test proves it (REQ-479)

Skills point to orch's commands and docs instead of copying their output. A unit test reads every bundled skill and checks:

- every inline code span starting with `orch ` names a subcommand path and options that `cli.build_parser()` accepts (parsing stops at the first placeholder in `<…>`);
- every `orch.toml` key written as `[table] key` or as a dotted path is in the `confkeys` catalog;
- every docs reference written as `docs/<path>.md#<anchor>` names an existing file and a heading whose anchor matches.

So a release that renames a command, key or section fails the test until the skill follows.

Rejected: **checking at install time.** The user would see a broken skill only after the release.

### Decision 11: The onboarding inventory is `orch init --detect --json` (REQ-480)

`orch init --detect --json` writes nothing and prints one JSON object for the current directory:

- `base_branch` and `test_command`, each `{"value", "detected"}`, from the existing detectors;
- `beads`: whether `.beads/` exists;
- `spec_formats`: `openspec` when `openspec/` exists, `speckit` when `.specify/` or a `specs/*/spec.md` exists;
- `decision_sources`: the existing paths among `docs/adr`, `doc/adr`, `adr`, `docs/decisions`, `decisions`, `docs/decisions.md` and `DECISIONS.md`;
- `agent_programs`: for each registered strategy with a `probe_program`, whether it resolves on `PATH`.

It starts no process except git. `--detect` without `--json`, or `--json` without `--detect`, exits 2.

Rejected:
- **Probing versions or logins.** That starts processes and can use quota; `orch doctor --live` does it.
- **Letting the skill inspect the project itself only.** The agent can, but the JSON is the same answer every time and is tested.

### Decision 12: What the skills say about decisions and answers (REQ-477, REQ-478)

- `orch-onboard` finds decision sources (`decision_sources`), shows them, asks the human which count as binding, and imports those with `orch decisions import --dry-run` first, then without. It leaves ADR documents where they are and never sets `decisions_file`.
- It asks the human only these decisions: approval mode, candidate autonomy, budget and office hours, and which agents may do what. It finds out the rest from the inventory and by running the gate once.
- `orch-operate` lets an agent answer a question only when the answer follows from the ticket, the ADRs or the decision records. Risk acceptance, outward-facing actions (push, tag, publish, real external services), product and priority questions go to the human. An `orch.toml` change is checked on a copy with `orch --config <copy> doctor` before it replaces the live file.
- `orch-candidates` uses the label `openspec-candidate` only. The label `backlog` is reserved for findings filed by `orch backlog`.
- No bundled skill tells the agent to push, tag or publish.

Rejected: **letting an agent accept a risk when the human is away.** Risk acceptance stays human (ADR-0044; AGENTS.md must-do 6 for outward-facing actions).

## Class assignments

Per [ADR-0086](0086-layered-config.md) Decision 4, the new key gets this trust class in `confkeys.py`:

- `workspace.skills_dir`: `policy`, like `workspace.prompts_dir`. It chooses text an interactive agent follows, so a team or repo file cannot set it.

## Invariants

- **No push, tag or branch move.** `--write` and `orch skills install` write files in a directory the operator names (the repo's checkout, or `--dir`). Neither commits.
- **Merges only through `merge_into`.** Untouched.
- **Hooks never stop the loop.** No hook event is added.
- **Untrusted text.** The generated context takes values only from `orch.toml`. The skills are bundled or come from the operator's `skills_dir`. No ticket, candidate or result text reaches either.
- **No runtime dependency.** The YAML handling is line-based (Decisions 2 and 3); no YAML library is added (ADR-0004, ADR-0035).

## Consequences and risks

- **New (contract changes):**
  - the CLI commands `orch spec-context` (with `--repo`, `--format`, `--write`, `--force`) and `orch skills list|install` (with `--target`, `--dir`, `--force`, `--check`);
  - the options `orch init --detect --json`;
  - the `orch.toml` key `[workspace] skills_dir`;
  - the doctor checks `spec-context` (scope `repo`) and `skills-dir` (scope `host`);
  - the bundled template `prompts/openspec-config.yaml` with the new prompt placeholder `$BASE` (in addition to the constitution's placeholders);
  - the bundled folder `skills/` with five skills;
  - the module `skills.py`.

  No new state field, journal field, hook event, Beads label, result-file field or dependency.
- **Not breaking.** `orch spec-constitution` keeps its stdout for one more release and only adds a stderr note. `skills_dir` is optional. The two doctor checks report `warn` at most. The fragments are `added` and `changed` (the deprecation).
- **Migration (affected workspaces: none need to act):**
  - nothing to migrate; `orch.toml` and the result-file fields are unchanged;
  - scripts calling `orch spec-constitution` keep working and see the deprecation note on stderr; they switch to `orch spec-context --format speckit` before the release that removes the alias;
  - a workspace with an OpenSpec repo sees the `spec-context` warning in `orch doctor` and adopts the change by running `orch spec-context --repo R --format openspec --write` once and committing the file on a `docs/` branch;
  - a workspace that wants the skills runs `orch skills install` in its repos, and `orch skills install --check` after each upgrade;
  - a workspace with a `prompts_dir` gets the bundled `openspec-config.yaml` until it adds its own copy.
- **R-197: a skill leads an interactive agent to an unsafe or outward-facing action.** A bundled or overridden skill is text an agent follows. Mitigations: the bundled skills name the human-only decisions (Decision 12) and never tell the agent to push, tag or publish; `skills_dir` has class `policy`; `skills-dir` warns about overrides that differ; the reference test keeps commands real (Decision 10). Proposed rating: Unlikely (2) × Serious (3) = 6, treatment `Mitigate`; the interactive agent still runs under its host's permission prompts and AGENTS.md must-do 6. The security-architecture ticket confirms the rating, and records `Accepted (human, ADR-0091)` if it stays outside the band.
- **Line-based YAML merge.** A top-level key written in flow style on several lines could be split wrongly. Mitigation: only `context` and `rules` blocks are touched, the rest is kept byte for byte, and `--write` prints the path for review before the user commits.
- **A stale installed skill.** After an upgrade, an installed copy may name a removed option. Mitigation: `orch skills install --check`, documented in `docs/guide/skills.md` and in the release notes.
- **No saving claimed** (see Context).

## Implementation guidance

The tasks of `openspec/changes/agent-context/tasks.md` cut the work.

**Module dependency direction.** The new module `skills.py` (bundled skills, `skills_dir` resolution, install and check) imports only the standard library and `config` (for `C.skills_dir` and the workspace path). `cli` and `doctor` import `skills`; `skills` imports neither of them. `doctor` may import `openspec` for `has_context`; `openspec` does not import `doctor`. `skills.py` needs a row in the module table of `docs/architecture.md`; the docs ticket (task 4.1) adds it, together with the new `openspec` functions.

Typed signatures:

```python
# openspec.py
def config_text(db: str) -> str: ...  # template filled, values one line each
def has_context(text: str) -> bool: ...  # a top-level `context:` key line


MAX_CONFIG_BYTES = 51_200


# merge_config raises MergeRefused(key: str) when old has `context`/`rules`
# and not force, and ConfigTooLarge(size: int) when the result exceeds
# MAX_CONFIG_BYTES; old is None for a missing file.
def merge_config(old: str | None, new: str, force: bool) -> str: ...


# skills.py
@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    text: str
    source: str  # "bundled" or the override path


def bundled() -> dict[str, Skill]: ...
def resolved(
    cfg: Config | None = None,
) -> tuple[dict[str, Skill], list[str]]: ...  # skills, skip messages


TARGETS = {"claude": ".claude/skills", "agents": ".agents/skills"}


def install(
    dest: Path, targets: Sequence[str], force: bool, check: bool, skills: Mapping[str, Skill]
) -> list[tuple[Path, Literal["written", "unchanged", "differs", "missing"]]]: ...


# cli.py
def detect_inventory(cwd: Path) -> dict[str, object]: ...
```

| Area | Module and files | Decision | Proving tests |
|---|---|---|---|
| ADR, security docs | this ADR; `docs/security/threat-model.md`, `security-requirements.md`, `risk-register.md` (R-197) | all | `tests/unit/test_req_index.py`, `tests/unit/test_docs_site.py` |
| OpenSpec text, command, alias | `prompts/openspec-config.yaml`; `openspec.config_text`; `cli.cmd_spec_context`, `spec-constitution` alias | 1, 2, 4 | `tests/unit/test_spec_context.py` (`test_req469_…`, `test_req471_…`), `tests/integration/test_prompts.py`, `tests/e2e/test_speckit.py` unchanged |
| `--write` merge | `openspec.has_context`, `openspec.merge_config`; `--write`/`--force` in `cmd_spec_context` | 3 | `tests/unit/test_spec_context.py`, `tests/integration/test_spec_context_write.py` (`test_req470_…`) |
| Doctor `spec-context` | `doctor.py` check, scope `repo`, through the existing git helper | 5 | `tests/unit/test_doctor_spec_context.py` (`test_req472_…`) |
| Proposer prompt | `prompts/proposer.md` (first line unchanged) | 6 | `tests/unit/test_proposer_prompt.py` (`test_req473_…`), `tests/e2e/test_pipeline_propose.py` unchanged |
| Skills, install, key | `skills.py`; `skills/*/SKILL.md`; `cli` `skills list` and `skills install`; `confkeys.py` and `config.py` `workspace.skills_dir` | 7, 8, 9 | `tests/unit/test_skills.py` (`test_req474_…`, `test_req476_…`), `tests/integration/test_skills_install.py` (`test_req475_…`), `tests/unit/test_req_layered_catalog.py` |
| Doctor `skills-dir` | `doctor.py` check, scope `host`, mirroring `_prompts_dir` | 9 | `tests/unit/test_doctor_skills_dir.py` (`test_req476_…`) |
| Inventory | `cli.detect_inventory`; `init --detect --json` | 11 | `tests/unit/test_init.py`, `tests/integration/test_init.py` (`test_req480_…`) |
| Skill content | `skills/orch-onboard/SKILL.md` and the four operating skills | 12 | `tests/unit/test_skills_content.py` (`test_req477_…`, `test_req478_…`) |
| Reference check | test over `skills.bundled()` | 10 | `tests/unit/test_skills_references.py` (`test_req479_…`) |
| Docs, guard, changelog | `docs/specs.md`, `docs/guide/skills.md`, `docs/extending.md`, `docs/architecture.md`; templates `orch.toml`, `orch-workspace.toml`; neutral-content guard over `skills/` and both outputs; `added` and `changed` fragments | all | `tests/unit/test_docs_site.py`, `tests/unit/test_docs_reference.py`, `tests/integration/test_workspace_template.py`, `tests/integration/test_init.py` |

No e2e test: no behaviour of the loop changes.

Error paths: `--write` with an existing `context`/`rules` and no `--force` exits 1 naming the key, the file unchanged; a merged result over 51 200 bytes exits 1, the file unchanged; `--write` with `speckit` exits 2 naming `/speckit.constitution`; a missing `--format` exits 2 (argparse). `skills install` exits 1 when a differing file is kept or `--check` finds a missing or differing file. A skill override with a mismatched front-matter `name` is skipped with a message naming the folder. `init` with only one of `--detect`/`--json` exits 2. Both doctor checks report at most `warn`; a git error in `spec-context` is a `warn` with its message.

Tickets touching the file writers (`--write`, `skills install`), the git reads of the doctor check and the inventory's `PATH` lookup are `security-sensitive`.
