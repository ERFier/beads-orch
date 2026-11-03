# Proposal

## Why

- **orch writes agent context for Spec Kit only.** `orch spec-constitution --repo <repo>` (`cli.cmd_spec_constitution`, `speckit.constitution`, bundled `prompts/constitution.md`) prints a Spec Kit constitution that points to `AGENTS.md`, the ADR, security and schema folders and the gate. OpenSpec has no constitution. Its counterpart is `openspec/config.yaml` with a `context` string and `rules` per artifact, which `openspec instructions` injects into every artifact it asks an agent to write. orch generates nothing for it. `docs/specs.md` ("Agent instructions") only says to check OpenSpec's own instructions against `AGENTS.md` (user question 2026-10-19, `beads-orch-2mmz`).
- **This repo filled its OpenSpec config by hand.** Until 2026-10-19 this repo's `openspec/config.yaml` held only `schema: spec-driven`. It was then filled by hand with a `context` (AGENTS.md, ADRs, security docs, docs/ branch and `--no-ff`, candidate ids, one ADR per change, untrusted text, offline tests) and `rules` for `proposal`, `specs`, `design` and `tasks`. Every other workspace using OpenSpec has to repeat that work, and nothing tells it that the config is empty.
- **The proposer prompt carries the conventions alone.** The bundled `proposer.md` states the `Candidates:` line, the numbered `orch.toml` task and the Workflow follow-up. An interactive `/opsx:propose` session in the same repo gets none of them unless the config says so.
- **Onboarding and operating knowledge lives in one session's memory.** `orch init` writes a template `orch.toml` and detects only the base branch and a gate command (`cli.detect_base_branch`, `cli.detect_gate`). How to answer questions by the rules, clear pipeline holds, change `orch.toml` safely or capture candidates exists only in a supervisor session's handover note and script (`beads-orch-b3d`, scope revised by the user on 2026-10-27). Someone onboarding an existing project wants an agent to hold that conversation for them.
- **Existing decisions must not become a decisions file.** Since `beads-orch-x8fk`, decisions are Beads decision records imported with `orch decisions import`. The user asked on 2026-10-29 that onboarding imports a project's existing decision sources and never sets up a `decisions_file`.
- **No saving is claimed.** The change adds commands and bundled text. The only new work in a running orch is one `git cat-file` per repo in `orch doctor`.

Candidates: beads-orch-2mmz, beads-orch-b3d

This change takes the candidates `beads-orch-2mmz` and `beads-orch-b3d`.

## What Changes

- **`orch spec-context` (REQ-469).** `orch spec-context --repo R --format speckit|openspec` prints the agent context of a spec format.
  - `speckit` prints today's constitution, byte for byte.
  - `openspec` prints an `openspec/config.yaml` text: `schema: spec-driven`, a `context` that points to `AGENTS.md`, the ADR, security and schema folders, the gate and the base branch, and `rules` for `proposal`, `specs`, `design` and `tasks` with orch's conventions.
  - The text comes from a new bundled template `prompts/openspec-config.yaml`, overridable through `prompts_dir` like `constitution.md`. Values come only from `orch.toml`.
- **`--write` (REQ-470).** `orch spec-context --repo R --format openspec --write` merges the text into `openspec/config.yaml` of the repo's checkout. It keeps every other top-level key and comment, never replaces an existing `context` or `rules` without `--force`, refuses a result over 50 KB, and never commits.
- **`spec-constitution` stays one release (REQ-471)** as an alias of `spec-context --format speckit`, with a deprecation note on stderr.
- **Doctor check `spec-context` (REQ-472).** It warns when a repo's base branch has an `openspec/` folder and its `openspec/config.yaml` is missing or has no `context`.
- **The proposer prompt points to the context (REQ-473).** `proposer.md` names `openspec/config.yaml` and the constitution as the repo's conventions and keeps the rules orch checks itself.
- **Bundled agent skills (REQ-474).** orch ships five skills as package data: `orch-onboard`, `orch-operate`, `orch-candidates`, `orch-configure` and `orch-troubleshoot`. `orch skills list` lists them.
- **`orch skills install` (REQ-475)** writes them for Claude Code (`.claude/skills/<name>/SKILL.md`) and generic agents (`.agents/skills/<name>/SKILL.md`). It works without an `orch.toml`, never replaces a differing file without `--force`, and `--check` reports stale copies without writing.
- **Workspace overrides (REQ-476).** `[workspace] skills_dir` replaces or adds skills like `prompts_dir` does for prompts. The doctor check `skills-dir` warns about a copy that differs from the bundled skill.
- **Onboarding (REQ-477).** `orch-onboard` holds the onboarding conversation: inventory, Beads, `orch.toml` with a gate verified by one run, roles from the agent programs present, existing decisions imported as decision records, `orch doctor`, one supervised ticket. It asks the human only the decisions.
- **Operating (REQ-478).** `orch-operate`, `orch-candidates`, `orch-configure` and `orch-troubleshoot` cover status, questions and who may answer them, holds, safe config changes, the candidate label scheme, and failure diagnosis.
- **Skills stay current (REQ-479).** A test checks that every `orch` command, option, `orch.toml` key and docs section a skill names exists.
- **Project inventory (REQ-480).** `orch init --detect --json` prints what init detects, without writing: base branch, gate command, Beads, spec formats, decision sources and the agent programs on `PATH`.
- **Docs.** ADR-0091; `docs/specs.md` ("Agent instructions"); a new `docs/guide/skills.md`; `docs/extending.md`; `docs/architecture.md` (module map); the security docs (REQ-469 to REQ-480, R-197); `added` and `changed` fragments.

New: the CLI commands `orch spec-context` and `orch skills list|install`, the option `orch init --detect --json`, the `orch.toml` key `[workspace] skills_dir`, the doctor checks `spec-context` and `skills-dir`, the bundled template `prompts/openspec-config.yaml` and the bundled folder `skills/`. No new state field, journal field, hook event, Beads label, result-file field or dependency.

Not breaking: `orch spec-constitution` keeps its output for one more release. `skills_dir` is optional. The two doctor checks report `warn` at most.

Out of scope:
- Removing the `spec-constitution` alias. That is a `removed` change one release later and a Workflow follow-up.
- `orch doctor --json` and other new machine-readable outputs beyond `orch init --detect --json`. The skills use the text output of existing commands.
- Notification routing for an operating session (`beads-orch-qdz1`) and a user guide site (`beads-orch-vhku`).
- Installing skills automatically from `orch init`, or into a user's home directory by default. `--dir` covers other locations.
- Replacing this repo's own `openspec/config.yaml`, supervisor script and handover note. That uses what the change adds and is a Workflow follow-up.

## Capabilities

### New Capabilities

- `agent-context`:
  - `orch spec-context` prints the agent context of a spec format (REQ-469).
  - `--write` merges the OpenSpec context into `openspec/config.yaml` (REQ-470).
  - `orch spec-constitution` stays one release as an alias (REQ-471).
  - Doctor warns about an OpenSpec repo without a context (REQ-472).
  - The proposer prompt points to the spec context (REQ-473).
- `agent-skills`:
  - orch bundles a set of agent skills (REQ-474).
  - `orch skills install` writes them for Claude Code and generic agents (REQ-475).
  - A workspace can override and add skills (REQ-476).
  - The onboarding skill (REQ-477).
  - The operating skills (REQ-478).
  - Skills name only existing commands, keys and docs (REQ-479).

### Modified Capabilities

- `workspace-init`: new requirement "Init prints the detected inventory as JSON" (REQ-480).
- `bundled-content`: "No project-specific names in shipped content" also scans the bundled `skills/` folder and both `orch spec-context` outputs.

## Impact

- **Code:**
  - `speckit.py`: `constitution` unchanged.
  - `openspec.py`: `config_text(db)`, `merge_config(old, new, force)` and `has_context(text)`.
  - `skills.py` (new): the bundled and overriding skills, `install`, `check`.
  - `cli.py`: `cmd_spec_context`, the alias, `cmd_skills`, `init --detect --json` (`detect_inventory`).
  - `doctor.py`: the checks `spec-context` and `skills-dir`.
  - `confkeys.py` and `config.py`: `workspace.skills_dir`, class `policy` like `prompts_dir`.
  - Bundled: `prompts/openspec-config.yaml`, `prompts/proposer.md`, `skills/<name>/SKILL.md` (five).
- **Tests:**
  - `tests/unit`: the OpenSpec text and merge, the alias output, the doctor checks with stubbed git, skills listing and override resolution, the reference check over every bundled skill, the inventory, the neutral-content guard.
  - `tests/integration`: `orch spec-context --write` and `orch skills install` on temporary directories, `orch init --detect --json` in a temporary git repo.
  - No e2e test: no behaviour of the loop changes. `tests/e2e/test_speckit.py` must pass unchanged.
- **Invariants:** no push, tag or branch move is added; merges still go only through `merge_into`; hooks never stopping the loop is untouched. `--write` and `orch skills install` write files the operator names and never commit. Ticket, candidate and result text never reach the generated context or the installed skills.
